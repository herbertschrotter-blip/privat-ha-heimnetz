"""Wake on LAN (Reiter 1.12 und Fenster 3.9, Herbert 11.12.2026): Geräte, die in Home Assistant mit der Integration
„Wake on LAN“ eingerichtet sind, anzeigen und einschalten, Zeitpläne, Kandidaten aus der Geräteliste, Prüfen.

Rein fachlich, ohne Home Assistant: Hardware-Adressen, Magic Packet, Zeitpläne mit österreichischen Feiertagen,
Eignung eines Geräts und die Texte fürs Journal. Heimnetz schaltet nur ein, nie aus.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .sprache import DE, Ungueltig, merke, t

ART = "wol"  # Journal und Warnungen
WARTEN_S = (
    300  # so lange nach dem Paket auf ein Lebenszeichen warten (ein PC braucht meist 1–3 min)
)
PROBE_S = 5  # so oft beim Warten nachsehen
AUS_WARTEN_S = 900  # Prüfen (3.9): so lange darauf warten, dass das Gerät aus dem Netz ist
AUS_PROBEN = 2  # so viele Proben in Folge ohne Antwort: gilt als aus
ERGEBNIS_ZEIGEN_S = 1800  # „nicht aufgewacht“ bleibt so lange in der Liste stehen
HOECHSTENS_PLAENE = 20
PORT = 9
TAGE_KURZ = (
    merke("Mo"),
    merke("Di"),
    merke("Mi"),
    merke("Do"),
    merke("Fr"),
    merke("Sa"),
    merke("So"),
)

# Was man am Gerät einstellt (3.9 „Vorbereiten“); nur diese Schlüssel werden gespeichert
HAKEN = (
    "bios_wol",
    "bios_tief",
    "nic_magic",
    "nic_aus",
    "nic_wecken",
    "schnellstart",
    "linux_ethtool",
    "nas_wol",
    "tv_mobil",
)

_MAC = re.compile(r"^[0-9A-F]{12}$")
_ZEIT = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


# ── Hardware-Adresse und Paket ──


def mac_norm(roh: object) -> str | None:
    """„00-11-22-33-44-55“, „0011.2233.4455“ … → „00:11:22:33:44:55“; sonst None."""
    s = re.sub(r"[^0-9A-Fa-f]", "", str(roh or "")).upper()
    if not _MAC.match(s) or s in ("000000000000", "FFFFFFFFFFFF"):
        return None
    return ":".join(s[i : i + 2] for i in range(0, 12, 2))


def mac_kurz(mac: str) -> str:
    """Nur die letzten zwei Bytes für die Seite („…:44:55“) – die volle Adresse zeigt Heimnetz nie."""
    return "…:" + mac[-5:] if mac else ""


def magic_packet(mac: str) -> bytes:
    """6 × FF, dann 16 × die Hardware-Adresse."""
    norm = mac_norm(mac)
    if norm is None:
        raise Ungueltig(merke("Ungültige Hardware-Adresse"))
    return b"\xff" * 6 + bytes.fromhex(norm.replace(":", "")) * 16


def broadcast_von(ip: str) -> str:
    """Broadcast des Heimnetzes für eine Adresse (/24, wie es die FRITZ!Box verteilt); ohne Adresse der allgemeine."""
    teile = str(ip or "").split(".")
    if len(teile) == 4 and all(p.isdigit() and int(p) < 256 for p in teile):
        return ".".join([*teile[:3], "255"])
    return "255.255.255.255"


# ── Feiertage (Österreich) ──


def ostern(jahr: int) -> date:
    """Ostersonntag (gregorianisch, Verfahren nach Meeus/Jones/Butcher)."""
    a, b, c = jahr % 19, jahr // 100, jahr % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    monat = (h + l_ - 7 * m + 114) // 31
    tag = (h + l_ - 7 * m + 114) % 31 + 1
    return date(jahr, monat, tag)


def feiertage_at(jahr: int) -> frozenset[date]:
    """Gesetzliche Feiertage in Österreich (bundesweit)."""
    o = ostern(jahr)
    fest = [(1, 1), (1, 6), (5, 1), (8, 15), (10, 26), (11, 1), (12, 8), (12, 25), (12, 26)]
    beweglich = [
        o + timedelta(days=n) for n in (1, 39, 50, 60)
    ]  # Ostermontag, Himmelfahrt, Pfingstmontag, Fronleichnam
    return frozenset([date(jahr, m, d) for m, d in fest] + beweglich)


def ist_feiertag(tag: date) -> bool:
    return tag in feiertage_at(tag.year)


def haken_pruefen(roh: object) -> dict[str, bool]:
    """Haken aus 3.9 „Vorbereiten“: nur bekannte Schlüssel, nur Wahrheitswerte."""
    if not isinstance(roh, dict):
        return {}
    return {k: v for k, v in roh.items() if k in HAKEN and isinstance(v, bool)}


def haken_laden(roh: object) -> dict[str, dict[str, bool]]:
    """Gespeicherte Haken je Hardware-Adresse."""
    if not isinstance(roh, dict):
        return {}
    out: dict[str, dict[str, bool]] = {}
    for k, v in roh.items():
        if (mac := mac_norm(k)) is not None and (h := haken_pruefen(v)):
            out[mac] = h
    return out


# ── Zeitpläne ──


@dataclass(frozen=True)
class Plan:
    """Zu einer Uhrzeit an gewählten Tagen einschalten – nur wenn das Gerät nicht schon läuft."""

    id: str
    mac: str
    zeit: str  # „07:00“, Ortszeit von Home Assistant
    tage: tuple[int, ...]  # 0 = Montag
    ohne_feiertage: bool = False
    nachsenden: bool = True  # nach WARTEN_S ohne Lebenszeichen einmal neu senden
    warnen: bool = True  # klappt es nicht: über das Ziel der Warnungen melden
    an: bool = True

    def als_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tage"] = list(self.tage)
        return d


def plan_pruefen(roh: Mapping[str, Any], macs: Iterable[str]) -> Plan:
    """Eingabe der Seite bzw. gespeicherter Plan → Plan; nur für ein Gerät mit Wake on LAN (`macs`)."""
    mac = mac_norm(roh.get("mac"))
    if mac is None or mac not in set(macs):
        raise Ungueltig(merke("Dieses Gerät hat kein Wake on LAN"))
    zeit = str(roh.get("zeit") or "")
    if not _ZEIT.match(zeit):
        raise Ungueltig(merke("Uhrzeit fehlt oder ist ungültig"))
    tage = roh.get("tage")
    if not isinstance(tage, list | tuple):
        raise Ungueltig(merke("Mindestens einen Tag wählen"))
    tage_ = tuple(sorted({int(x) for x in tage if isinstance(x, int) and 0 <= x <= 6}))
    if not tage_:
        raise Ungueltig(merke("Mindestens einen Tag wählen"))
    pid = str(roh.get("id") or "") or secrets.token_hex(4)
    if not re.fullmatch(r"[0-9a-f]{1,16}", pid):
        raise Ungueltig(merke("Diesen Zeitplan gibt es nicht (mehr)"))
    return Plan(
        id=pid,
        mac=mac,
        zeit=zeit,
        tage=tage_,
        ohne_feiertage=bool(roh.get("ohne_feiertage", False)),
        nachsenden=bool(roh.get("nachsenden", True)),
        warnen=bool(roh.get("warnen", True)),
        an=bool(roh.get("an", True)),
    )


def plaene_laden(roh: object) -> list[Plan]:
    """Gespeicherte Pläne; Kaputtes fällt weg (Geräte prüft erst die Anzeige – eines kann nur gerade fehlen)."""
    out: list[Plan] = []
    for r in roh if isinstance(roh, list) else []:
        if not isinstance(r, dict) or (mac := mac_norm(r.get("mac"))) is None:
            continue
        try:
            out.append(plan_pruefen(r, [mac]))
        except ValueError, TypeError:  # Ungueltig ist ein ValueError
            continue
    return out[:HOECHSTENS_PLAENE]


def _passt(p: Plan, tag: date) -> bool:
    return tag.weekday() in p.tage and not (p.ohne_feiertage and ist_feiertag(tag))


def faellig(p: Plan, jetzt: datetime) -> bool:
    """Gilt der Plan in dieser Minute (Ortszeit von `jetzt`)?"""
    return p.an and jetzt.strftime("%H:%M") == p.zeit and _passt(p, jetzt.date())


def naechster(p: Plan, jetzt: datetime) -> datetime | None:
    """Nächster Zeitpunkt nach `jetzt` (höchstens drei Wochen voraus); aus → None."""
    if not p.an:
        return None
    h, m = (int(x) for x in p.zeit.split(":"))
    for n in range(22):
        tag = jetzt.date() + timedelta(days=n)
        kandidat = jetzt.replace(
            year=tag.year, month=tag.month, day=tag.day, hour=h, minute=m, second=0, microsecond=0
        )
        if kandidat > jetzt and _passt(p, tag):
            return kandidat
    return None


def tage_text(tage: Iterable[int], sprache: str = DE) -> str:
    """(0, 1, 2, 3, 4) → „Mo–Fr“, (6,) → „So“, (0, 2, 4) → „Mo, Mi, Fr“, alle → „täglich“."""
    t_ = sorted(set(tage))
    if len(t_) == 7:
        return t("täglich", sprache)
    gruppen: list[list[int]] = []
    for x in t_:
        if gruppen and x == gruppen[-1][-1] + 1:
            gruppen[-1].append(x)
        else:
            gruppen.append([x])
    kurz = [t(k, sprache) for k in TAGE_KURZ]
    return ", ".join(
        f"{kurz[g[0]]}–{kurz[g[-1]]}" if len(g) >= 3 else ", ".join(kurz[x] for x in g)
        for g in gruppen
    )


def plan_text(p: Plan, sprache: str = DE) -> str:
    return f"{tage_text(p.tage, sprache)} {p.zeit}"


# ── Eignung (Kandidaten in 3.9) ──

_LAPTOP = re.compile(r"laptop|notebook|macbook|book\b|thinkpad|latitude|elitebook|surface", re.I)
NICHT = ("mobil", "smart", "kamera", "haushalt", "netz", "drucker")


def eignung(kat: str, verbindung: str, name: str) -> tuple[str, str] | None:
    """(gruppe, hinweis): „gut“ = PC, Server, NAS per Kabel; „weitere“ = meist nicht weckbar (Laptop nur aus dem
    Standby, Fernseher oder WLAN unsicher, unbekannt); None = nicht weckbar (Handy, Steckdose …)."""
    kabel = verbindung in ("LAN", "Powerline")
    if kat in NICHT:
        return None
    if _LAPTOP.search(name or ""):
        return ("weitere", "standby")
    if kat == "medien":
        return ("weitere", "wlan" if not kabel else "")
    if not kabel:
        return ("weitere", "wlan") if kat == "computer" else None
    if kat == "computer":
        return ("gut", "")
    return ("weitere", "")


# ── Zustand und Texte ──


def zustand(im_netz: bool | None, weckt: bool, fehler: bool) -> str:
    """an, weckt, fehler (nicht aufgewacht) oder aus."""
    if im_netz:
        return "an"
    if weckt:
        return "weckt"
    return "fehler" if fehler else "aus"


def dauer_kurz(sekunden: float) -> str:
    """1:48 (Minuten:Sekunden)."""
    s = max(0, int(sekunden))
    return f"{s // 60}:{s % 60:02d}"


def text_gedrueckt(name: str, wer: str, sprache: str = DE) -> str:
    return (
        t("{name}: Einschalten gedrückt ({wer})", sprache, name=name, wer=wer)
        if wer
        else t("{name}: Einschalten gedrückt", sprache, name=name)
    )


def text_da(name: str, sekunden: float, quelle: str, sprache: str = DE) -> str:
    wie = {
        "plan": t("Zeitplan", sprache),
        "test": t("Prüfen", sprache),
    }.get(quelle, t("Knopf", sprache))
    return t(
        "{name}: nach {dauer} im Netz ({wie})",
        sprache,
        name=name,
        dauer=dauer_kurz(sekunden),
        wie=wie,
    )


def text_nicht_da(name: str, minuten: int, sprache: str = DE) -> str:
    return t("{name}: nach {n} Minuten nicht im Netz", sprache, name=name, n=minuten)


def text_nachgesendet(name: str, sprache: str = DE) -> str:
    return t("{name}: kein Lebenszeichen – Paket nochmal gesendet", sprache, name=name)


def text_plan(name: str, zeit: str, sprache: str = DE) -> str:
    return t("{name}: Zeitplan {zeit} – eingeschaltet", sprache, name=name, zeit=zeit)


def text_eingerichtet(name: str, sprache: str = DE) -> str:
    return t("{name}: Wake on LAN eingerichtet", sprache, name=name)


def text_warnung(name: str, sprache: str = DE) -> str:
    return t("{name} ist nach dem Einschalten nicht ins Netz gekommen", sprache, name=name)
