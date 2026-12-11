"""Wake on LAN (1.12/3.9, Herbert 11.12.2026): Geräte aus der Integration „Wake on LAN“, Einschalten über deren Knopf,
Zeitpläne, Kandidaten, Prüfen und Hinzufügen – gegen Home Assistant, ohne echtes Netz."""

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.heimnetz import wol as wd
from custom_components.heimnetz.logik import verlauf as vl
from custom_components.heimnetz.logik import wol
from custom_components.heimnetz.logik.sprache import Ungueltig

MAC = "00:11:22:33:44:01"  # „homeassistant“ in der Testliste: per Kabel, online
IP = "192.168.170.60"


@pytest.fixture
def schnell(monkeypatch):
    monkeypatch.setattr(wol, "PROBE_S", 0)
    monkeypatch.setattr(wol, "AUS_PROBEN", 1)


@pytest.fixture
def wol_eintrag(hass: HomeAssistant):
    """Eintrag „Wake on LAN“ mit Knopf und Gerät (die Integration selbst wird nicht geladen)."""
    e = MockConfigEntry(
        domain="wake_on_lan",
        title="Wake on LAN 00:11:22:33:44:01",
        data={},
        options={"mac": MAC.lower(), "broadcast_address": "192.168.170.255", "broadcast_port": 9},
    )
    e.add_to_hass(hass)
    g = dr.async_get(hass).async_get_or_create(
        config_entry_id=e.entry_id, identifiers={("wake_on_lan", MAC)}, name="Wake on LAN"
    )
    dr.async_get(hass).async_update_device(g.id, name_by_user="Server")
    er.async_get(hass).async_get_or_create(
        "button",
        "wake_on_lan",
        MAC,
        config_entry=e,
        device_id=g.id,
        suggested_object_id="server_einschalten",
    )
    return e


@pytest.fixture
def ping_aus(hass: HomeAssistant):
    e = MockConfigEntry(domain="ping", title=IP, data={}, options={"host": IP})
    e.add_to_hass(hass)
    x = er.async_get(hass).async_get_or_create(
        "binary_sensor", "ping", IP, config_entry=e, suggested_object_id="server_ping"
    )
    hass.states.async_set(x.entity_id, "off")
    return x.entity_id


@pytest.fixture
async def geladen(hass: HomeAssistant, eintrag, box, pi, wol_eintrag):
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return eintrag


async def _frage(client, **msg):
    await client.send_json_auto_id(msg)
    return await client.receive_json()


def _kennung(eintrag) -> str:
    return vl.geraete_id(MAC, eintrag.runtime_data.salz)


async def test_ansicht_zeigt_das_geraet(hass, geladen, hass_ws_client):
    client = await hass_ws_client(hass)
    d = (await _frage(client, type="heimnetz/wol"))["result"]
    assert d["gesamt"] == 1 and d["an"] == 1 and not d["aktiv"]
    g = d["geraete"][0]
    assert (g["name"], g["zustand"], g["ip"], g["weg"], g["mac"]) == (
        "Server",
        "an",
        IP,
        "Kabel",
        "…:44:01",
    )
    assert g["ziel"] == "192.168.170.255:9" and len(g["streifen"]) == 48
    assert MAC not in str(d), "volle Hardware-Adresse nie an die Seite"
    k = (await _frage(client, type="heimnetz/wol/kandidaten"))["result"]
    assert all(x["id"] != _kennung(geladen) for x in k["gut"] + k["weitere"])
    assert k["ausgeblendet"] >= 1  # Handy/Tablet


async def test_einschalten_drueckt_den_knopf(hass, geladen, ping_aus, hass_ws_client, schnell):
    gedrueckt = async_mock_service(hass, "button", "press")
    client = await hass_ws_client(hass)
    with patch.object(wd, "antwortet", AsyncMock(return_value=True)):
        r = await _frage(client, type="heimnetz/wol/einschalten", geraet=_kennung(geladen))
        assert r["success"] and r["result"]["ergebnis"] == "gesendet", r
        await hass.async_block_till_done(wait_background_tasks=True)
    assert gedrueckt and gedrueckt[0].data["entity_id"] == "button.server_einschalten"
    w = geladen.runtime_data.wol.wecken[MAC]
    assert w.ok is True and w.quelle == "knopf"
    texte = [z.ereignis.text for z in geladen.runtime_data.abruf._ausstehend_journal]
    assert any("Server: Einschalten gedrückt" in x for x in texte)
    assert any("Server: nach 0:0" in x and "(Knopf)" in x for x in texte)


async def test_laeuft_schon_kein_knopf(hass, geladen, hass_ws_client):
    gedrueckt = async_mock_service(hass, "button", "press")
    client = await hass_ws_client(hass)
    with patch.object(wd, "antwortet", AsyncMock(return_value=True)) as gefragt:
        r = await _frage(client, type="heimnetz/wol/einschalten", geraet=_kennung(geladen))
    assert r["result"]["ergebnis"] == "laeuft" and not gedrueckt
    assert gefragt.await_count == 1, "ohne Ping selbst nachsehen, nicht dem Stand der Box glauben"


async def test_doppeltipp_weckt_einmal(hass, geladen, ping_aus, schnell):
    gedrueckt = async_mock_service(hass, "button", "press")
    lz = geladen.runtime_data
    with patch.object(wd, "antwortet", AsyncMock(return_value=True)):
        a, b = await asyncio.gather(lz.wol.einschalten(MAC), lz.wol.einschalten(MAC))
        await hass.async_block_till_done(wait_background_tasks=True)
    assert sorted([a, b]) == ["gesendet", "wartet"] and len(gedrueckt) == 1


async def test_warten_endet_auch_bei_fehler(hass, geladen, ping_aus, schnell, monkeypatch):
    """Scheitert das Nachsenden (Eintrag inzwischen gelöscht), bleibt das Gerät nicht für immer „weckt“."""
    monkeypatch.setattr(wol, "WARTEN_S", 0)
    aufrufe = []

    async def druecken(call):
        aufrufe.append(call)
        if len(aufrufe) > 1:
            raise HomeAssistantError("Eintrag weg")

    hass.services.async_register("button", "press", druecken)
    lz = geladen.runtime_data
    p = wol.plan_pruefen({"mac": MAC, "zeit": "07:00", "tage": [4], "nachsenden": True}, [MAC])
    with patch.object(wd, "antwortet", AsyncMock(return_value=False)):
        await lz.wol.einschalten(MAC, quelle="plan", plan=p)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert lz.wol.wecken[MAC].ende is not None and lz.wol.wecken[MAC].ok is False


async def test_nicht_aufgewacht_mit_warnung(hass, geladen, ping_aus, schnell, monkeypatch):
    monkeypatch.setattr(wol, "WARTEN_S", 0)
    gedrueckt = async_mock_service(hass, "button", "press")
    lz = geladen.runtime_data
    p = wol.plan_pruefen({"mac": MAC, "zeit": "07:00", "tage": [4], "nachsenden": True}, [MAC])
    with (
        patch.object(wd, "antwortet", AsyncMock(return_value=False)),
        patch.object(lz.warnungen, "wol_melden", AsyncMock()) as melden,
    ):
        assert await lz.wol.einschalten(MAC, quelle="plan", plan=p) == "gesendet"
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(gedrueckt) == 2, "einmal nachgesendet"
    assert lz.wol.wecken[MAC].ok is False and melden.await_count == 1
    texte = [z.ereignis.text for z in lz.abruf._ausstehend_journal]
    assert any("nicht im Netz" in x for x in texte) and any("nochmal gesendet" in x for x in texte)


async def test_zeitplan_speichern_und_faellig(hass, geladen, ping_aus, hass_ws_client, schnell):
    gedrueckt = async_mock_service(hass, "button", "press")
    client = await hass_ws_client(hass)
    r = await _frage(
        client,
        type="heimnetz/wol/plan",
        plan={
            "geraet": _kennung(geladen),
            "zeit": "07:00",
            "tage": [0, 1, 2, 3, 4],
            "ohne_feiertage": True,
        },
    )
    assert r["success"], r
    d = (await _frage(client, type="heimnetz/wol"))["result"]
    assert d["plaene"][0]["text"] == "Mo–Fr 07:00" and d["plaene"][0]["naechstes"]
    assert "mac" not in d["plaene"][0]
    lz = geladen.runtime_data
    tz = dt_util.get_default_time_zone()
    with patch.object(wd, "antwortet", AsyncMock(return_value=True)):
        await lz.wol._minute(datetime(2026, 12, 8, 7, 0, tzinfo=tz))  # Feiertag
        assert not gedrueckt
        await lz.wol._minute(datetime(2026, 12, 11, 7, 0, tzinfo=tz))  # Freitag
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(gedrueckt) == 1 and lz.wol.wecken[MAC].quelle == "plan"
    falsch = await _frage(
        client,
        type="heimnetz/wol/plan",
        plan={"geraet": _kennung(geladen), "zeit": "7 Uhr", "tage": [0]},
    )
    assert falsch["error"]["code"] == "ungueltig"
    pid = d["plaene"][0]["id"]
    assert (await _frage(client, type="heimnetz/wol/plan", loeschen=pid))["success"]
    assert lz.einstellungen.wol_plaene == []


async def test_nur_admins(hass, geladen, hass_ws_client, hass_read_only_access_token):
    gast = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _frage(gast, type="heimnetz/wol"))["success"], "ansehen darf jeder"
    for msg in (
        {"type": "heimnetz/wol/einschalten", "geraet": "x"},
        {"type": "heimnetz/wol/kandidaten"},
        {"type": "heimnetz/wol/plan", "loeschen": "ab"},
        {"type": "heimnetz/wol/pruefen", "geraet": "x", "was": "start"},
        {"type": "heimnetz/wol/hinzufuegen", "geraet": "x"},
    ):
        assert (await _frage(gast, **msg))["error"]["code"] == "unauthorized", msg


async def test_pruefen_und_hinzufuegen(hass, geladen, hass_ws_client, schnell):
    """3.9: Kandidat (Fernseher per WLAN), Haken merken, Prüfen bis „ok“, dann Einträge anlegen."""
    lz = geladen.runtime_data
    client = await hass_ws_client(hass)
    k = (await _frage(client, type="heimnetz/wol/kandidaten"))["result"]
    tv = next(x for x in k["weitere"] if x["name"] == "fernseher")
    assert tv["hinweis"] == "wlan"
    r = await _frage(
        client, type="heimnetz/wol/haken", geraet=tv["id"], haken={"tv_mobil": True, "boese": True}
    )
    assert r["success"] and lz.einstellungen.wol_haken == {"00:11:22:33:44:02": {"tv_mobil": True}}
    antworten = iter([True, False, True])
    with (
        patch.object(wd, "antwortet", AsyncMock(side_effect=lambda ip: next(antworten))),
        patch.object(wd, "senden") as senden,
    ):
        r = await _frage(client, type="heimnetz/wol/pruefen", geraet=tv["id"], was="start")
        assert r["success"], r
        await hass.async_block_till_done(wait_background_tasks=True)
    senden.assert_called_once_with("00:11:22:33:44:02", "192.168.170.60")
    d = (await _frage(client, type="heimnetz/wol"))["result"]
    assert d["pruefung"]["phase"] == "ok" and d["pruefung"]["haken"] == {"tv_mobil": True}

    neu = MockConfigEntry(domain="wake_on_lan", title="x")
    with (
        patch.object(
            hass.config_entries.flow, "async_init", AsyncMock(return_value={"flow_id": "1"})
        ) as init,
        patch.object(
            hass.config_entries.flow,
            "async_configure",
            AsyncMock(return_value={"type": "create_entry", "result": neu}),
        ) as konf,
        patch.object(wd.Woldienst, "_benennen", AsyncMock()),
    ):
        r = await _frage(client, type="heimnetz/wol/hinzufuegen", geraet=tv["id"], ping=True)
        assert r["success"], r
    assert [c.args[0] for c in init.call_args_list] == ["wake_on_lan", "ping"]
    assert konf.call_args_list[0].args[1] == {
        "mac": "00:11:22:33:44:02",
        "broadcast_address": "192.168.170.255",
        "broadcast_port": 9,
    }
    assert konf.call_args_list[1].args[1] == {"host": "192.168.170.60"}


async def test_schon_eingerichtet(hass, geladen, hass_ws_client):
    client = await hass_ws_client(hass)
    r = await _frage(client, type="heimnetz/wol/hinzufuegen", geraet=_kennung(geladen))
    assert r["error"]["code"] == "ungueltig" and "schon Wake on LAN" in r["error"]["message"]
    r = await _frage(client, type="heimnetz/wol/einschalten", geraet="gibtsnicht")
    assert r["error"]["code"] == "not_found"


async def test_pruefen_jetzt_senden_erst_wenn_aus(hass, geladen, hass_ws_client, monkeypatch):
    monkeypatch.setattr(wol, "PROBE_S", 0.01)
    client = await hass_ws_client(hass)
    k = (await _frage(client, type="heimnetz/wol/kandidaten"))["result"]
    tv = next(x for x in k["weitere"] if x["name"] == "fernseher")
    with (
        patch.object(wd, "antwortet", AsyncMock(return_value=True)),
        patch.object(wd, "senden") as senden,
    ):
        assert (
            await _frage(
                client, type="heimnetz/wol/pruefen", geraet=tv["id"], was="start", auto=False
            )
        )["success"]
        r = await _frage(client, type="heimnetz/wol/pruefen", geraet=tv["id"], was="senden")
        assert r["error"]["code"] == "ungueltig" and "noch im Netz" in r["error"]["message"]
        await _frage(client, type="heimnetz/wol/pruefen", geraet=tv["id"], was="abbrechen")
        await hass.async_block_till_done(wait_background_tasks=True)
    senden.assert_not_called()
    assert geladen.runtime_data.wol.pruefung.phase == "abgebrochen"


async def test_pruefen_ohne_adresse(hass, geladen):
    """Gerät ohne Adresse (Switch in der Testliste): kein Test – „aus“ ließe sich nicht von „läuft“ unterscheiden."""
    with pytest.raises(Ungueltig, match="Adresse"):
        await geladen.runtime_data.wol.pruefen("02:11:22:33:44:05", "start")
