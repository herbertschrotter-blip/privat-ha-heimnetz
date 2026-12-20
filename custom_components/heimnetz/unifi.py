"""UniFi-Gateway über die HA-Integration „UniFi Network“ lesen – nur lesend (UniFi Etappe 1, 20.12.2026).

Heimnetz baut keine eigene Verbindung und kennt kein Kennwort: Es liest, was „UniFi Network“ ohnehin von der Anlage
hält (`entry.runtime_data.api` mit `devices`, `clients`, `clients_all`; aiounifi). Fehlt das, etwa nach einer
Änderung in Home Assistant, ist UniFi für Heimnetz nicht da – einmal im Protokoll vermerkt, sonst still.
Befehle schickt Heimnetz nie an UniFi (das Konto darf „View Only“ sein).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .logik import unifi as uf

LOGGER = logging.getLogger(__package__)
UNIFI = "unifi"
_gemeldet: set[str] = set()


def _roh(obj: Any) -> Mapping[str, Any] | None:
    roh = getattr(obj, "raw", None)
    return roh if isinstance(roh, Mapping) else None


def _werte(handler: Any) -> list[Mapping[str, Any]]:
    try:
        return [r for o in handler.values() if (r := _roh(o)) is not None]
    except AttributeError, TypeError:
        return []


def lesen(hass: HomeAssistant, jetzt: float = 0.0, sprache: str = uf.DE) -> uf.Stand | None:
    """Stand des ersten geladenen UniFi-Eintrags mit Gateway; None, wenn keiner da ist. Läuft im Event-Loop (liest nur
    die Listen, die „UniFi Network“ schon hält)."""
    for e in hass.config_entries.async_entries(UNIFI):
        if e.state is not ConfigEntryState.LOADED:
            continue
        api = getattr(getattr(e, "runtime_data", None), "api", None)
        if api is None or not hasattr(api, "devices"):
            if e.entry_id not in _gemeldet:
                _gemeldet.add(e.entry_id)
                LOGGER.info("UniFi Network: keine lesbaren Daten – Heimnetz zeigt UniFi nicht")
            continue
        clients = _werte(getattr(api, "clients", {}))
        alle = _werte(getattr(api, "clients_all", {}))
        bekannt = len({c.get("mac") for c in [*clients, *alle] if c.get("mac")})
        netze = {
            str(r.get("_id")): str(r.get("name") or "")
            for r in _werte(getattr(api, "networks", {}))
            if r.get("_id")
        }
        s = uf.lesen(
            _werte(api.devices),
            clients,
            bekannt,
            alle=alle,
            wlans=_werte(getattr(api, "wlans", {})),
            netze=netze,
            jetzt=jetzt,
            sprache=sprache,
        )
        if s is not None:
            return s
    return None


# ── Etappe 4: Berichte (nur lesend, über die Verbindung von „UniFi Network“, je 5 min gemerkt) ──
BERICHT_MERKEN_S = 300
_berichte: dict[str, tuple[float, list[Mapping[str, Any]] | None]] = {}


@dataclass
class _Anfrage:
    """Wie aiounifi.models.api.ApiRequest (ohne die Bibliothek zu laden): method, path, data, full_path, decode."""

    method: str
    path: str
    data: Mapping[str, Any] | None = None

    def full_path(self, site: str, is_unifi_os: bool) -> str:
        return (
            f"/proxy/network/api/s/{site}{self.path}"
            if is_unifi_os
            else f"/api/s/{site}{self.path}"
        )

    def decode(self, raw: bytes) -> dict[str, Any]:
        # Fehler der Anlage (meta.rc = error) wertet `bericht` aus – hier nur lesen
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}


def _api(hass: HomeAssistant) -> Any:
    for e in hass.config_entries.async_entries(UNIFI):
        if e.state is ConfigEntryState.LOADED:
            api = getattr(getattr(e, "runtime_data", None), "api", None)
            if api is not None and hasattr(api, "request"):
                return api
    return None


async def bericht(
    hass: HomeAssistant, pfad: str, daten: Mapping[str, Any], jetzt: float
) -> list[Mapping[str, Any]] | None:
    """Ein Bericht der Anlage (z. B. /stat/report/daily.site); None, wenn UniFi nicht da ist oder nicht antwortet.
    Liest nur – Berichte fragt man bei UniFi per POST mit Zeitraum ab, sie ändern nichts."""
    api = _api(hass)
    if api is None:
        return None
    # „end“ ist immer „jetzt“ – für das Merken zählt nur der Rest der Anfrage
    schluessel = pfad + json.dumps({k: v for k, v in daten.items() if k != "end"}, sort_keys=True)
    if (alt := _berichte.get(schluessel)) and jetzt - alt[0] < BERICHT_MERKEN_S:
        return alt[1]
    zeilen: list[Mapping[str, Any]] | None
    try:
        antwort = await api.request(_Anfrage("post", pfad, dict(daten)))
    except Exception as err:  # Netz, Anmeldung, Rechte: die Seite zeigt dann nur, was da ist
        LOGGER.debug("UniFi-Bericht %s nicht lesbar: %s", pfad, err)
        zeilen = None
    else:
        fehler = ((antwort or {}).get("meta") or {}).get("rc") == "error"
        zeilen = (
            None
            if fehler
            else [z for z in (antwort or {}).get("data") or [] if isinstance(z, Mapping)]
        )
    # auch ein Fehlschlag wird gemerkt: die gemeinsame Verbindung von „UniFi Network“ nicht mit Wiederholungen belasten
    _berichte[schluessel] = (jetzt, zeilen)
    if len(_berichte) > 50:  # alte Einträge nicht ewig halten
        for k in sorted(_berichte, key=lambda k: _berichte[k][0])[:25]:
            _berichte.pop(k, None)
    return zeilen
