"""UniFi-Gateway lesen und für die Übersicht aufbereiten – ohne Home Assistant (UniFi Etappe 1, 20.12.2026).

Eingang sind die Rohdaten, wie sie die HA-Integration „UniFi Network“ von der UniFi-Anlage hält (Listen von dicts aus
`stat/device` und `stat/sta`). Heimnetz liest nur. Hier entsteht der Stand für die Übersicht: das Gateway mit seinen
WAN-Anschlüssen, die UniFi-Geräte (Switches, Access Points) und die Zahl der Geräte im Netz.

Welche Router da sind, entscheidet `quellen`, welche Reiter es dann gibt, `reiter` (Herbert, 20.12.2026: zeigen, was da
ist – nur UniFi → keine FRITZ!Box-Teile; beide → alles zusammen).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .sprache import DE, t
from .werte import ganzzahl

FRITZ, UNIFI = "fritz", "unifi"
GATEWAY_TYPEN = ("udm", "ugw", "uxg")
# (Schlüssel im Gerät, Schlüssel in last_wan_status/uptime_stats, Anzeige)
WAN_SCHLUESSEL = (("wan1", "WAN", "WAN 1"), ("wan2", "WAN2", "WAN 2"))
FRITZ_HALTEN_S = (
    24 * 3600
)  # neben UniFi gilt eine FRITZ!Box als da, solange sie zuletzt vor höchstens 24 h antwortete

# Reiter je Quelle; die Seite zeigt nur diese (Reihenfolge wie REITER der Seite)
REITER_ALLE = (
    "uebersicht",
    "speedtest",
    "geraete",
    "internet",
    "verbrauch",
    "protokoll",
    "waechter",
    "wol",
)
REITER_IMMER = ("uebersicht", "speedtest", "protokoll")
REITER_FRITZ = REITER_ALLE
# Etappe 1: Geräte, Internet und Verbrauch lesen noch nur die FRITZ!Box; mit UniFi kommen sie in Etappe 2 und 4 dazu.
REITER_UNIFI = ("uebersicht", "speedtest", "protokoll", "wol")


@dataclass(frozen=True)
class Wan:
    name: str  # „WAN 1“
    angeschlossen: bool  # Link am Anschluss
    online: bool | None  # Internet über diesen Anschluss (UniFi prüft selbst)
    aktiv: bool  # trägt gerade das Internet
    speed: int | None  # Link in Mbit/s
    latenz: int | None  # ms
    verfuegbar: float | None  # % im Zeitraum von UniFi


@dataclass(frozen=True)
class Stand:
    """Was Heimnetz in Etappe 1 von UniFi braucht."""

    name: str  # „Cloud Gateway Fiber“
    modell: str
    verbunden: bool  # Gateway von der Network-Anwendung erreichbar (state 1)
    wans: tuple[Wan, ...]
    geraete: int  # UniFi-Geräte (Gateway, Switches, Access Points) …
    geraete_online: int  # … davon verbunden
    clients_online: int
    clients_bekannt: int
    kabel: int  # Clients online per Kabel
    wlan: int  # Clients online im WLAN
    netze: tuple[str, ...] = field(default_factory=tuple)


def _wan(dev: Mapping[str, Any], key: str, status_key: str, anzeige: str) -> Wan | None:
    w = dev.get(key)
    if not isinstance(w, Mapping) or w.get("enable") is False:
        return None
    status = (dev.get("last_wan_status") or {}).get(status_key)
    stats = (dev.get("uptime_stats") or {}).get(status_key) or {}
    latenz = ganzzahl(w.get("latency"))
    if latenz is None:
        latenz = ganzzahl(stats.get("latency_average"))
    verf = w.get("availability", stats.get("availability"))
    aktiv = bool(w.get("is_uplink")) or status_key in (dev.get("active_geo_info") or {})
    return Wan(
        name=anzeige,
        angeschlossen=bool(w.get("up")),
        online=None if status is None else status == "online",
        aktiv=aktiv and bool(w.get("up")),
        speed=ganzzahl(w.get("speed")) if w.get("up") else None,
        latenz=latenz if w.get("up") else None,
        verfuegbar=float(verf) if isinstance(verf, (int, float)) else None,
    )


def gateway(devices: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """Das Gateway unter den UniFi-Geräten (UDM, USG, UXG – erkennbar auch an wan1)."""
    for d in devices:
        if d.get("type") in GATEWAY_TYPEN or "wan1" in d:
            return d
    return None


def lesen(
    devices: Sequence[Mapping[str, Any]],
    clients: Sequence[Mapping[str, Any]],
    bekannt: int | None = None,
) -> Stand | None:
    """Stand aus den Rohdaten; None ohne Gateway (dann ist UniFi für Heimnetz nicht da).

    `clients` sind die Geräte, die gerade verbunden sind; `bekannt` alle, die UniFi kennt (mindestens die verbundenen).
    """
    gw = gateway(devices)
    if gw is None:
        return None
    wans = tuple(w for k, s, a in WAN_SCHLUESSEL if (w := _wan(gw, k, s, a)) is not None)
    kabel = sum(1 for c in clients if c.get("is_wired"))
    netze = sorted({str(n) for c in clients if (n := c.get("network"))})
    return Stand(
        name=str(gw.get("name") or gw.get("model") or "UniFi"),
        modell=str(gw.get("model") or ""),
        verbunden=gw.get("state") == 1,
        wans=wans,
        geraete=len(devices),
        geraete_online=sum(1 for d in devices if d.get("state") == 1),
        clients_online=len(clients),
        clients_bekannt=max(len(clients), bekannt or 0),
        kabel=kabel,
        wlan=len(clients) - kabel,
        netze=tuple(netze),
    )


# ── Erkennung ──
def fritz_da(eingerichtet: bool, erreicht: float | None, unifi: bool, jetzt: float) -> bool:
    """Ist die FRITZ!Box für Heimnetz da? Allein immer (dann zeigt die Übersicht „antwortet nicht“); neben UniFi nur,
    solange sie zuletzt vor höchstens 24 h antwortete – eine abgebaute Box verschwindet so von selbst."""
    if not eingerichtet:
        return False
    if not unifi:
        return True
    return erreicht is not None and jetzt - erreicht <= FRITZ_HALTEN_S


def quellen(fritz: bool, unifi: bool) -> list[str]:
    return [q for q, an in ((FRITZ, fritz), (UNIFI, unifi)) if an]


def reiter(q: Sequence[str]) -> list[str]:
    """Reiter der Seite je nach gefundenen Routern, in der festen Reihenfolge."""
    da: set[str] = set(REITER_IMMER)
    if FRITZ in q:
        da |= set(REITER_FRITZ)
    if UNIFI in q:
        da |= set(REITER_UNIFI)
    return [r for r in REITER_ALLE if r in da]


# ── Übersicht ──
def _mbit_text(speed: int | None, sprache: str) -> str:
    if speed is None:
        return ""
    return f"{speed // 1000} Gbit/s" if speed >= 1000 and speed % 1000 == 0 else f"{speed} Mbit/s"


def leitung(s: Stand, internet: bool | None, sprache: str = DE) -> dict[str, Any]:
    """Pi → Gateway → WAN → Internet wie lagebild.leitung (Knoten mit Zustand, drei Drähte)."""
    aktiv = next((w for w in s.wans if w.aktiv), None)
    haupt = s.wans[0] if s.wans else None
    zeige = aktiv or haupt
    gw = "gut" if s.verbunden else "weg"
    if zeige is None or not s.verbunden:
        wan_z = ""
    elif not zeige.angeschlossen or zeige.online is False:
        wan_z = "weg"
    elif _reserve(s):
        wan_z = "warn"  # Reserve trägt, WAN 1 ist weg
    else:
        wan_z = "gut"  # auch Lastverteilung: WAN 1 läuft, ein anderes trägt mit
    zeilen: list[str] = []
    if zeige is not None:
        if zeige.angeschlossen:
            zeilen.append(
                " · ".join(
                    x
                    for x in (
                        _mbit_text(zeige.speed, sprache),
                        f"{zeige.latenz} ms" if zeige.latenz is not None else "",
                    )
                    if x
                )
            )
        else:
            zeilen.append(t("kein Link", sprache))
        if wan_z == "warn" and haupt is not None:
            zeilen.append(f"{haupt.name}: {_grund(haupt, sprache)}")
        for w in s.wans:
            if w is not zeige and not w.angeschlossen and wan_z != "warn":
                zeilen.append(t("{wan} nicht angeschlossen", sprache, wan=w.name))
    if not s.verbunden:
        inet = ""
    else:
        inet = "gut" if internet else "weg" if internet is False else ""
    return {
        "knoten": [
            {
                "teil": "pi",
                "zustand": "gut",
                "name": "Pi",
                "text": "Home Assistant",
            },
            {
                "teil": "gateway",
                "zustand": gw,
                "symbol": "🔷",
                "name": s.name,
                "text": t("{n} UniFi-Geräte", sprache, n=s.geraete)
                if s.verbunden
                else t("antwortet nicht", sprache),
            },
            {
                "teil": "zugang",
                "zustand": wan_z,
                "symbol": "🔌",
                "name": zeige.name if zeige else "WAN",
                "text": "\n".join(z for z in zeilen if z),
            },
            {
                "teil": "internet",
                "zustand": inet,
                "name": "Internet",
                "text": t("erreichbar", sprache)
                if inet == "gut"
                else t("getrennt", sprache)
                if inet == "weg"
                else t("unbekannt", sprache),
            },
        ],
        "draehte": [
            "" if s.verbunden else "weg",
            "weg" if wan_z == "weg" else "",
            "weg" if inet == "weg" else "",
        ],
        "hinweis": t(
            "{haupt}: {grund} – UniFi ist auf {aktiv} umgeschaltet.",
            sprache,
            haupt=haupt.name,
            grund=_grund(haupt, sprache),
            aktiv=aktiv.name,
        )
        if wan_z == "warn" and haupt is not None and aktiv is not None
        else "",
    }


def problem(s: Stand | None, sprache: str = DE) -> str | None:
    """Satz für den Kopf, wenn am UniFi-Gateway etwas nicht stimmt (sonst None)."""
    if s is None:
        return None
    if not s.verbunden:
        return t("UniFi-Gateway antwortet nicht", sprache)
    if _reserve(s):
        return t("{wan} weg – Reserve aktiv", sprache, wan=s.wans[0].name)
    return None


def _reserve(s: Stand) -> bool:
    """Ausfall auf die Reserve: ein anderes WAN trägt, und WAN 1 hat keinen Link oder kein Internet (nicht bloß
    Lastverteilung)."""
    aktiv = next((w for w in s.wans if w.aktiv), None)
    if not s.wans or aktiv is None or aktiv is s.wans[0]:
        return False
    haupt = s.wans[0]
    return not haupt.angeschlossen or haupt.online is False


def _grund(w: Wan, sprache: str) -> str:
    return t("kein Link", sprache) if not w.angeschlossen else t("kein Internet", sprache)
