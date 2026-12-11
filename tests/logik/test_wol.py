"""Wake on LAN (1.12/3.9, Herbert 11.12.2026): Hardware-Adresse, Magic Packet, Feiertage, Zeitpläne, Eignung, Texte."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from logik import wol
from logik.sprache import DE, ENG, Ungueltig

WIEN = ZoneInfo("Europe/Vienna")
MAC = "00:11:22:AB:CD:EF"


def test_mac_norm_kurz_und_paket():
    assert wol.mac_norm("00-11-22-ab-cd-ef") == MAC
    assert wol.mac_norm("0011.22AB.CDEF") == MAC
    assert wol.mac_norm("ff:ff:ff:ff:ff:ff") is None and wol.mac_norm("xyz") is None
    assert wol.mac_kurz(MAC) == "…:CD:EF"
    p = wol.magic_packet(MAC)
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("001122ABCDEF")
    with pytest.raises(Ungueltig):
        wol.magic_packet("kaputt")


def test_broadcast_von():
    assert wol.broadcast_von("192.168.170.61") == "192.168.170.255"
    assert wol.broadcast_von("") == "255.255.255.255"


def test_feiertage_oesterreich():
    assert wol.ostern(2026) == date(2026, 4, 5) and wol.ostern(2027) == date(2027, 3, 28)
    f = wol.feiertage_at(2026)
    assert date(2026, 4, 6) in f  # Ostermontag
    assert date(2026, 6, 4) in f  # Fronleichnam
    assert date(2026, 10, 26) in f and date(2026, 12, 8) in f
    assert date(2026, 12, 11) not in f and len(f) == 13


def _plan(**w):
    return wol.plan_pruefen({"mac": MAC, "zeit": "07:00", "tage": [0, 1, 2, 3, 4], **w}, [MAC])


def test_plan_pruefen_und_fehler():
    p = _plan()
    assert p.tage == (0, 1, 2, 3, 4) and p.an and p.nachsenden and p.warnen and len(p.id) == 8
    with pytest.raises(Ungueltig, match="kein Wake on LAN"):
        wol.plan_pruefen({"mac": "AA:BB:CC:DD:EE:FF", "zeit": "07:00", "tage": [0]}, [MAC])
    with pytest.raises(Ungueltig, match="Uhrzeit"):
        _plan(zeit="25:00")
    with pytest.raises(Ungueltig, match="Tag"):
        _plan(tage=[])
    assert wol.plaene_laden([p.als_dict(), {"mac": "x"}, "kaputt"]) == [p]


def test_faellig_und_naechster_mit_feiertag():
    p = _plan(ohne_feiertage=True)
    fr = datetime(2026, 12, 11, 7, 0, 30, tzinfo=WIEN)  # Freitag
    assert wol.faellig(p, fr)
    assert not wol.faellig(p, fr.replace(minute=1))
    assert not wol.faellig(p, datetime(2026, 12, 8, 7, 0, tzinfo=WIEN))  # Mariä Empfängnis
    assert wol.faellig(_plan(), datetime(2026, 12, 8, 7, 0, tzinfo=WIEN))
    assert wol.naechster(p, fr) == datetime(2026, 12, 14, 7, 0, tzinfo=WIEN)  # Montag
    # über Weihnachten: 24. (Do) ja, 25./26. Feiertag, dann Montag 28.
    assert wol.naechster(p, datetime(2026, 12, 24, 8, 0, tzinfo=WIEN)) == datetime(
        2026, 12, 28, 7, 0, tzinfo=WIEN
    )
    assert wol.naechster(_plan(an=False), fr) is None


def test_tage_und_plan_text():
    assert wol.tage_text([0, 1, 2, 3, 4]) == "Mo–Fr"
    assert wol.tage_text([6]) == "So"
    assert wol.tage_text([0, 2, 4]) == "Mo, Mi, Fr"
    assert wol.tage_text(range(7)) == "täglich"
    assert wol.tage_text([0, 1, 2, 3, 4], ENG) == "Mon–Fri"
    assert wol.plan_text(_plan()) == "Mo–Fr 07:00"


@pytest.mark.parametrize(
    ("kat", "verbindung", "name", "erwartet"),
    [
        ("computer", "LAN", "Desktop-PC", ("gut", "")),
        ("computer", "LAN", "Firmen-Laptop", ("weitere", "standby")),
        ("computer", "WLAN 5 GHz", "Büro-PC", ("weitere", "wlan")),
        ("medien", "WLAN 5 GHz", "Fernseher", ("weitere", "wlan")),
        ("medien", "LAN", "Fernseher", ("weitere", "")),
        ("unbekannt", "LAN", "irgendwas", ("weitere", "")),
        ("unbekannt", "WLAN 2,4 GHz", "irgendwas", None),
        ("mobil", "WLAN 5 GHz", "Handy", None),
        ("smart", "WLAN 2,4 GHz", "Steckdose", None),
    ],
)
def test_eignung(kat, verbindung, name, erwartet):
    assert wol.eignung(kat, verbindung, name) == erwartet


def test_zustand_und_texte():
    assert wol.zustand(True, True, True) == "an"
    assert wol.zustand(False, True, False) == "weckt"
    assert wol.zustand(False, False, True) == "fehler"
    assert wol.zustand(None, False, False) == "aus"
    assert wol.text_da("Server", 108, "plan") == "Server: nach 1:48 im Netz (Zeitplan)"
    assert wol.text_da("Server", 108, "knopf", ENG) == "Server: online after 1:48 (button)"
    assert wol.text_gedrueckt("NAS", "Herbert", DE) == "NAS: Einschalten gedrückt (Herbert)"
    assert wol.text_nicht_da("NAS", 5) == "NAS: nach 5 Minuten nicht im Netz"


def test_haken():
    assert wol.haken_pruefen({"bios_wol": True, "fremd": True, "nic_aus": "ja"}) == {
        "bios_wol": True
    }
    assert wol.haken_laden(
        {"00-11-22-ab-cd-ef": {"schnellstart": False}, "x": {"bios_wol": True}}
    ) == {MAC: {"schnellstart": False}}
