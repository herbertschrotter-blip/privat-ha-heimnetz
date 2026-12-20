"""UniFi-Gateway lesen und für die Übersicht aufbereiten – ohne Home Assistant (UniFi Etappe 1, 20.12.2026).

Eingang sind die Rohdaten, wie sie die HA-Integration „UniFi Network“ von der UniFi-Anlage hält (Listen von dicts aus
`stat/device` und `stat/sta`). Heimnetz liest nur. Hier entsteht der Stand für die Übersicht: das Gateway mit seinen
WAN-Anschlüssen, die UniFi-Geräte (Switches, Access Points) und die Zahl der Geräte im Netz.

Welche Router da sind, entscheidet `quellen`, welche Reiter es dann gibt, `reiter` (Herbert, 20.12.2026: zeigen, was da
ist – nur UniFi → keine FRITZ!Box-Teile; beide → alles zusammen).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from . import geraete as gr
from .ereignis import INFO, KRITISCH, WARNUNG, Ereignis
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
# Der Wächter liest noch nur die FRITZ!Box (für UniFi offen, Etappe 6).
REITER_UNIFI = ("uebersicht", "speedtest", "geraete", "internet", "verbrauch", "protokoll", "wol")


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
    # Etappe 2: Geräte je Hardware-Adresse, Access Points, WLAN-Netze, WAN im Detail
    clients: Mapping[str, Client] = field(default_factory=dict)
    aps: tuple[AccessPoint, ...] = ()
    wlan_netze: tuple[WlanNetz, ...] = ()
    wan_detail: tuple[WanDetail, ...] = ()
    topo: Knoten | None = None  # Etappe 3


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
    alle: Sequence[Mapping[str, Any]] = (),
    wlans: Sequence[Mapping[str, Any]] = (),
    netze: Mapping[str, str] | None = None,
    jetzt: float = 0.0,
    sprache: str = DE,
) -> Stand | None:
    """Stand aus den Rohdaten; None ohne Gateway (dann ist UniFi für Heimnetz nicht da).

    `clients` sind die Geräte, die gerade verbunden sind; `bekannt` alle, die UniFi kennt (mindestens die verbundenen).
    """
    gw = gateway(devices)
    if gw is None:
        return None
    wans = tuple(w for k, s, a in WAN_SCHLUESSEL if (w := _wan(gw, k, s, a)) is not None)
    cl = client_liste(clients, alle, devices, jetzt)
    online = [c for c in cl.values() if c.aktiv]
    kabel = sum(1 for c in online if c.kabel)
    netz_namen = sorted({c.netz for c in online if c.netz})
    return Stand(
        clients=cl,
        aps=tuple(access_points(devices)),
        wlan_netze=tuple(wlan_netze(wlans, netze or {}, cl, sprache)),
        wan_detail=tuple(wan_details(gw)),
        topo=topologie(devices, cl),
        name=str(gw.get("name") or gw.get("model") or "UniFi"),
        modell=str(gw.get("model") or ""),
        verbunden=gw.get("state") == 1,
        wans=wans,
        geraete=len(devices),
        geraete_online=sum(1 for d in devices if d.get("state") == 1),
        clients_online=len(online),
        clients_bekannt=max(len(cl), bekannt or 0),
        kabel=kabel,
        wlan=len(online) - kabel,
        netze=tuple(netz_namen),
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
def mbit_text(speed: int | None, sprache: str) -> str:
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
                        mbit_text(zeige.speed, sprache),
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


# ── Etappe 2: Geräte, Access Points, WLAN-Netze, WAN im Detail ──
BAND = {"ng": "2,4", "na": "5", "6e": "6"}
# „UniFi Network“ nimmt Geräte nie aus der Liste der verbundenen: wie dort gilt eines nach 5 min ohne Lebenszeichen
# als weg (option_detection_time 300 s)
ERKENNUNG_S = 300


@dataclass(frozen=True)
class Client:
    """Ein Gerät im UniFi-Netz (online aus `stat/sta`, sonst aus der Liste aller bekannten)."""

    mac: str
    name: str
    ip: str
    aktiv: bool
    netz: str
    vlan: int | None
    kabel: bool
    fest: bool  # feste IP in UniFi
    ap: str = ""  # Access Point (WLAN)
    band: str = ""  # „2,4“, „5“, „6“
    kanal: int | None = None
    ssid: str = ""
    signal: int | None = None  # dBm
    zufriedenheit: int | None = None  # %
    switch: str = ""  # Switch (Kabel)
    port: int | None = None
    link: int | None = None  # Mbit/s am Port
    rate_down: int | None = None  # Mbit/s der Verbindung
    rate_up: int | None = None
    hersteller: str = ""
    zuletzt: float | None = None  # zuletzt gesehen (offline)
    seit: float | None = None  # verbunden seit (online)
    ap_mac: str = ""  # Etappe 3: für die Topologie
    sw_mac: str = ""


def _mac(roh: Any) -> str:
    return str(roh or "").upper()


def _name_von(c: Mapping[str, Any]) -> str:
    return str(c.get("name") or c.get("hostname") or c.get("oui") or c.get("mac") or "")


def client_liste(
    online: Sequence[Mapping[str, Any]],
    alle: Sequence[Mapping[str, Any]],
    devices: Sequence[Mapping[str, Any]],
    jetzt: float,
) -> dict[str, Client]:
    """Alle Geräte je Hardware-Adresse (groß): verbundene mit Anschluss, bekannte offline mit „zuletzt“."""
    namen = {_mac(d.get("mac")): str(d.get("name") or d.get("model") or "") for d in devices}
    out: dict[str, Client] = {}
    for c in online:
        mac = _mac(c.get("mac"))
        if not mac:
            continue
        kabel = bool(c.get("is_wired"))
        gesehen = c.get("last_seen")
        weg = jetzt > 0 and isinstance(gesehen, (int, float)) and jetzt - gesehen > ERKENNUNG_S
        rx, tx = ganzzahl(c.get("rx_rate")), ganzzahl(c.get("tx_rate"))
        up = ganzzahl(c.get("uptime"))
        zufr = ganzzahl(c.get("satisfaction"))
        uplink = str(c.get("last_uplink_name") or "")
        out[mac] = Client(
            mac=mac,
            name=_name_von(c),
            ip=str(c.get("ip") or c.get("last_ip") or ""),
            aktiv=not weg,
            netz=str(c.get("network") or c.get("last_connection_network_name") or ""),
            vlan=ganzzahl(c.get("vlan")),
            kabel=kabel,
            fest=bool(c.get("use_fixedip")),
            ap="" if kabel else namen.get(_mac(c.get("ap_mac"))) or uplink,
            band="" if kabel else BAND.get(str(c.get("radio") or ""), ""),
            kanal=None if kabel else ganzzahl(c.get("channel")),
            ssid="" if kabel else str(c.get("essid") or ""),
            signal=None if kabel else ganzzahl(c.get("signal")),
            zufriedenheit=zufr if zufr is not None and zufr >= 0 else None,
            switch=(namen.get(_mac(c.get("sw_mac"))) or uplink) if kabel else "",
            port=ganzzahl(c.get("sw_port")) if kabel else None,
            link=ganzzahl(c.get("wired_rate_mbps")) if kabel else None,
            # UniFi zählt in kbit/s aus Sicht des Access Points (tx = zum Gerät)
            rate_down=None if kabel or tx is None else tx // 1000,
            rate_up=None if kabel or rx is None else rx // 1000,
            hersteller=str(c.get("oui") or ""),
            ap_mac="" if kabel else _mac(c.get("ap_mac")),
            sw_mac=_mac(c.get("sw_mac")) if kabel else "",
            seit=jetzt - up if up is not None and not weg else None,
            zuletzt=float(gesehen) if weg and isinstance(gesehen, (int, float)) else None,
        )
    for c in alle:
        mac = _mac(c.get("mac"))
        if not mac or mac in out:
            continue
        zuletzt = c.get("last_seen")
        out[mac] = Client(
            mac=mac,
            name=_name_von(c),
            ip=str(
                (c.get("fixed_ip") if c.get("use_fixedip") else None)
                or c.get("last_ip")
                or c.get("ip")
                or ""
            ),
            aktiv=False,
            netz=str(c.get("last_connection_network_name") or c.get("network") or ""),
            vlan=None,
            kabel=bool(c.get("is_wired")),
            fest=bool(c.get("use_fixedip")),
            hersteller=str(c.get("oui") or ""),
            zuletzt=float(zuletzt) if isinstance(zuletzt, (int, float)) else None,
        )
    # Offline kennt UniFi das VLAN nicht: aus dem Netz der verbundenen Geräte (sonst zwei Gruppen je Netz)
    vlan_je_netz = {c.netz: c.vlan for c in out.values() if c.netz and c.vlan}
    return {
        mac: replace(c, vlan=vlan_je_netz.get(c.netz)) if c.vlan is None and c.netz else c
        for mac, c in out.items()
    }


def anschluss(c: Client, sprache: str = DE) -> str:
    """Zweite Zeile der Liste: „U7 Outdoor · −62 dBm“ bzw. „Port 14 · 1 Gbit/s“."""
    if not c.aktiv:
        return ""
    if c.kabel:
        teile = [f"{t('Port', sprache)} {c.port}" if c.port is not None else c.switch]
        if c.link:
            teile.append(mbit_text(c.link, sprache))
        return " · ".join(x for x in teile if x)
    teile = [c.ap, f"{c.signal} dBm".replace("-", "−") if c.signal is not None else ""]
    return " · ".join(x for x in teile if x)


def balken(signal: int | None) -> int | None:
    """WLAN-Signal in 1 … 4 Balken (−55 dBm und besser: 4)."""
    if signal is None:
        return None
    for grenze, n in ((-55, 4), (-65, 3), (-75, 2)):
        if signal >= grenze:
            return n
    return 1


def netz_text(c: Client) -> str:
    """Gruppe „nach Netz“: Name mit VLAN, wo es eines gibt („Smart Home · VLAN 171“)."""
    if not c.netz:
        return "UniFi"
    return f"{c.netz} · VLAN {c.vlan}" if c.vlan else c.netz


@dataclass(frozen=True)
class Funk:
    band: str
    kanal: int | None
    geraete: int
    auslastung: int | None  # % der Kanalzeit


@dataclass(frozen=True)
class AccessPoint:
    name: str
    verbunden: bool
    funk: tuple[Funk, ...]


def access_points(devices: Sequence[Mapping[str, Any]]) -> list[AccessPoint]:
    out = []
    for d in devices:
        # Access Points, aber auch Gateways mit eigenem WLAN (Dream Router, Express)
        if d.get("type") != "uap" and not d.get("radio_table_stats"):
            continue
        funk = tuple(
            Funk(
                band=BAND.get(str(r.get("radio") or ""), ""),
                kanal=ganzzahl(r.get("channel")),
                geraete=ganzzahl(r.get("num_sta")) or 0,
                auslastung=ganzzahl(r.get("cu_total")),
            )
            for r in d.get("radio_table_stats") or []
            if isinstance(r, Mapping)
        )
        name = str(d.get("name") or d.get("model") or "Access Point")
        out.append(AccessPoint(name, d.get("state") == 1, funk))
    return out


@dataclass(frozen=True)
class WlanNetz:
    name: str
    netz: str
    band: str  # „2,4 GHz“, „5 GHz“, „2,4 und 5 GHz“
    geraete: int


def wlan_netze(
    wlans: Sequence[Mapping[str, Any]],
    netze: Mapping[str, str],
    cl: Mapping[str, Client],
    sprache: str = DE,
) -> list[WlanNetz]:
    """WLAN-Netze mit dem Netz dahinter (Name aus `networkconf`) und der Zahl verbundener Geräte."""
    band = {"2g": "2,4 GHz", "5g": "5 GHz", "6g": "6 GHz", "both": t("2,4 und 5 GHz", sprache)}
    out = []
    for w in wlans:
        if w.get("enabled") is False:
            continue
        name = str(w.get("name") or "")
        # „UniFi Network“ lädt die Netze meist nicht: dann das Netz der Geräte in diesem WLAN
        im_wlan = [c.netz for c in cl.values() if c.ssid == name and c.netz]
        netz = netze.get(str(w.get("networkconf_id") or ""), "") or (
            max(set(im_wlan), key=im_wlan.count) if im_wlan else ""
        )
        out.append(
            WlanNetz(
                name=name,
                netz=netz,
                band=band.get(str(w.get("wlan_band") or ""), ""),
                geraete=sum(1 for c in cl.values() if c.aktiv and c.ssid == name),
            )
        )
    return out


@dataclass(frozen=True)
class WanDetail:
    wan: Wan
    primaer: bool
    anbieter: str
    typ: str  # „PPPoE“ oder „“
    ziele: tuple[tuple[str, int], ...]  # (Ziel, Latenz ms)
    down: float | None  # Mbit/s jetzt
    up: float | None
    anschluss: int | None  # Port am Gateway


def wan_details(dev: Mapping[str, Any] | None) -> list[WanDetail]:
    if dev is None:
        return []
    out = []
    geo = dev.get("active_geo_info") or {}
    for i, (key, sk, anzeige) in enumerate(WAN_SCHLUESSEL):
        w = _wan(dev, key, sk, anzeige)
        if w is None:
            continue
        roh = dev.get(key) or {}
        stats = (dev.get("uptime_stats") or {}).get(sk) or {}
        ziele = tuple(
            (str(m.get("target")), lat)
            for m in stats.get("alerting_monitors") or []
            if isinstance(m, Mapping) and (lat := ganzzahl(m.get("latency_average"))) is not None
        )
        ifname = str(roh.get("uplink_ifname") or roh.get("ifname") or "")
        rx, tx = roh.get("rx_bytes-r"), roh.get("tx_bytes-r")
        an = w.angeschlossen
        out.append(
            WanDetail(
                wan=w,
                primaer=i == 0,
                anbieter=str((geo.get(sk) or {}).get("isp_name") or "") if an else "",
                typ="PPPoE" if ifname.startswith("ppp") else "",
                ziele=ziele if an else (),
                down=round(rx * 8 / 1e6, 1) if isinstance(rx, (int, float)) and an else None,
                up=round(tx * 8 / 1e6, 1) if isinstance(tx, (int, float)) and an else None,
                anschluss=ganzzahl(roh.get("port_idx")),
            )
        )
    return out


def als_geraete(cl: Mapping[str, Client]) -> dict[str, gr.Geraet]:
    """Für die gemeinsame Geräteliste: LAN oder WLAN wie bei der Box, Adressquelle fest (Static) oder DHCP."""
    return {
        mac: gr.Geraet(
            mac=mac,
            ip=c.ip,
            aktiv=c.aktiv,
            name=c.name,
            art="LAN" if c.kabel else "WLAN",
            quelle="Static" if c.fest else "DHCP",
        )
        for mac, c in cl.items()
    }


# ── Verlauf und Wechsel der WANs (Heimnetz merkt sich je Abruf: online, aktiv, Latenz) ──
def wan_zeilen(s: Stand, jetzt: float) -> list[tuple[float, str, bool, bool, int | None]]:
    return [
        (jetzt, w.name, bool(w.angeschlossen and w.online is not False), w.aktiv, w.latenz)
        for w in s.wans
    ]


def wan_ereignisse(alt: Stand | None, neu: Stand, sprache: str = DE) -> list[Ereignis]:
    """Journal (Art „wan“): ein WAN fällt aus oder kommt wieder, das Internet wechselt auf ein anderes WAN."""
    if alt is None or not neu.verbunden or not alt.verbunden:
        return []
    out: list[Ereignis] = []
    vorher = {w.name: w for w in alt.wans}
    for w in neu.wans:
        a = vorher.get(w.name)
        if a is None:
            continue
        war = a.angeschlossen and a.online is not False
        ist = w.angeschlossen and w.online is not False
        if war and not ist:
            grund = t("kein Link", sprache) if not w.angeschlossen else t("kein Internet", sprache)
            out.append(
                Ereignis("wan", KRITISCH if w is neu.wans[0] else WARNUNG, f"{w.name}: {grund}")
            )
        elif ist and not war:
            out.append(Ereignis("wan", INFO, t("{wan} wieder online", sprache, wan=w.name)))
    a_akt = next((w.name for w in alt.wans if w.aktiv), None)
    n_akt = next((w.name for w in neu.wans if w.aktiv), None)
    if a_akt and n_akt and a_akt != n_akt:
        out.append(
            Ereignis(
                "wan",
                WARNUNG if neu.wans and n_akt != neu.wans[0].name else INFO,
                t("Internet läuft jetzt über {wan}", sprache, wan=n_akt),
            )
        )
    return out


def verlauf(
    zeilen: Sequence[tuple[float, str, bool, bool, int | None]],
    von: float,
    bis: float,
    schritt: float,
) -> dict[str, Any]:
    """Latenz (des aktiven WANs) und Zustand je Abschnitt: „“ gut, „res“ Reserve trägt, „weg“ kein WAN online,
    None ohne Aufzeichnung. Dazu Mittel, Maximum und Verfügbarkeit über alles."""
    n = max(1, round((bis - von) / schritt))
    lat: list[list[int]] = [[] for _ in range(n)]
    zustand: list[set[str]] = [set() for _ in range(n)]
    je_t: dict[float, list[tuple[str, bool, bool, int | None]]] = {}
    for t_, w, on, ak, la in zeilen:
        if von <= t_ < bis:
            je_t.setdefault(t_, []).append((w, on, ak, la))
    gut = alle = 0
    for t_, ws in je_t.items():
        i = min(n - 1, int((t_ - von) // schritt))
        aktiv = next((x for x in ws if x[2]), None)
        online = any(x[1] for x in ws)
        alle += 1
        gut += online
        if not online:
            zustand[i].add("weg")
        elif aktiv is not None and aktiv[0] != ws[0][0]:
            zustand[i].add("res")
        else:
            zustand[i].add("")
        if aktiv is not None and aktiv[3] is not None:
            lat[i].append(aktiv[3])
    werte = [la for x in lat for la in x]
    return {
        "latenz": [round(sum(x) / len(x), 1) if x else None for x in lat],
        "band": [
            None if not z else "weg" if "weg" in z else "res" if "res" in z else "" for z in zustand
        ],
        "mittel": round(sum(werte) / len(werte), 1) if werte else None,
        "max": max(werte) if werte else None,
        "verfuegbar": round(100 * gut / alle, 1) if alle else None,
    }


# ── Etappe 3: Topologie (Internet → Gateway → Switch-Ports → Access Point → Geräte) ──
TYP = {"udm": "gateway", "ugw": "gateway", "uxg": "gateway", "usw": "switch", "uap": "ap"}


@dataclass(frozen=True)
class Knoten:
    art: str  # gateway, switch, ap, geraet
    name: str
    mac: str
    ip: str = ""
    port: int | None = None  # Port am übergeordneten Gerät
    poe: float | None = None  # W an diesem Port
    link: int | None = None  # Mbit/s
    verbunden: bool = True
    netz: str = ""  # „Smart Home · VLAN 171“ (Geräte)
    vlan: int | None = None
    signal: int | None = None
    ports: tuple[int, int] | None = None  # Switch: (belegt, gesamt)
    kinder: tuple[Knoten, ...] = ()
    wlan: tuple[Knoten, ...] = ()  # Access Point: Geräte im WLAN (die Seite zeigt sie gruppiert)


def _poe(dev: Mapping[str, Any], port: int | None) -> float | None:
    for p in dev.get("port_table") or []:
        if isinstance(p, Mapping) and p.get("port_idx") == port:
            try:
                w = float(p.get("poe_power") or 0)
            except TypeError, ValueError:
                return None
            return round(w, 1) if w > 0 else None
    return None


def topologie(devices: Sequence[Mapping[str, Any]], cl: Mapping[str, Client]) -> Knoten | None:
    """Baum ab dem Gateway: UniFi-Geräte an ihrem Uplink (Port), Kabel-Geräte am Switch-Port, WLAN-Geräte am
    Access Point. Nur verbundene Geräte; ohne Gateway None."""
    je_mac = {_mac(d.get("mac")): d for d in devices if d.get("mac")}
    gw = gateway(devices)
    if gw is None:
        return None

    def uplink(d: Mapping[str, Any]) -> tuple[str, int | None]:
        u = d.get("uplink") or d.get("last_uplink") or {}
        return _mac(u.get("uplink_mac")), ganzzahl(u.get("uplink_remote_port"))

    def geraet(c: Client) -> Knoten:
        return Knoten(
            art="geraet",
            name=c.name,
            mac=c.mac,
            ip=c.ip,
            port=c.port,
            link=c.link,
            netz=netz_text(c),
            vlan=c.vlan,
            signal=c.signal,
        )

    def knoten(
        d: Mapping[str, Any], port: int | None, oben: Mapping[str, Any] | None, tiefe: int
    ) -> Knoten:
        mac = _mac(d.get("mac"))
        kinder: list[tuple[int, Knoten]] = []
        if tiefe < 8:  # Schutz vor Schleifen in kaputten Daten
            for m, x in je_mac.items():
                if m != mac and uplink(x)[0] == mac:
                    p = uplink(x)[1]
                    kinder.append((p or 999, knoten(x, p, d, tiefe + 1)))
        for c in cl.values():
            if c.aktiv and c.kabel and c.sw_mac == mac:
                kinder.append((c.port or 999, geraet(c)))
        kinder.sort(key=lambda k: (k[0], k[1].name.lower()))
        wlan = tuple(
            sorted(
                (geraet(c) for c in cl.values() if c.aktiv and not c.kabel and c.ap_mac == mac),
                key=lambda k: k.name.lower(),
            )
        )
        tabelle = [p for p in d.get("port_table") or [] if isinstance(p, Mapping)]
        art = TYP.get(str(d.get("type") or ""), "switch" if tabelle else "geraet")
        if d is gw:
            art = "gateway"
        return Knoten(
            art=art,
            name=str(d.get("name") or d.get("model") or ""),
            mac=mac,
            ip=str(d.get("ip") or ""),
            port=port,
            poe=_poe(oben, port) if oben is not None else None,
            verbunden=d.get("state") == 1,
            ports=(sum(1 for p in tabelle if p.get("up")), len(tabelle))
            if art == "switch" and tabelle
            else None,
            kinder=tuple(k for _, k in kinder),
            wlan=wlan,
        )

    return knoten(gw, None, None, 0)


# ── Etappe 4: Verbrauch aus den Berichten der UniFi-Anlage (stat/report) ──
GB = 1e9


def _sek(ms: Any) -> float | None:
    return float(ms) / 1000 if isinstance(ms, (int, float)) else None


def site_tage(
    zeilen: Sequence[Mapping[str, Any]],
) -> list[tuple[float, float, float]]:
    """Tagesbericht des Gateways (daily.site) → (Tagesbeginn in s, ↓ GB, ↑ GB) über alle WANs."""
    out = []
    for z in zeilen:
        t = _sek(z.get("time"))
        if t is None:
            continue
        down = sum(float(z.get(f"{w}-rx_bytes") or 0) for w in ("wan", "wan2"))
        up = sum(float(z.get(f"{w}-tx_bytes") or 0) for w in ("wan", "wan2"))
        out.append((t, round(down / GB, 3), round(up / GB, 3)))
    return out


@dataclass(frozen=True)
class Verbrauch:
    mac: str
    name: str
    netz: str
    vlan: int | None
    kabel: bool
    down: float  # GB
    up: float
    anzahl: int = 1  # > 1: zusammengefasste Zeile („Smart Home (29 Geräte)“)


def je_geraet(zeilen: Sequence[Mapping[str, Any]], cl: Mapping[str, Client]) -> list[Verbrauch]:
    """Berichte je Gerät (hourly.user / daily.user) über den Zeitraum summiert, größter zuerst. UniFi zählt aus Sicht
    des Netzes: tx_bytes = zum Gerät (↓), rx_bytes = vom Gerät (↑)."""
    summe: dict[str, list[float]] = {}
    for z in zeilen:
        mac = _mac(z.get("user") or z.get("mac"))
        if not mac:
            continue
        s = summe.setdefault(mac, [0.0, 0.0])
        s[0] += float(z.get("tx_bytes") or 0)
        s[1] += float(z.get("rx_bytes") or 0)
    out = []
    for mac, (d, u) in summe.items():
        if d + u <= 0:
            continue
        c = cl.get(mac)
        out.append(
            Verbrauch(
                mac=mac,
                name=c.name if c else mac,
                netz=netz_text(c) if c else "",
                vlan=c.vlan if c else None,
                kabel=bool(c and c.kabel),
                down=round(d / GB, 3),
                up=round(u / GB, 3),
            )
        )
    return sorted(out, key=lambda v: -(v.down + v.up))


def zusammenfassen(
    liste: Sequence[Verbrauch], anteil: float = 0.01, ab: int = 5
) -> list[Verbrauch]:
    """Viele kleine Geräte eines Netzes (je unter `anteil` vom Ganzen, mindestens `ab` Stück) als eine Zeile."""
    gesamt = sum(v.down + v.up for v in liste) or 1.0
    klein: dict[str, list[Verbrauch]] = {}
    for v in liste:
        if v.netz and (v.down + v.up) / gesamt < anteil:
            klein.setdefault(v.netz, []).append(v)
    zusammen = {n: g for n, g in klein.items() if len(g) >= ab}
    raus = {v.mac for g in zusammen.values() for v in g}
    out = [v for v in liste if v.mac not in raus]
    for n, g in zusammen.items():
        out.append(
            Verbrauch(
                mac="",
                name=n.split(" · ")[0],
                netz=n,
                vlan=g[0].vlan,
                kabel=False,
                down=round(sum(v.down for v in g), 3),
                up=round(sum(v.up for v in g), 3),
                anzahl=len(g),
            )
        )
    return sorted(out, key=lambda v: -(v.down + v.up))


def je_netz(liste: Sequence[Verbrauch]) -> list[tuple[str, int | None, float]]:
    """(Netz, VLAN, GB) größter zuerst."""
    s: dict[str, list[Any]] = {}
    for v in liste:
        n = s.setdefault(v.netz.split(" · ")[0] or "–", [v.vlan, 0.0])
        n[1] += v.down + v.up
    return sorted(((n, x[0], round(x[1], 3)) for n, x in s.items()), key=lambda x: -x[2])


def dpi_an(zeilen: Sequence[Mapping[str, Any]]) -> bool:
    """Liefert die Datenverkehrserkennung Daten (sitedpi by_app)?"""
    return any(isinstance(z, Mapping) and z.get("by_app") for z in zeilen)
