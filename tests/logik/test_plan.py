"""UniFi Etappe 3: IP-Plan prüfen und mit der Wirklichkeit abgleichen."""

from __future__ import annotations

import pytest

from custom_components.heimnetz.logik import plan as pl

ROH = {
    "quelle": "IP-Plan.xlsx",
    "datum": "26.11.2026",
    "netze": [
        {
            "name": "Smart Home",
            "vlan": 171,
            "subnetz": "192.168.171.0/24",
            "gateway": "192.168.171.1",
            "dhcp": ".200 – .249",
        },
        {"name": "Server", "vlan": 173, "subnetz": "192.168.173.0/24"},
        {"name": "Default", "vlan": None, "subnetz": "192.168.1.0/24"},
    ],
    "geraete": [
        {
            "name": "Wohnlicht",
            "ip": "192.168.171.51",
            "mac": "aa-bb-cc-00-00-51",
            "raum": "Wohnzimmer",
            "eingebaut": True,
        },
        {
            "name": "Wandlicht",
            "ip": "192.168.171.61",
            "mac": "AABBCC000061",
            "raum": "Flur",
            "eingebaut": True,
        },
        {"name": "Präsenz", "ip": "192.168.171.30", "raum": "Wohnzimmer", "eingebaut": True},
        {"name": "Raff 4", "ip": "192.168.171.164", "eingebaut": False},
        {"name": "Deckenlicht", "ip": "192.168.171.62", "eingebaut": True},
        {"name": "Home Assistant", "ip": "192.168.173.60", "mac": "AA:BB:CC:00:01:60"},
    ],
}


def ist(mac: str, ip: str, aktiv: bool = True, fest: bool = False) -> pl.Ist:
    return pl.Ist(mac=mac, ip=ip, aktiv=aktiv, name=mac[-5:], fest=fest)


def test_pruefen_und_wieder_lesen() -> None:
    p = pl.pruefen(ROH)
    assert [n.subnetz for n in p.netze] == [
        "192.168.171.0/24",
        "192.168.173.0/24",
        "192.168.1.0/24",
    ]
    assert p.geraete[0].mac == "AA:BB:CC:00:00:51" and p.geraete[1].mac == "AA:BB:CC:00:00:61"
    assert p.geraete[2].mac == "" and p.geraete[3].eingebaut is False
    assert pl.pruefen(pl.als_dict(p)) == p


@pytest.mark.parametrize(
    "kaputt",
    [
        {"netze": [{"name": "x", "subnetz": "kein Netz"}]},
        {"geraete": [{"name": "x", "ip": "300.1.1.1"}]},
        {"geraete": "nein"},
        {"geraete": [{"name": "x"}] * (pl.HOECHSTENS_GERAETE + 1)},
    ],
)
def test_pruefen_lehnt_ab(kaputt) -> None:
    with pytest.raises(pl.Ungueltig):
        pl.pruefen(kaputt)


def test_abgleich() -> None:
    p = pl.pruefen(ROH)
    netz = [
        ist("AA:BB:CC:00:00:51", "192.168.171.51"),  # wie geplant (Hardware-Adresse)
        ist("AA:BB:CC:00:00:61", "192.168.171.203"),  # andere IP
        ist("AA:BB:CC:00:00:30", "192.168.1.30"),  # Präsenz: keine Adresse im Plan, IP im Default …
        ist("AA:BB:CC:00:01:60", "192.168.173.30", fest=True),  # andere IP, fest in UniFi
        ist("AA:BB:CC:00:09:99", "192.168.171.212"),  # nicht im Plan
        ist("AA:BB:CC:00:09:98", "192.168.176.20"),  # Netz nicht im Plan: kein „neu“
        ist("AA:BB:CC:00:09:97", "192.168.171.240", aktiv=False),  # offline: kein „neu“
    ]
    t = {(x.plan.name if x.plan else x.ist.name): x for x in pl.abgleich(p, netz)}
    assert t["Wohnlicht"].status == pl.OK
    assert t["Wandlicht"].status == pl.IP and pl.kurz(t["Wandlicht"]) == "ist .203"
    assert pl.was_tun(t["Wandlicht"]) == "In UniFi beim Gerät „Feste IP“ = 192.168.171.61 setzen."
    assert t["Home Assistant"].status == pl.IP
    assert "feste IP" in pl.was_tun(t["Home Assistant"])
    # Präsenz hat keine Hardware-Adresse und ihre IP sieht niemand: fehlt (eingebaut → rot)
    assert t["Präsenz"].status == pl.FEHLT
    assert pl.was_tun(t["Präsenz"]).startswith("Eingebaut, aber nie")
    assert t["Raff 4"].status == pl.FEHLT and pl.kurz(t["Raff 4"]) == "nicht eingebaut"
    assert t["09:99"].status == pl.NEU and t["09:99"].netz_ist.name == "Smart Home"
    assert "09:98" not in t and "09:97" not in t
    z = pl.zahlen(t.values())
    assert t["00:30"].status == pl.NEU  # im Default, Hardware nicht im Plan
    assert z == {"ip": 2, "netz": 0, "fehlt": 3, "neu": 2, "ok": 1}


def test_falsches_netz_und_ip_ohne_hardware() -> None:
    p = pl.pruefen(ROH)
    # Wohnlicht über die Hardware-Adresse im Default: falsches Netz
    x = pl.abgleich(p, [ist("AA:BB:CC:00:00:51", "192.168.1.77")])
    w = next(t for t in x if t.plan and t.plan.name == "Wohnlicht")
    assert w.status == pl.NETZ
    assert pl.kurz(w) == "ist im Netz Default"
    assert pl.was_tun(w).startswith("Das Gerät hängt im Netz Default statt Smart Home 171")
    # Deckenlicht ohne Hardware-Adresse: Treffer über die IP
    x = pl.abgleich(p, [ist("AA:BB:CC:00:00:62", "192.168.171.62")])
    assert next(t for t in x if t.plan and t.plan.name == "Deckenlicht").status == pl.OK
    # andere Hardware auf der Soll-IP eines Geräts mit bekannter Adresse: kein Treffer
    x = pl.abgleich(p, [ist("AA:BB:CC:00:00:77", "192.168.171.51")])
    w = next(t for t in x if t.plan and t.plan.name == "Wohnlicht")
    assert w.status == pl.FEHLT
    assert any(t.status == pl.NEU for t in x)


def test_englisch() -> None:
    p = pl.pruefen(ROH)
    x = pl.abgleich(p, [])
    r = next(t for t in x if t.plan and t.plan.name == "Raff 4")
    assert pl.kurz(r, "en") == "not installed"
    assert pl.was_tun(r, "en") == "Not installed yet according to the plan."
