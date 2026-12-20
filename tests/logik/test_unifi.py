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
    assert uf.reiter(uf.quellen(False, True)) == [
        "uebersicht",
        "speedtest",
        "geraete",
        "internet",
        "verbrauch",
        "protokoll",
        "wol",
    ]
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


# ── Etappe 2: Geräte, Access Points, WLAN-Netze, WANs ──
AP_ROH = {
    "type": "uap",
    "mac": "00:00:00:00:00:a1",
    "name": "U7 Outdoor",
    "state": 1,
    "radio_table_stats": [
        {"radio": "ng", "channel": 1, "num_sta": 35, "cu_total": 21},
        {"radio": "na", "channel": 44, "num_sta": 2, "cu_total": 4},
    ],
}
SW_ROH = {"type": "usw", "mac": "00:00:00:00:00:b1", "name": "USW Pro Max 16 PoE", "state": 1}
WLAN_CLIENT = {
    "mac": "00:00:00:00:01:01",
    "hostname": "EG-SZ1-1PM-98",
    "ip": "192.168.171.98",
    "network": "Smart Home",
    "vlan": 171,
    "is_wired": False,
    "use_fixedip": True,
    "ap_mac": "00:00:00:00:00:A1",
    "radio": "ng",
    "channel": 1,
    "essid": "Smart Home",
    "signal": -62,
    "satisfaction": 100,
    "tx_rate": 34400,
    "rx_rate": 14600,
    "oui": "Shelly",
    "uptime": 3600,
}
KABEL_CLIENT = {
    "mac": "00:00:00:00:01:02",
    "name": "Mini-PC",
    "ip": "192.168.173.31",
    "network": "Server",
    "vlan": 173,
    "is_wired": True,
    "sw_mac": "00:00:00:00:00:b1",
    "sw_port": 9,
    "wired_rate_mbps": 2500,
    "satisfaction": -1,
}
ALT_CLIENT = {
    "mac": "00:00:00:00:01:03",
    "hostname": "Tablet",
    "last_seen": 1000,
    "is_wired": False,
}


def test_clients_wlan_kabel_offline() -> None:
    cl = uf.client_liste(
        [WLAN_CLIENT, KABEL_CLIENT], [ALT_CLIENT, WLAN_CLIENT], [AP_ROH, SW_ROH], 10_000
    )
    w, k, o = (
        cl["00:00:00:00:01:01".upper()],
        cl["00:00:00:00:01:02".upper()],
        cl["00:00:00:00:01:03".upper()],
    )
    assert (w.ap, w.band, w.kanal, w.signal, w.zufriedenheit, w.fest) == (
        "U7 Outdoor",
        "2,4",
        1,
        -62,
        100,
        True,
    )
    assert (w.rate_down, w.rate_up, w.seit) == (34, 14, 6400)
    assert (k.switch, k.port, k.link, k.zufriedenheit) == ("USW Pro Max 16 PoE", 9, 2500, None)
    assert (o.aktiv, o.zuletzt, o.name) == (False, 1000.0, "Tablet")
    assert uf.anschluss(w) == "U7 Outdoor · −62 dBm" and uf.anschluss(k) == "Port 9 · 2500 Mbit/s"
    assert uf.anschluss(o) == ""
    assert uf.netz_text(w) == "Smart Home · VLAN 171" and uf.netz_text(o) == "UniFi"
    assert [uf.balken(x) for x in (-50, -60, -70, -80, None)] == [4, 3, 2, 1, None]
    g = uf.als_geraete(cl)
    assert (g[w.mac].art, g[w.mac].quelle, g[k.mac].art, g[o.mac].aktiv) == (
        "WLAN",
        "Static",
        "LAN",
        False,
    )


def test_access_points_und_wlan_netze() -> None:
    aps = uf.access_points([AP_ROH, SW_ROH])
    assert len(aps) == 1 and aps[0].name == "U7 Outdoor"
    assert [(f.band, f.kanal, f.geraete, f.auslastung) for f in aps[0].funk] == [
        ("2,4", 1, 35, 21),
        ("5", 44, 2, 4),
    ]
    cl = uf.client_liste([WLAN_CLIENT], [], [AP_ROH], 0)
    netze = uf.wlan_netze(
        [
            {"name": "Smart Home", "networkconf_id": "n1", "wlan_band": "2g"},
            {"name": "Blinki1", "networkconf_id": "n0", "wlan_band": "both"},
            {"name": "aus", "enabled": False},
        ],
        {"n1": "Smart Home", "n0": "Default"},
        cl,
    )
    assert [(n.name, n.netz, n.band, n.geraete) for n in netze] == [
        ("Smart Home", "Smart Home", "2,4 GHz", 1),
        ("Blinki1", "Default", "2,4 und 5 GHz", 0),
    ]


def test_wan_details() -> None:
    roh = gw(
        wan1={
            "up": True,
            "speed": 1000,
            "is_uplink": True,
            "latency": 6,
            "uplink_ifname": "ppp0",
            "rx_bytes-r": 125_000,
            "tx_bytes-r": 12_500,
            "port_idx": 5,
        },
        active_geo_info={"WAN": {"isp_name": "Anbieter AG"}},
        uptime_stats={
            "WAN": {
                "alerting_monitors": [
                    {"target": "ping.ui.com", "latency_average": 6},
                    {"target": "1.1.1.1", "latency_average": 7},
                ]
            }
        },
    )
    w1, w2 = uf.wan_details(roh)
    assert (w1.primaer, w1.anbieter, w1.typ, w1.down, w1.up, w1.anschluss) == (
        True,
        "Anbieter AG",
        "PPPoE",
        1.0,
        0.1,
        5,
    )
    assert w1.ziele == (("ping.ui.com", 6), ("1.1.1.1", 7))
    assert (w2.primaer, w2.anbieter, w2.down, w2.ziele) == (False, "", None, ())
    assert uf.wan_details(None) == []


def test_wan_ereignisse() -> None:
    ok = uf.lesen([gw()], [])
    reserve = uf.lesen(
        [
            gw(
                wan1={"up": False},
                wan2={"up": True, "is_uplink": True},
                last_wan_status={"WAN": "offline", "WAN2": "online"},
                active_geo_info={"WAN2": {}},
            )
        ],
        [],
    )
    assert ok is not None and reserve is not None
    assert uf.wan_ereignisse(None, ok) == []
    ev = uf.wan_ereignisse(ok, reserve)
    assert [(e.art, e.stufe, e.text) for e in ev] == [
        ("wan", "kritisch", "WAN 1: kein Link"),
        ("wan", "info", "WAN 2 wieder online"),
        ("wan", "warnung", "Internet läuft jetzt über WAN 2"),
    ]
    zurueck = uf.wan_ereignisse(reserve, ok)
    assert [(e.stufe, e.text) for e in zurueck] == [
        ("info", "WAN 1 wieder online"),
        ("warnung", "WAN 2: kein Link"),  # die Reserve ist nicht mehr angeschlossen
        ("info", "Internet läuft jetzt über WAN 1"),
    ]
    assert uf.wan_ereignisse(ok, ok) == []


def test_verlauf() -> None:
    z = [
        (0.0, "WAN 1", True, True, 6),
        (0.0, "WAN 2", False, False, None),
        (60.0, "WAN 1", True, True, 10),
        (3600.0, "WAN 1", False, False, None),
        (3600.0, "WAN 2", True, True, 40),
        (7300.0, "WAN 1", False, False, None),
        (7300.0, "WAN 2", False, False, None),
    ]
    v = uf.verlauf(z, 0.0, 4 * 3600.0, 3600.0)
    assert v["latenz"] == [8.0, 40.0, None, None]
    assert v["band"] == ["", "res", "weg", None]
    assert (v["mittel"], v["max"], v["verfuegbar"]) == (18.7, 40, 75.0)
    s = uf.lesen([gw()], [])
    assert s is not None
    assert uf.wan_zeilen(s, 5.0) == [
        (5.0, "WAN 1", True, True, 6),
        (5.0, "WAN 2", False, False, None),
    ]


def test_review_befunde_praesenz_vlan_feste_ip_ap_wlan() -> None:
    # „UniFi Network“ lässt gegangene Geräte in der Liste: nach 5 min ohne Lebenszeichen gilt eines als offline
    alt = WLAN_CLIENT | {"last_seen": 1000}
    frisch = KABEL_CLIENT | {"last_seen": 9_900}
    cl = uf.client_liste([alt, frisch], [], [AP_ROH, SW_ROH], 10_000)
    w = cl["00:00:00:00:01:01".upper()]
    assert (w.aktiv, w.zuletzt, w.seit, uf.anschluss(w)) == (False, 1000.0, None, "")
    assert cl["00:00:00:00:01:02".upper()].aktiv
    s = uf.lesen([gw()], [alt, frisch], jetzt=10_000)
    assert s is not None and (s.clients_online, s.kabel, s.wlan) == (1, 1, 0)
    # Offline kennt UniFi kein VLAN: aus dem Netz der verbundenen Geräte
    weg = {
        "mac": "00:00:00:00:01:09",
        "hostname": "Raff",
        "last_connection_network_name": "Smart Home",
    }
    cl = uf.client_liste([WLAN_CLIENT], [weg], [AP_ROH], 0)
    assert uf.netz_text(cl["00:00:00:00:01:09".upper()]) == "Smart Home · VLAN 171"

    # feste Adresse nur, wenn sie eingeschaltet ist
    def ip(**x):
        return uf.client_liste(
            [], [{"mac": "aa", "last_ip": "1.1.1.9", "fixed_ip": "1.1.1.5", **x}], [], 0
        )["AA"].ip

    assert (ip(), ip(use_fixedip=True)) == ("1.1.1.9", "1.1.1.5")
    # Gateway mit eigenem WLAN zählt als Access Point
    udr = gw(radio_table_stats=[{"radio": "na", "channel": 36, "num_sta": 4, "cu_total": 9}])
    assert [a.name for a in uf.access_points([udr])] == ["Cloud Gateway Fiber"]
    # WLAN ohne geladene Netze: das Netz der Geräte darin
    cl = uf.client_liste([WLAN_CLIENT], [], [AP_ROH], 0)
    assert (
        uf.wlan_netze([{"name": "Smart Home", "networkconf_id": "x"}], {}, cl)[0].netz
        == "Smart Home"
    )


def test_topologie() -> None:
    gwr = gw(mac="00:00:00:00:00:01", ip="192.168.1.1")
    sw = SW_ROH | {
        "uplink": {"uplink_mac": "00:00:00:00:00:01", "uplink_remote_port": 9},
        "ip": "192.168.174.10",
        "port_table": [
            {"port_idx": 1, "up": True, "poe_power": "6.20"},
            {"port_idx": 9, "up": True, "poe_power": "0.00"},
            {"port_idx": 2, "up": False},
        ],
    }
    ap = AP_ROH | {"uplink": {"uplink_mac": "00:00:00:00:00:b1", "uplink_remote_port": 1}}
    kabel = KABEL_CLIENT | {"sw_mac": "00:00:00:00:00:b1", "sw_port": 9}
    cl = uf.client_liste([WLAN_CLIENT, kabel], [], [gwr, sw, ap], 0)
    baum = uf.topologie([gwr, sw, ap], cl)
    assert baum is not None and baum.art == "gateway"
    (s,) = baum.kinder
    assert (s.art, s.port, s.ports, s.ip) == ("switch", 9, (2, 3), "192.168.174.10")
    a, pc = s.kinder
    assert (a.art, a.port, a.poe, a.name) == ("ap", 1, 6.2, "U7 Outdoor")
    assert [w.name for w in a.wlan] == ["EG-SZ1-1PM-98"] and a.wlan[
        0
    ].netz == "Smart Home · VLAN 171"
    assert (pc.art, pc.port, pc.name, pc.poe) == ("geraet", 9, "Mini-PC", None)
    assert uf.topologie([SW_ROH], cl) is None
    # Schleife in kaputten Daten endet
    eins = gw(mac="00:00:00:00:00:01", uplink={"uplink_mac": "00:00:00:00:00:02"})
    zwei = SW_ROH | {"mac": "00:00:00:00:00:02", "uplink": {"uplink_mac": "00:00:00:00:00:01"}}
    assert uf.topologie([eins, zwei], {}) is not None


def test_verbrauch_aus_berichten() -> None:
    tage = uf.site_tage(
        [
            {"time": 86_400_000, "wan-rx_bytes": 2e9, "wan-tx_bytes": 1e9, "wan2-rx_bytes": 0.5e9},
            {"wan-rx_bytes": 1},  # ohne Zeit: weg
        ]
    )
    assert tage == [(86_400.0, 2.5, 1.0)]
    cl = uf.client_liste([WLAN_CLIENT, KABEL_CLIENT], [], [AP_ROH, SW_ROH], 0)
    w, k = "00:00:00:00:01:01".upper(), "00:00:00:00:01:02".upper()
    zeilen = [
        {"user": w, "time": 1, "tx_bytes": 3e9, "rx_bytes": 1e9},  # tx = zum Gerät (↓)
        {"user": w, "time": 2, "tx_bytes": 1e9, "rx_bytes": 0},
        {"user": k, "time": 1, "tx_bytes": 0.5e9, "rx_bytes": 0.1e9},
        {"user": "00:00:00:00:09:09", "time": 1, "tx_bytes": 0, "rx_bytes": 0},  # ohne Verkehr: weg
    ]
    g = uf.je_geraet(zeilen, cl)
    assert [(v.name, v.down, v.up, v.netz) for v in g] == [
        ("EG-SZ1-1PM-98", 4.0, 1.0, "Smart Home · VLAN 171"),
        ("Mini-PC", 0.5, 0.1, "Server · VLAN 173"),
    ]
    assert uf.je_netz(g) == [("Smart Home", 171, 5.0), ("Server", 173, 0.6)]
    # viele kleine Geräte eines Netzes werden eine Zeile
    klein = [
        uf.Verbrauch(f"M{i}", f"Shelly {i}", "Smart Home · VLAN 171", 171, False, 0.001, 0.001)
        for i in range(6)
    ]
    gross = uf.Verbrauch("TV", "Fernseher", "Default", None, True, 10.0, 0.2)
    z = uf.zusammenfassen([gross, *klein])
    assert [(v.name, v.anzahl) for v in z] == [("Fernseher", 1), ("Smart Home", 6)]
    assert z[1].down == 0.006
    assert uf.zusammenfassen([gross, *klein[:3]]) == [
        gross,
        *klein[:3],
    ]  # unter 5 Stück bleiben sie einzeln
    assert (
        uf.dpi_an([{"by_app": [{"app": 1}]}])
        and not uf.dpi_an([{"by_app": []}])
        and not uf.dpi_an([])
    )
