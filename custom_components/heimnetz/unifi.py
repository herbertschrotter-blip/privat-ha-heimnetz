"""UniFi-Gateway über die HA-Integration „UniFi Network“ lesen – nur lesend (UniFi Etappe 1, 20.12.2026).

Heimnetz baut keine eigene Verbindung und kennt kein Kennwort: Es liest, was „UniFi Network“ ohnehin von der Anlage
hält (`entry.runtime_data.api` mit `devices`, `clients`, `clients_all`; aiounifi). Fehlt das, etwa nach einer
Änderung in Home Assistant, ist UniFi für Heimnetz nicht da – einmal im Protokoll vermerkt, sonst still.
Befehle schickt Heimnetz nie an UniFi (das Konto darf „View Only“ sein).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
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
