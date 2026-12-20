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
    )


@pytest.fixture
def unifi(hass: HomeAssistant):
    """Geladener Eintrag „UniFi Network“ mit den Listen, die aiounifi hält (ohne die Integration selbst)."""
    e = MockConfigEntry(domain="unifi", title="Default", data={})
    e.add_to_hass(hass)
    e.mock_state(hass, ConfigEntryState.LOADED)
    e.runtime_data = SimpleNamespace(
        api=_api(
            [GW, {"type": "usw", "state": 1}],
            [{"mac": f"00:00:00:00:01:{i:02x}", "is_wired": i == 0} for i in range(4)],
        )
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


async def _uebersicht(hass, hass_ws_client) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/uebersicht"})
    antwort = await client.receive_json()
    assert antwort["success"], antwort
    return antwort["result"]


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
    assert u["reiter"] == ["uebersicht", "speedtest", "protokoll", "wol"]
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
