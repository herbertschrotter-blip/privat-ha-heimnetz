"""IP-Plan als Sollwert (UniFi Etappe 3, 20.12.2026, Mockup 1.13) – ohne Home Assistant.

Der Plan kommt aus Herberts Excel-Liste (Blätter „IP-Plan“ und „Geräteliste“), eingelesen über Claude und gespeichert im
Speicher von Home Assistant (nie im Repo, nie mit Kennwörtern). Abgeglichen wird je Gerät über die Hardware-Adresse,
sonst über die IP: wie geplant, andere IP, falsches Netz, fehlt (geplant, nie gesehen) oder nicht im Plan.
Heimnetz ändert nichts in UniFi – „was tun“ ist ein Hinweis für den Besitzer.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from .sprache import DE, Ungueltig, t

HOECHSTENS_NETZE = 50
HOECHSTENS_GERAETE = 2000
TEXT_MAX = 200
OK, IP, NETZ, FEHLT, NEU = "ok", "ip", "netz", "fehlt", "neu"
STATUS = (IP, NETZ, FEHLT, NEU, OK)  # Reihenfolge der Gruppen: Abweichungen zuerst


@dataclass(frozen=True)
class Netz:
    name: str
    vlan: int | None
    subnetz: str  # „192.168.171.0/24“
    gateway: str = ""
    dhcp: str = ""  # „.200 – .249“
    bereiche: str = ""  # Freitext der festen Bereiche


@dataclass(frozen=True)
class PlanGeraet:
    name: str
    ip: str
    mac: str = ""  # groß, mit Doppelpunkten; "" = unbekannt
    modell: str = ""
    funktion: str = ""
    raum: str = ""
    eingebaut: bool | None = None
    bedienung: str = ""


@dataclass(frozen=True)
class Plan:
    quelle: str
    datum: str
    netze: tuple[Netz, ...]
    geraete: tuple[PlanGeraet, ...]


def mac_norm(roh: Any) -> str:
    s = "".join(c for c in str(roh or "").upper() if c in "0123456789ABCDEF")
    return ":".join(s[i : i + 2] for i in range(0, 12, 2)) if len(s) == 12 else ""


def _text(roh: Any) -> str:
    return str(roh or "").strip()[:TEXT_MAX]


def _ip(roh: Any) -> str:
    s = _text(roh)
    if not s:
        return ""
    try:
        return str(ipaddress.IPv4Address(s))
    except ValueError as err:
        raise Ungueltig(f"IP-Adresse „{s}“ ungültig") from err


def pruefen(roh: Mapping[str, Any]) -> Plan:
    """Plan aus dem Speicher oder vom Einlesen; wirft Ungueltig bei kaputten Einträgen."""
    netze_roh = roh.get("netze") or []
    geraete_roh = roh.get("geraete") or []
    if not isinstance(netze_roh, list) or not isinstance(geraete_roh, list):
        raise Ungueltig("Plan ungültig")
    if len(netze_roh) > HOECHSTENS_NETZE or len(geraete_roh) > HOECHSTENS_GERAETE:
        raise Ungueltig("Plan zu groß")
    netze = []
    for n in netze_roh:
        try:
            sub = str(ipaddress.IPv4Network(_text(n.get("subnetz")), strict=False))
        except ValueError as err:
            raise Ungueltig(f"Subnetz „{n.get('subnetz')}“ ungültig") from err
        vlan = n.get("vlan")
        netze.append(
            Netz(
                name=_text(n.get("name")),
                vlan=int(vlan) if isinstance(vlan, int) and 1 <= vlan <= 4094 else None,
                subnetz=sub,
                gateway=_ip(n.get("gateway")),
                dhcp=_text(n.get("dhcp")),
                bereiche=_text(n.get("bereiche")),
            )
        )
    geraete = []
    for g in geraete_roh:
        ein = g.get("eingebaut")
        geraete.append(
            PlanGeraet(
                name=_text(g.get("name")),
                ip=_ip(g.get("ip")),
                mac=mac_norm(g.get("mac")),
                modell=_text(g.get("modell")),
                funktion=_text(g.get("funktion")),
                raum=_text(g.get("raum")),
                eingebaut=ein if isinstance(ein, bool) else None,
                bedienung=_text(g.get("bedienung")),
            )
        )
    return Plan(_text(roh.get("quelle")), _text(roh.get("datum")), tuple(netze), tuple(geraete))


def als_dict(p: Plan) -> dict[str, Any]:
    return {
        "quelle": p.quelle,
        "datum": p.datum,
        "netze": [asdict(n) for n in p.netze],
        "geraete": [asdict(g) for g in p.geraete],
    }


def netz_von(ip: str, netze: Iterable[Netz]) -> Netz | None:
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return None
    return next((n for n in netze if a in ipaddress.IPv4Network(n.subnetz)), None)


@dataclass(frozen=True)
class Ist:
    """Ein Gerät, wie das Netz es kennt."""

    mac: str
    ip: str
    aktiv: bool
    name: str
    fest: bool = False
    netz: str = ""  # „Smart Home · VLAN 171“ (aus UniFi)


@dataclass(frozen=True)
class Treffer:
    status: str
    plan: PlanGeraet | None
    ist: Ist | None
    netz_plan: Netz | None = None
    netz_ist: Netz | None = None


def abgleich(plan: Plan, ist: Sequence[Ist]) -> list[Treffer]:
    """Je geplantem Gerät ein Treffer, dazu verbundene Geräte, die nicht im Plan stehen (nur in Netzen des Plans)."""
    je_mac = {i.mac.upper(): i for i in ist if i.mac}
    je_ip: dict[str, Ist] = {}
    for i in ist:
        if i.ip and (i.ip not in je_ip or (i.aktiv and not je_ip[i.ip].aktiv)):
            je_ip[i.ip] = i
    vergeben: set[str] = set()
    out: list[Treffer] = []
    zuerst = [g for g in plan.geraete if g.mac and g.mac in je_mac]  # Hardware-Adresse vor IP
    for g in zuerst:
        vergeben.add(g.mac)
    for g in plan.geraete:
        gefunden = je_mac.get(g.mac) if g.mac else None
        if (
            gefunden is None
            and g.ip
            and (k := je_ip.get(g.ip)) is not None
            and k.mac.upper() not in vergeben
        ):
            if not (
                g.mac and k.mac and g.mac != k.mac.upper()
            ):  # andere Hardware auf der Soll-IP: kein Treffer
                gefunden = k
        if gefunden is not None:
            vergeben.add(gefunden.mac.upper())
        np = netz_von(g.ip, plan.netze) if g.ip else None
        if gefunden is None:
            out.append(Treffer(FEHLT, g, None, np))
            continue
        ni = netz_von(gefunden.ip, plan.netze) if gefunden.ip else None
        if g.ip and np is not None and ni is not None and np != ni:
            status = NETZ
        elif g.ip and gefunden.ip and g.ip != gefunden.ip:
            status = IP
        else:
            status = OK
        out.append(Treffer(status, g, gefunden, np, ni))
    for i in ist:
        if i.aktiv and i.mac.upper() not in vergeben and (n := netz_von(i.ip, plan.netze)):
            out.append(Treffer(NEU, None, i, None, n))
    return out


def zahlen(treffer: Iterable[Treffer]) -> dict[str, int]:
    z = dict.fromkeys(STATUS, 0)
    for x in treffer:
        z[x.status] += 1
    return z


def _netzname(n: Netz | None) -> str:
    if n is None:
        return "–"
    return f"{n.name} {n.vlan}" if n.vlan else n.name


def was_tun(x: Treffer, sprache: str = DE) -> str:
    """Hinweis für den Besitzer (Heimnetz ändert nichts in UniFi)."""
    if x.status == IP and x.plan and x.ist:
        if x.ist.fest:
            return t(
                "In UniFi ist {ist} als feste IP eingetragen – auf {soll} ändern oder den Plan anpassen.",
                sprache,
                ist=x.ist.ip,
                soll=x.plan.ip,
            )
        return t("In UniFi beim Gerät „Feste IP“ = {soll} setzen.", sprache, soll=x.plan.ip)
    if x.status == NETZ:
        return t(
            "Das Gerät hängt im Netz {ist} statt {soll} – WLAN bzw. VLAN des Ports prüfen.",
            sprache,
            ist=_netzname(x.netz_ist),
            soll=_netzname(x.netz_plan),
        )
    if x.status == FEHLT and x.plan:
        if x.plan.eingebaut is False:
            return t("Laut Plan noch nicht eingebaut.", sprache)
        return t("Eingebaut, aber nie im Netz gesehen – Strom und WLAN prüfen.", sprache)
    if x.status == NEU:
        return t("Nicht im Plan – bei Bedarf in die Excel-Liste aufnehmen.", sprache)
    return ""


def kurz(x: Treffer, sprache: str = DE) -> str:
    """Rechte Spalte der Liste: „ist .30“, „ist im Default“, „nicht eingebaut“ …"""
    if x.status == IP and x.ist:
        return t("ist {ip}", sprache, ip="." + x.ist.ip.rsplit(".", 1)[-1])
    if x.status == NETZ:
        return t("ist im Netz {netz}", sprache, netz=_netzname(x.netz_ist))
    if x.status == FEHLT and x.plan:
        return (
            t("nicht eingebaut", sprache)
            if x.plan.eingebaut is False
            else t("nicht im Netz", sprache)
        )
    if x.status == NEU:
        return t("nicht im Plan", sprache)
    return t("online", sprache) if x.ist and x.ist.aktiv else t("offline", sprache)
