"""UniFi Etappe 1: Heimnetz erkennt UniFi Network, zeigt nur, was da ist, und liest nur."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.heimnetz.box import BoxDaten
from custom_components.heimnetz.const import DOMAIN
from tests.integration.conftest import box_daten

GW = {
    "type": "udm",
    "model": "UDMA6A8",
    "name": "Cloud Gateway Fiber",
    "state": 1,
    "wan1": {"up": True, "speed": 1000, "is_uplink": True, "latency": 6},
    "wan2": {"up": False},
    "last_wan_status": {"WAN": "online"},
}


def _api(devices: list[dict], clients: list[dict]) -> SimpleNamespace:
    obj = lambda r: SimpleNamespace(raw=r)  # noqa: E731
    return SimpleNamespace(
        devices={str(i): obj(d) for i, d in enumerate(devices)},
        clients={c["mac"]: obj(c) for c in clients},
        clients_all={},
        wlans={"w1": obj({"name": "Smart Home", "networkconf_id": "n1", "wlan_band": "2g"})},
        networks={"n1": obj({"_id": "n1", "name": "Smart Home"})},
    )


AP = {
    "type": "uap",
    "mac": "00:00:00:00:00:a1",
    "name": "U7 Outdoor",
    "state": 1,
    "radio_table_stats": [{"radio": "ng", "channel": 1, "num_sta": 3, "cu_total": 21}],
}


def _client(i: int) -> dict:
    if i == 0:
        return {
            "mac": "00:00:00:00:01:00",
            "name": "Mini-PC",
            "ip": "192.168.173.31",
            "network": "Server",
            "vlan": 173,
            "is_wired": True,
            "sw_port": 9,
            "wired_rate_mbps": 1000,
            "use_fixedip": True,
        }
    return {
        "mac": f"00:00:00:00:01:{i:02x}",
        "hostname": f"Shelly-{i}",
        "ip": f"192.168.171.{90 + i}",
        "network": "Smart Home",
        "vlan": 171,
        "is_wired": False,
        "ap_mac": "00:00:00:00:00:a1",
        "radio": "ng",
        "essid": "Smart Home",
        "signal": -60 - 6 * i,
        "satisfaction": 90,
    }


@pytest.fixture
def unifi(hass: HomeAssistant):
    """Geladener Eintrag „UniFi Network“ mit den Listen, die aiounifi hält (ohne die Integration selbst)."""
    e = MockConfigEntry(domain="unifi", title="Default", data={})
    e.add_to_hass(hass)
    e.mock_state(hass, ConfigEntryState.LOADED)
    e.runtime_data = SimpleNamespace(
        api=_api([GW, {"type": "usw", "state": 1}, AP], [_client(i) for i in range(4)])
    )
    yield e
    e.mock_state(
        hass, ConfigEntryState.NOT_LOADED
    )  # sonst lädt HA beim Aufräumen „UniFi Network“ selbst


def _zustand(hass: HomeAssistant, eintrag, schluessel: str) -> str:
    eid = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{eintrag.entry_id}_{schluessel}"
    )
    assert eid
    return hass.states.get(eid).state


async def _ws(hass, hass_ws_client, typ: str, **daten) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/{typ}", **daten})
    antwort = await client.receive_json()
    assert antwort["success"], antwort
    return antwort["result"]


async def _uebersicht(hass, hass_ws_client) -> dict:
    return await _ws(hass, hass_ws_client, "uebersicht")


async def _laden(hass: HomeAssistant, eintrag) -> None:
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()


async def test_nur_unifi(hass, eintrag, unifi, box, pi, hass_ws_client) -> None:
    """Box nie erreicht, UniFi da: UniFi-Leitung, Reiter ohne FRITZ!Box-Teile, kein „box_fehlt“."""
    box.return_value = BoxDaten(fehler=["FRITZ!Box: Zeitüberschreitung"])
    await _laden(hass, eintrag)
    assert eintrag.runtime_data.abruf.quellen == ["unifi"]
    assert _zustand(hass, eintrag, "gesamtstand") != "box_fehlt"
    u = await _uebersicht(hass, hass_ws_client)
    assert u["quellen"] == ["unifi"]
    assert u["reiter"] == [
        "uebersicht",
        "speedtest",
        "geraete",
        "internet",
        "verbrauch",
        "protokoll",
        "wol",
    ]
    assert [k["teil"] for k in u["leitung"]["knoten"]] == ["pi", "gateway", "zugang", "internet"]
    assert u["leitung"]["knoten"][1]["name"] == "Cloud Gateway Fiber"
    assert u["fritz_kurz"] is None and u["waechter"] is None
    assert u["wol"]["n"] == 0
    assert (u["geraete"]["online"], u["geraete"]["aus"], u["geraete"]["herkunft"]) == (4, False, [])
    assert "Pi → FRITZ!Box" not in [p["name"] for p in u["pruefungen"]]
    assert u["kopf"]["titel"] != "FRITZ!Box nicht erreichbar"


async def test_beide_zusammen(hass, eintrag, unifi, box, pi, hass_ws_client) -> None:
    await _laden(hass, eintrag)
    assert eintrag.runtime_data.abruf.quellen == ["fritz", "unifi"]
    u = await _uebersicht(hass, hass_ws_client)
    assert "waechter" in u["reiter"] and "geraete" in u["reiter"]
    assert u["leitung"]["knoten"][1]["teil"] == "gateway"
    assert u["fritz_kurz"]["name"].startswith("FRITZ!Box")
    assert [h["name"] for h in u["geraete"]["herkunft"]] == ["UniFi", "FRITZ!Box"]
    assert u["geraete"]["online"] == 4 + u["geraete"]["herkunft"][1]["online"]


async def test_box_kommt_wieder_und_bleibt_24h(hass, eintrag, unifi, box, pi) -> None:
    await _laden(hass, eintrag)
    abruf = eintrag.runtime_data.abruf
    assert abruf.quellen == ["fritz", "unifi"]
    box.return_value = BoxDaten(fehler=["FRITZ!Box: Zeitüberschreitung"])
    await abruf.async_refresh()
    await hass.async_block_till_done()
    assert abruf.quellen == ["fritz", "unifi"]  # eben noch erreicht: zählt weiter
    assert _zustand(hass, eintrag, "gesamtstand") == "box_fehlt"
    box.return_value = box_daten()


async def test_ohne_unifi_wie_bisher(hass, eintrag, box, pi, hass_ws_client) -> None:
    await _laden(hass, eintrag)
    u = await _uebersicht(hass, hass_ws_client)
    assert u["quellen"] == ["fritz"]
    assert u["leitung"]["knoten"][1]["teil"] == "box"
    assert u["fritz_kurz"] is None and u["wol"] is None and u["waechter"] is not None
    assert u["geraete"]["herkunft"] == []


async def test_unifi_ohne_lesbare_daten(hass, eintrag, box, pi) -> None:
    """Fehlt `api` (etwa nach einer Änderung in HA), ist UniFi nicht da – kein Fehler."""
    e = MockConfigEntry(domain="unifi", title="Default", data={})
    e.add_to_hass(hass)
    e.mock_state(hass, ConfigEntryState.LOADED)
    e.runtime_data = SimpleNamespace()
    await _laden(hass, eintrag)
    assert eintrag.runtime_data.abruf.quellen == ["fritz"]
    e.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_punkte_je_router(hass, eintrag, unifi, box, pi, hass_ws_client) -> None:
    """Punktfeld: erst die UniFi-Geräte (online vorn), dann die der FRITZ!Box – jeder Router für sich."""
    unifi.runtime_data.api.clients_all = {
        f"x{i}": SimpleNamespace(raw={"mac": f"00:00:00:00:02:{i:02x}"}) for i in range(2)
    }
    await _laden(hass, eintrag)
    u = await _uebersicht(hass, hass_ws_client)
    g = u["geraete"]
    uni, fb = g["herkunft"]
    assert (uni["online"], uni["bekannt"]) == (4, 6)
    punkte = g["punkte"]
    assert len(punkte) == g["bekannt"]
    assert [p["z"] for p in punkte[:6]] == ["an"] * 4 + ["", ""]
    assert all(p["fb"] for p in punkte[6:]) and not any(p["fb"] for p in punkte[:6])
    assert sum(1 for p in punkte[6:] if p["z"]) == fb["online"]


async def test_geraete_wlan_und_internet_mit_unifi(
    hass, eintrag, unifi, box, pi, hass_ws_client
) -> None:
    """Etappe 2: Liste nach Netz mit Anschluss und Signal, Fenster mit UniFi-Werten, WLAN-Teil, Internet mit WANs."""
    box.return_value = BoxDaten(fehler=["FRITZ!Box: Zeitüberschreitung"])
    await _laden(hass, eintrag)
    assert _zustand(hass, eintrag, "geraete_online") == "4"  # ohne Box aus UniFi
    g = await _ws(hass, hass_ws_client, "geraete")
    assert [x["name"] for x in g["gruppen_netz"]] == ["Smart Home · VLAN 171", "Server · VLAN 173"]
    # ohne Switch-Namen gilt die Verbindung („LAN“)
    assert [x["name"] for x in g["gruppen_anschluss"]] == ["U7 Outdoor", "LAN"]
    zeilen = {x["name"]: x for x in g["geraete"]}
    pc, sh = zeilen["Mini-PC"], zeilen["Shelly-1"]
    assert (pc["anschluss"], pc["fest"], pc["herkunft"], pc["netz"]) == (
        "Port 9 · 1 Gbit/s",
        True,
        "unifi",
        "Server · VLAN 173",
    )
    assert (sh["anschluss"], sh["balken"], sh["band"]) == ("U7 Outdoor · −66 dBm", 2, "2,4 GHz")
    assert g["box_hinweis"] is False and g["beide"] is False
    d = await _ws(hass, hass_ws_client, "geraet", geraet=sh["id"])
    assert d["unifi"]["anschluss"] == "WLAN „Smart Home“ · U7 Outdoor · 2,4 GHz"
    assert (d["unifi"]["signal"], d["unifi"]["zufriedenheit"]) == ("−66 dBm", 90)
    w = await _ws(hass, hass_ws_client, "wlan")
    assert w["unifi"]["aps"][0]["funk"][0] == {
        "band": "2,4 GHz",
        "kanal": 1,
        "geraete": 3,
        "auslastung": 21,
    }
    assert w["unifi"]["netze"] == [
        {"name": "Smart Home", "netz": "Smart Home", "band": "2,4 GHz", "geraete": 3}
    ]
    assert [x["name"] for x in w["unifi"]["schwach"]] == ["Shelly-3"]  # −78 dBm
    i = await _ws(hass, hass_ws_client, "internet", tage=1)
    u = i["unifi"]
    assert [x["name"] for x in u["wans"]] == ["WAN 1", "WAN 2"]
    assert (u["wans"][0]["link"], u["wans"][0]["aktiv"], u["wans"][1]["zustand"]) == (
        "1 Gbit/s",
        True,
        "grau",
    )
    assert len(u["verlauf"]["band"]) == 24 and u["verlauf"]["verfuegbar"] == 100.0
    assert i["fritz"] is False


async def test_erster_unifi_abruf_meldet_keine_neuen_geraete(hass, eintrag, unifi, box, pi) -> None:
    """Review: beim ersten Lesen von UniFi gelten dessen Geräte still als bekannt (keine Flut „Neues Gerät“)."""
    await _laden(hass, eintrag)
    lz = eintrag.runtime_data
    neu = [z for z in lz.datenbank.journal_lesen(0) if z.ereignis.art == "warnung"]
    assert not any(z.ereignis.mac.startswith("00:00:00:00:01") for z in neu)
    assert {m for m in lz.abruf.data.unifi_macs} <= set(lz.warnungen.waechter.bekannt)


async def test_gateway_weg_kein_verlauf_und_sensor_mit_box(hass, eintrag, unifi, box, pi) -> None:
    await _laden(hass, eintrag)
    abruf = eintrag.runtime_data.abruf
    n = len(eintrag.runtime_data.datenbank.wan_lesen(0))
    unifi.runtime_data.api.devices["0"].raw = {**GW, "state": 0}
    await abruf.async_refresh()
    await hass.async_block_till_done()
    assert (
        len(eintrag.runtime_data.datenbank.wan_lesen(0)) == n
    )  # Werte veraltet: nichts geschrieben
    # Box und UniFi: antwortet die Box nicht, ist „Geräte online“ nicht verfügbar (kein falscher Knick)
    box.return_value = BoxDaten(fehler=["FRITZ!Box: Zeitüberschreitung"])
    await abruf.async_refresh()
    await hass.async_block_till_done()
    assert _zustand(hass, eintrag, "geraete_online") == "unavailable"
    box.return_value = box_daten()


PLAN = {
    "quelle": "IP-Plan.xlsx",
    "datum": "26.11.2026",
    "netze": [
        {"name": "Smart Home", "vlan": 171, "subnetz": "192.168.171.0/24", "dhcp": ".200 – .249"},
        {"name": "Server", "vlan": 173, "subnetz": "192.168.173.0/24"},
    ],
    "geraete": [
        {"name": "Licht 1", "ip": "192.168.171.91", "mac": "00:00:00:00:01:01", "raum": "Flur"},
        {"name": "Licht 2", "ip": "192.168.171.50", "mac": "00:00:00:00:01:02", "raum": "Bad"},
        {"name": "Raff", "ip": "192.168.171.164", "eingebaut": False},
        {"name": "PC", "ip": "192.168.173.31", "mac": "00:00:00:00:01:00"},
    ],
}


async def test_plan_einlesen_abgleich_und_topologie(
    hass, eintrag, unifi, box, pi, hass_ws_client, hass_admin_user
) -> None:
    """Etappe 3: Plan nur für Admins, geprüft und gespeichert; Abgleich, Topologie und Fenster mit Plan."""
    await _laden(hass, eintrag)
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": f"{DOMAIN}/plan/setzen", "plan": {"netze": [{"subnetz": "x"}]}}
    )
    assert (await client.receive_json())["error"]["code"] == "ungueltig"
    await client.send_json({"id": 2, "type": f"{DOMAIN}/plan/setzen", "plan": PLAN})
    antwort = await client.receive_json()
    assert antwort["result"] == {"ok": True, "geraete": 4, "netze": 2}
    p = await _ws(hass, hass_ws_client, "plan")
    assert p["zahlen"] == {"ip": 1, "netz": 0, "fehlt": 1, "neu": 1, "ok": 2}
    z = {x["name"]: x for x in p["zeilen"]}
    assert z["Licht 2"]["status"] == "ip" and z["Licht 2"]["kurz"] == "ist .92"
    assert z["Raff"]["status"] == "fehlt" and z["Raff"]["rot"] is False
    assert [x["status"] for x in p["zeilen"]][0] == "ip"  # Abweichungen zuerst
    u = await _ws(hass, hass_ws_client, "uebersicht")
    assert u["ip_plan"] is True
    k = await _ws(hass, hass_ws_client, "netzkarte")
    topo = k["topologie"]
    assert topo["baum"]["art"] == "gateway" and topo["plan"] is True
    assert {n["name"] for n in topo["netze"]} == {"Smart Home", "Server"}
    sh = next(n for n in topo["netze"] if n["name"] == "Smart Home")
    assert (sh["subnetz"], sh["dhcp_bereich"]) == ("192.168.171.0/24", ".200 – .249 (Plan)")
    assert sh["filter"] == "Smart Home · VLAN 171" and topo["fritz"] is True
    d = await _ws(hass, hass_ws_client, "geraet", geraet=z["Licht 2"]["id"])
    assert d["plan"]["status"] == "ip" and "Feste IP" in d["plan"]["was_tun"]
    # bleibt nach dem Neuladen
    assert await hass.config_entries.async_reload(eintrag.entry_id)
    await hass.async_block_till_done()
    assert eintrag.runtime_data.einstellungen.ip_plan is not None
    # entfernen
    await client.send_json({"id": 3, "type": f"{DOMAIN}/plan/setzen", "plan": None})
    assert (await client.receive_json())["result"]["geraete"] == 0


async def test_plan_setzen_nur_admin(
    hass, eintrag, box, pi, hass_ws_client, hass_read_only_access_token
) -> None:
    await _laden(hass, eintrag)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/plan/setzen", "plan": PLAN})
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_verbrauch_aus_unifi_berichten(hass, eintrag, unifi, box, pi, hass_ws_client) -> None:
    """Etappe 4: ohne Box Tage und Kacheln aus daily.site (gemerkt in wan_tag), je Gerät aus hourly.user, DPI aus."""
    from homeassistant.util import dt as dt_util

    heute = int(dt_util.start_of_local_day().timestamp() * 1000)
    anfragen: list[str] = []

    async def request(anfrage):
        anfragen.append(anfrage.path)
        assert anfrage.method == "post"
        assert anfrage.full_path("default", True) == f"/proxy/network/api/s/default{anfrage.path}"
        if anfrage.path == "/stat/report/daily.site":
            return {"data": [{"time": heute, "wan-rx_bytes": 3e9, "wan-tx_bytes": 1e9}]}
        if anfrage.path == "/stat/report/hourly.user":
            return {
                "data": [
                    {"user": "00:00:00:00:01:00", "time": heute, "tx_bytes": 2e9, "rx_bytes": 1e8},
                    {"user": "00:00:00:00:0a:0a", "time": heute, "tx_bytes": 1e8, "rx_bytes": 0},
                ]
            }
        if anfrage.path == "/stat/sitedpi":
            return {"meta": {"rc": "error", "msg": "api.err.NoPermission"}, "data": []}
        raise AssertionError(anfrage.path)

    unifi.runtime_data.api.request = request
    box.return_value = BoxDaten(fehler=["FRITZ!Box: Zeitüberschreitung"])
    await _laden(hass, eintrag)
    v = await _ws(hass, hass_ws_client, "verbrauch", tage=7, zeitraum=1)
    assert v["verfuegbar"] is True and v["fritz"] is False
    assert (v["kacheln"]["heute"]["down"], v["kacheln"]["heute"]["up"]) == (3.0, 1.0)
    u = v["unifi"]
    assert [(g["name"], g["down"], g["up"], bool(g["id"])) for g in u["geraete"]] == [
        ("Mini-PC", 2.0, 0.1, True),
        (
            "früheres Gerät",
            0.1,
            0.0,
            False,
        ),  # nicht mehr in der Liste: kein Fenster, kein Name aus der Adresse
    ]
    assert u["netze"][0] == {"name": "Server", "vlan": 173, "gb": 2.1}
    assert u["dpi"] is False  # Fehler der Anlage: wie aus, und gemerkt
    assert eintrag.runtime_data.datenbank.wan_tage_lesen(0) == [(heute / 1000, 3.0, 1.0)]
    # gemerkt: ein zweiter Aufruf fragt UniFi nicht noch einmal
    n = len(anfragen)
    await _ws(hass, hass_ws_client, "verbrauch", tage=7, zeitraum=1)
    assert len(anfragen) == n
    # Übersicht: „Heute“ aus UniFi
    ue = await _ws(hass, hass_ws_client, "uebersicht")
    assert ue["verbrauch_heute"]["down"] == 3.0
