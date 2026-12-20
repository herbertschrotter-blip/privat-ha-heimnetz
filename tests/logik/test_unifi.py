"""UniFi Etappe 1: Rohdaten lesen, Erkennung der Router, Reiter und Leitung der Übersicht."""

from __future__ import annotations

from typing import Any

from custom_components.heimnetz.logik import lagebild as lb
from custom_components.heimnetz.logik import unifi as uf

TAG = 24 * 3600


def gw(**ueber: Any) -> dict[str, Any]:
    roh: dict[str, Any] = {
        "type": "udm",
        "model": "UDMA6A8",
        "name": "Cloud Gateway Fiber",
        "state": 1,
        "wan1": {"up": True, "speed": 1000, "is_uplink": True, "latency": 6, "availability": 100.0},
        "wan2": {"up": False, "speed": 10},
        "last_wan_status": {"WAN": "online"},
        "uptime_stats": {"WAN": {"latency_average": 6}, "WAN2": {"downtime": 70}},
        "active_geo_info": {"WAN": {}},
    }
    roh.update(ueber)
    return roh


SWITCH = {"type": "usw", "model": "USPM16P", "state": 1}
AP = {"type": "uap", "model": "UKPW", "state": 0}
CLIENTS = [
    {"mac": "00:00:00:00:00:01", "is_wired": True, "network": "Server"},
    {"mac": "00:00:00:00:00:02", "is_wired": False, "network": "Smart Home"},
    {"mac": "00:00:00:00:00:03", "is_wired": False, "network": "Smart Home"},
]


def test_ohne_gateway_ist_unifi_nicht_da() -> None:
    assert uf.lesen([SWITCH, AP], CLIENTS) is None


def test_lesen() -> None:
    s = uf.lesen([gw(), SWITCH, AP], CLIENTS, bekannt=5)
    assert s is not None
    assert s.name == "Cloud Gateway Fiber" and s.verbunden
    assert (s.geraete, s.geraete_online) == (3, 2)
    assert (s.clients_online, s.clients_bekannt, s.kabel, s.wlan) == (3, 5, 1, 2)
    assert s.netze == ("Server", "Smart Home")
    w1, w2 = s.wans
    assert (w1.name, w1.angeschlossen, w1.aktiv, w1.online, w1.speed, w1.latenz) == (
        "WAN 1",
        True,
        True,
        True,
        1000,
        6,
    )
    assert (w2.angeschlossen, w2.aktiv, w2.speed, w2.latenz) == (False, False, None, None)


def test_bekannt_nie_weniger_als_online() -> None:
    s = uf.lesen([gw()], CLIENTS, bekannt=1)
    assert s is not None and s.clients_bekannt == 3


def test_ausgeschaltetes_wan_fehlt() -> None:
    s = uf.lesen([gw(wan2={"enable": False})], [])
    assert s is not None and [w.name for w in s.wans] == ["WAN 1"]


def test_latenz_aus_uptime_stats() -> None:
    s = uf.lesen([gw(wan1={"up": True, "speed": 1000, "is_uplink": True})], [])
    assert s is not None and s.wans[0].latenz == 6


# ── Erkennung und Reiter ──
def test_fritz_allein_immer_da() -> None:
    assert uf.fritz_da(True, None, unifi=False, jetzt=0)


def test_fritz_neben_unifi_nur_wenn_kuerzlich_erreicht() -> None:
    assert not uf.fritz_da(True, None, unifi=True, jetzt=TAG)
    assert uf.fritz_da(True, 100.0, unifi=True, jetzt=100.0 + TAG)
    assert not uf.fritz_da(True, 100.0, unifi=True, jetzt=101.0 + TAG)
    assert not uf.fritz_da(False, 100.0, unifi=False, jetzt=100.0)


def test_reiter_je_router() -> None:
    assert uf.reiter(uf.quellen(True, False)) == list(uf.REITER_ALLE)
    assert uf.reiter(uf.quellen(False, True)) == ["uebersicht", "speedtest", "protokoll", "wol"]
    assert uf.reiter(uf.quellen(True, True)) == list(uf.REITER_ALLE)
    assert uf.reiter(uf.quellen(False, False)) == ["uebersicht", "speedtest", "protokoll"]


# ── Leitung ──
def test_leitung_alles_gut() -> None:
    s = uf.lesen([gw(), SWITCH], CLIENTS)
    assert s is not None
    lt = uf.leitung(s, True)
    assert [k["zustand"] for k in lt["knoten"]] == ["gut", "gut", "gut", "gut"]
    assert lt["knoten"][1]["teil"] == "gateway"
    assert lt["knoten"][2]["name"] == "WAN 1"
    assert lt["knoten"][2]["text"] == "1 Gbit/s · 6 ms\nWAN 2 nicht angeschlossen"
    assert lt["draehte"] == ["", "", ""] and lt["hinweis"] == ""
    assert uf.problem(s) is None


def test_leitung_reserve() -> None:
    s = uf.lesen(
        [
            gw(
                wan1={"up": False, "speed": 1000},
                wan2={"up": True, "speed": 100, "is_uplink": True, "latency": 38},
                last_wan_status={"WAN": "offline", "WAN2": "online"},
                active_geo_info={"WAN2": {}},
            )
        ],
        [],
    )
    assert s is not None
    lt = uf.leitung(s, True)
    zugang = lt["knoten"][2]
    assert (zugang["name"], zugang["zustand"]) == ("WAN 2", "warn")
    assert zugang["text"] == "100 Mbit/s · 38 ms\nWAN 1: kein Link"
    assert lt["hinweis"] == "WAN 1: kein Link – UniFi ist auf WAN 2 umgeschaltet."
    assert uf.problem(s) == "WAN 1 weg – Reserve aktiv"


def test_leitung_kein_internet_und_gateway_weg() -> None:
    s = uf.lesen([gw()], [])
    assert s is not None
    lt = uf.leitung(s, False)
    assert lt["knoten"][3]["zustand"] == "weg" and lt["draehte"][2] == "weg"
    weg = uf.lesen([gw(state=0)], [])
    assert weg is not None
    lt = uf.leitung(weg, None)
    assert lt["knoten"][1]["zustand"] == "weg" and lt["draehte"][0] == "weg"
    assert lt["knoten"][1]["text"] == "antwortet nicht"
    assert uf.problem(weg) == "UniFi-Gateway antwortet nicht"


def test_englisch() -> None:
    s = uf.lesen([gw()], [])
    assert s is not None
    assert uf.leitung(s, True, "en")["knoten"][2]["text"] == "1 Gbit/s · 6 ms\nWAN 2 not connected"


# ── Kopf ──
def test_kopf_ohne_router_und_mit_hinweis() -> None:
    assert lb.kopf(False, None, [], router_satz="Kein Router gefunden")["titel"] == (
        "Kein Router gefunden"
    )
    assert lb.kopf(False, None, [])["titel"] == "FRITZ!Box nicht erreichbar"
    k = lb.kopf(True, True, [], hinweis="WAN 1 weg – Reserve aktiv")
    assert (k["punkt"], k["titel"]) == ("amber", "WAN 1 weg – Reserve aktiv")
    # eine Störung geht vor
    assert lb.kopf(True, True, ["kritisch"], hinweis="x")["punkt"] == "rot"


def test_wan1_mit_link_ohne_internet_und_lastverteilung() -> None:
    zwei = {"up": True, "speed": 100, "is_uplink": True, "latency": 38}
    s = uf.lesen(
        [
            gw(
                wan1={"up": True, "speed": 1000},
                wan2=zwei,
                last_wan_status={"WAN": "offline", "WAN2": "online"},
                active_geo_info={"WAN2": {}},
            )
        ],
        [],
    )
    assert s is not None
    lt = uf.leitung(s, True)
    assert lt["hinweis"] == "WAN 1: kein Internet – UniFi ist auf WAN 2 umgeschaltet."
    # Lastverteilung: WAN 1 läuft, WAN 2 trägt mit – keine Reserve
    s = uf.lesen([gw(wan2=zwei, last_wan_status={"WAN": "online", "WAN2": "online"})], [])
    assert s is not None
    assert uf.leitung(s, True)["knoten"][2]["zustand"] == "gut" and uf.problem(s) is None
