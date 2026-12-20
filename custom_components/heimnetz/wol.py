"""Wake on LAN (Reiter 1.12 und Fenster 3.9, Herbert 11.12.2026) – dünner HA-Teil.

Geräte kommen aus der Integration „Wake on LAN“ von Home Assistant (je Eintrag Hardware-Adresse und Knopf), ob sie im
Netz sind aus der Integration „Ping“ (gleiche Adresse) und der Geräteliste der FRITZ!Box. Heimnetz schaltet nur ein:
„Einschalten“ und Zeitpläne drücken den Knopf der Integration – das Paket schickt Home Assistant. Nur beim Prüfen eines
neuen Geräts (3.9), das noch keinen Knopf hat, schickt Heimnetz das Magic Packet selbst, ins eigene Heimnetz. Nach dem
Prüfen legt es auf Wunsch die Einträge „Wake on LAN“ und „Ping“ an – wie von Hand in den Einstellungen. Fachliches in
`logik/wol.py`.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import ansichten
from .logik import arten as ar
from .logik import geraete as gr
from .logik import verlauf as vl
from .logik import wlan as wl
from .logik import wol
from .logik.ereignis import INFO, WARNUNG, Ereignis
from .logik.sprache import Ungueltig, t
from .logik.werte import ohne_mac

if TYPE_CHECKING:
    from . import Laufzeit

LOGGER = logging.getLogger(__package__)
WOL = "wake_on_lan"
PING = "ping"
TAG_S = 86_400
SONDEN = (
    445,
    3389,
    22,
    80,
    139,
    5357,
    8080,
)  # TCP: jede Antwort, auch „abgelehnt“, heißt: das Gerät ist da
SONDE_S = 1.5


@dataclass
class Wecken:
    """Ein laufendes oder gerade beendetes Einschalten."""

    mac: str
    name: str
    ip: str
    quelle: str  # knopf, plan, test
    start: float
    nachsenden: bool = False
    warnen: bool = False
    nachgesendet: bool = False
    ende: float | None = None
    ok: bool | None = None


@dataclass
class Pruefung:
    """3.9 „Prüfen“: warten, bis das Gerät aus ist, Paket schicken, auf ein Lebenszeichen warten."""

    mac: str
    name: str
    ip: str
    auto: bool
    phase: str = "warten_aus"  # warten_aus, gesendet, ok, fehler, zeit_um, abgebrochen
    start: float = field(default_factory=time.time)
    aus_seit: float | None = None
    gesendet: float | None = None
    ende: float | None = None


@dataclass(frozen=True)
class Eintrag:
    """Ein Gerät aus der Integration „Wake on LAN“."""

    mac: str
    knopf: str  # entity_id des Knopfs
    name: str
    ziel: str  # Broadcast:Port


async def _sonde(ip: str, port: int) -> bool:
    try:
        _, schreiber = await asyncio.wait_for(asyncio.open_connection(ip, port), SONDE_S)
    except ConnectionRefusedError:
        return True
    except OSError, TimeoutError:
        return False
    schreiber.close()
    return True


async def antwortet(ip: str) -> bool:
    """Lebenszeichen: Ping (wenn icmplib da ist – erst mit, dann ohne Rechte), sonst TCP an üblichen Ports."""
    if not ip:
        return False
    try:
        from icmplib import async_ping  # noqa: PLC0415 – kommt mit der Integration „Ping“, nicht immer da
    except ImportError:
        async_ping = None
    if async_ping is not None:
        # wie die Integration „Ping“: erst mit Rechten (Home Assistant läuft meist als root), sonst ohne
        for privilegiert in (True, False):
            try:
                if (await async_ping(ip, count=1, timeout=1, privileged=privilegiert)).is_alive:
                    return True
                break  # Ping ging raus, keine Antwort: weiter mit TCP (eine Firewall kann Ping schlucken)
            except Exception:  # noqa: BLE001 – keine Rechte für diese Art: nächste versuchen
                continue
    return any(await asyncio.gather(*(_sonde(ip, p) for p in SONDEN)))


def senden(mac: str, ip: str) -> None:
    """Magic Packet ins eigene Heimnetz (blockierend): an den Broadcast des Netzes und den allgemeinen, Port 9."""
    paket = wol.magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for ziel in {wol.broadcast_von(ip), "255.255.255.255"}:
            s.sendto(paket, (ziel, wol.PORT))


class Woldienst:
    def __init__(self, hass: HomeAssistant, lz: Laufzeit) -> None:
        self.hass, self.lz = hass, lz
        self.wecken: dict[str, Wecken] = {}
        self.pruefung: Pruefung | None = None
        self._ab: Callable[[], None] | None = None
        self._sperre = (
            asyncio.Lock()
        )  # Zeitpläne und Haken: lesen, ändern, speichern ohne fremde Änderung dazwischen

    # ── Start, Ende ──
    @callback
    def start(self) -> Callable[[], None]:
        """Zeitpläne: jede volle Minute nachsehen. Zurück: abmelden."""
        self._ab = async_track_time_change(self.hass, self._minute, second=0)
        return self._ab

    def _aufgabe(self, coro: Any, name: str) -> None:
        self.lz.abruf.config_entry.async_create_background_task(self.hass, coro, name)

    # ── Was Home Assistant kennt ──
    def eintraege(self) -> dict[str, Eintrag]:
        """Geräte aus „Wake on LAN“ je Hardware-Adresse (nur geladene Einträge mit Knopf)."""
        reg, geraete = er.async_get(self.hass), dr.async_get(self.hass)
        out: dict[str, Eintrag] = {}
        for e in self.hass.config_entries.async_entries(WOL):
            daten = {**e.data, **e.options}
            if (mac := wol.mac_norm(daten.get("mac"))) is None:
                continue
            knopf = next(
                (
                    x
                    for x in er.async_entries_for_config_entry(reg, e.entry_id)
                    if x.domain == "button"
                ),
                None,
            )
            if knopf is None:
                continue
            g = geraete.async_get(knopf.device_id) if knopf.device_id else None
            name = (g and (g.name_by_user or g.name)) or e.title or mac
            ziel = f"{daten.get('broadcast_address') or '255.255.255.255'}:{daten.get('broadcast_port') or wol.PORT}"
            out[mac] = Eintrag(mac, knopf.entity_id, str(name), ziel)
        return out

    def pings(self) -> dict[str, bool | None]:
        """Zustand der Integration „Ping“ je Adresse: True antwortet, False nicht, None unbekannt."""
        reg = er.async_get(self.hass)
        out: dict[str, bool | None] = {}
        for e in self.hass.config_entries.async_entries(PING):
            host = str({**e.data, **e.options}.get("host") or "")
            for x in er.async_entries_for_config_entry(reg, e.entry_id):
                if x.domain == "binary_sensor" and (s := self.hass.states.get(x.entity_id)):
                    out[host] = {"on": True, "off": False}.get(s.state)
        return out

    def kurz(self, sprache: str) -> dict[str, Any]:
        """Eine Zeile für die Mini-Kachel der Übersicht (ohne FRITZ!Box steht sie statt des Wächters)."""
        e, pings = self.eintraege(), self.pings()
        if not e:
            return {"wort": t("keins", sprache), "text": t("einrichten ›", sprache), "n": 0}
        an = [x for m, x in e.items() if self.im_netz(m, pings)]
        if len(e) == 1:
            x = next(iter(e.values()))
            return {
                "wort": t("1 Gerät", sprache),
                "text": f"{x.name} · {t('an' if an else 'aus', sprache)}",
                "n": 1,
            }
        return {
            "wort": t("{n} Geräte", sprache, n=len(e)),
            "text": t("{an} von {n} an", sprache, an=len(an), n=len(e)),
            "n": len(e),
        }

    def _box(self, mac: str) -> gr.Geraet | None:
        return self.lz.abruf.data.geraete.get(mac) if self.lz.abruf.data else None

    def _ip(self, mac: str) -> str:
        return g.ip if (g := self._box(mac)) else ""

    def im_netz(self, mac: str, pings: dict[str, bool | None]) -> bool:
        """Ping, wenn eingerichtet; sonst der Stand der FRITZ!Box."""
        ip = self._ip(mac)
        if ip and pings.get(ip) is not None:
            return bool(pings[ip])
        return bool((g := self._box(mac)) and g.aktiv)

    # ── Einschalten ──
    async def einschalten(
        self, mac: str, wer: str = "", quelle: str = "knopf", plan: wol.Plan | None = None
    ) -> str:
        """Knopf der Integration drücken und auf ein Lebenszeichen warten. Zurück: gesendet, laeuft (schon im Netz)
        oder wartet (schon unterwegs)."""
        e = self.eintraege().get(mac)
        if e is None:
            raise Ungueltig("Dieses Gerät hat kein Wake on LAN")
        if (w := self.wecken.get(mac)) and w.ende is None:
            return "wartet"
        ip, pings = self._ip(mac), self.pings()
        # mit Ping dessen Stand; ohne selbst nachsehen – die Box führt ein Gerät nach dem Ausschalten noch minutenlang
        # als aktiv
        if pings[ip] if ip and pings.get(ip) is not None else await antwortet(ip):
            return "laeuft"
        if (w := self.wecken.get(mac)) and w.ende is None:
            return "wartet"  # während des Nachsehens kam ein anderer Aufruf (Doppeltipp, Zeitplan)
        w = Wecken(
            mac,
            e.name,
            ip,
            quelle,
            time.time(),
            nachsenden=bool(plan and plan.nachsenden),
            warnen=bool(plan and plan.warnen),
        )
        self.wecken[mac] = w  # vor dem Drücken: ein zweiter Aufruf sieht „wartet“
        try:
            await self.hass.services.async_call(
                "button", "press", {"entity_id": e.knopf}, blocking=True
            )
        except BaseException:
            del self.wecken[mac]
            raise
        s = ansichten.sprache(self.hass)
        text = wol.text_plan(e.name, plan.zeit, s) if plan else wol.text_gedrueckt(e.name, wer, s)
        self.lz.abruf.journal_merken([Ereignis(wol.ART, INFO, text, mac)])
        self._aufgabe(self._warten(w, e), f"heimnetz wol {e.name}")
        return "gesendet"

    async def _warten(self, w: Wecken, e: Eintrag) -> None:
        try:
            await self._warten_innen(w, e)
        except Exception as err:  # noqa: BLE001 – im Hintergrund: melden statt abstürzen
            LOGGER.warning("Heimnetz: Wake on LAN %s: %s", w.name, err)
        finally:
            if w.ende is None:  # Fehler oder Abbruch (z. B. Eintrag gelöscht): nicht ewig „weckt“
                w.ok, w.ende = False, time.time()

    async def _warten_innen(self, w: Wecken, e: Eintrag) -> None:
        s = ansichten.sprache(self.hass)
        bis = time.time() + wol.WARTEN_S
        while True:
            await asyncio.sleep(wol.PROBE_S)
            # nur echte Lebenszeichen – der Stand der Box hinkt nach dem Ausschalten minutenlang nach
            if await antwortet(w.ip) or (w.ip and self.pings().get(w.ip)):
                w.ok, w.ende = True, time.time()
                self.lz.abruf.journal_merken(
                    [
                        Ereignis(
                            wol.ART, INFO, wol.text_da(w.name, w.ende - w.start, w.quelle, s), w.mac
                        )
                    ]
                )
                return
            if time.time() < bis:
                continue
            if w.nachsenden and not w.nachgesendet:
                w.nachgesendet = True
                bis = time.time() + wol.WARTEN_S
                await self.hass.services.async_call(
                    "button", "press", {"entity_id": e.knopf}, blocking=True
                )
                self.lz.abruf.journal_merken(
                    [Ereignis(wol.ART, INFO, wol.text_nachgesendet(w.name, s), w.mac)]
                )
                continue
            w.ok, w.ende = False, time.time()
            minuten = round((w.ende - w.start) / 60)
            self.lz.abruf.journal_merken(
                [Ereignis(wol.ART, WARNUNG, wol.text_nicht_da(w.name, minuten, s), w.mac)]
            )
            if w.warnen and self.lz.warnungen is not None:
                await self.lz.warnungen.wol_melden(lambda sp: wol.text_warnung(w.name, sp), w.name)
            return

    async def _minute(self, jetzt: datetime) -> None:
        jetzt = dt_util.as_local(jetzt)
        for p in self.lz.einstellungen.wol_plaene:
            if not wol.faellig(p, jetzt):
                continue
            try:
                await self.einschalten(p.mac, quelle="plan", plan=p)
            except Exception:
                LOGGER.exception("Heimnetz: Zeitplan Wake on LAN")

    # ── Zeitpläne und Haken ──
    async def plan_speichern(self, roh: dict[str, Any]) -> wol.Plan:
        p = wol.plan_pruefen(roh, self.eintraege())
        async with self._sperre:
            return await self._plan_speichern(roh, p)

    async def _plan_speichern(self, roh: dict[str, Any], p: wol.Plan) -> wol.Plan:
        alt = self.lz.einstellungen.wol_plaene
        if roh.get("id") and not any(x.id == p.id for x in alt):
            raise KeyError(p.id)
        if not roh.get("id") and len(alt) >= wol.HOECHSTENS_PLAENE:
            raise Ungueltig("Höchstens {n} Zeitpläne", n=wol.HOECHSTENS_PLAENE)
        neu = [p if x.id == p.id else x for x in alt] + ([] if roh.get("id") else [p])
        await self.lz.einstellungen.async_wol_setzen(plaene=neu)
        return p

    async def plan_loeschen(self, pid: str) -> None:
        async with self._sperre:
            alt = self.lz.einstellungen.wol_plaene
            if not any(x.id == pid for x in alt):
                raise KeyError(pid)
            await self.lz.einstellungen.async_wol_setzen(plaene=[x for x in alt if x.id != pid])

    async def haken_setzen(self, mac: str, roh: dict[str, Any]) -> None:
        async with self._sperre:
            h = dict(self.lz.einstellungen.wol_haken)
            h[mac] = wol.haken_pruefen(roh)
            await self.lz.einstellungen.async_wol_setzen(haken=h)

    # ── Prüfen (3.9) ──
    def mac_von(self, kennung: str) -> str:
        """Kennung der Seite → Hardware-Adresse (Geräte der Box und aus „Wake on LAN“)."""
        macs = {*self.eintraege(), *(self.lz.abruf.data.geraete if self.lz.abruf.data else {})}
        for mac in macs:
            if vl.geraete_id(mac, self.lz.salz) == kennung:
                return mac
        raise KeyError(kennung)

    def _name(self, mac: str) -> str:
        if e := self.eintraege().get(mac):
            return e.name
        g = self._box(mac)
        return (
            ohne_mac(gr.anzeigename(g.name, ansichten.sprache(self.hass)))
            if g
            else wol.mac_kurz(mac)
        )

    async def pruefen(self, mac: str, was: str, auto: bool = True) -> None:
        p = self.pruefung
        if was == "abbrechen":
            if p and p.phase in ("warten_aus", "gesendet"):
                p.phase, p.ende = "abgebrochen", time.time()
            return
        if was == "senden":
            if not (p and p.mac == mac and p.phase == "warten_aus"):
                raise Ungueltig("Erst „Prüfen“ starten")
            if (
                p.aus_seit is None
            ):  # sonst gälte die Antwort des noch laufenden Geräts als „geklappt“
                raise Ungueltig("Das Gerät ist noch im Netz – erst herunterfahren")
            await self._test_senden(p)
            return
        if p and p.phase in ("warten_aus", "gesendet"):
            p.phase, p.ende = "abgebrochen", time.time()
        if not (ip := self._ip(mac)):
            raise Ungueltig(
                "Adresse des Geräts unbekannt – einmal einschalten, damit die FRITZ!Box sie kennt"
            )
        self.pruefung = Pruefung(mac, self._name(mac), ip, auto)
        self._aufgabe(self._pruefen(self.pruefung), "heimnetz wol prüfen")

    async def _test_senden(self, p: Pruefung) -> None:
        await self.hass.async_add_executor_job(senden, p.mac, p.ip)
        if p.phase == "warten_aus":  # inzwischen abgebrochen: so lassen
            p.phase, p.gesendet = "gesendet", time.time()

    async def _pruefen(self, p: Pruefung) -> None:
        try:
            await self._pruefen_innen(p)
        except Exception as err:  # noqa: BLE001 – im Hintergrund: melden statt abstürzen
            LOGGER.warning("Heimnetz: Wake on LAN prüfen %s: %s", p.name, err)
        finally:
            if (
                p.phase in ("warten_aus", "gesendet") and self.pruefung is p
            ):  # Fehler (z. B. Senden scheiterte)
                p.phase, p.ende = "fehler", time.time()

    async def _pruefen_innen(self, p: Pruefung) -> None:
        aus, ende = 0, p.start + wol.AUS_WARTEN_S
        while p.phase == "warten_aus" and self.pruefung is p:
            da = await antwortet(p.ip) or (p.ip and self.pings().get(p.ip))
            aus = 0 if da else aus + 1
            if da:
                p.aus_seit = None
            if aus >= wol.AUS_PROBEN and p.aus_seit is None:
                p.aus_seit = time.time()
            if aus >= wol.AUS_PROBEN and p.auto:
                await self._test_senden(p)
                break
            if time.time() > ende:
                p.phase, p.ende = "zeit_um", time.time()
                return
            await asyncio.sleep(wol.PROBE_S)
        s = ansichten.sprache(self.hass)
        while p.phase == "gesendet" and self.pruefung is p:
            await asyncio.sleep(wol.PROBE_S)
            if p.phase != "gesendet":
                return
            if await antwortet(p.ip):
                p.phase, p.ende = "ok", time.time()
                self.lz.abruf.journal_merken(
                    [
                        Ereignis(
                            wol.ART,
                            INFO,
                            wol.text_da(p.name, p.ende - (p.gesendet or p.ende), "test", s),
                            p.mac,
                        )
                    ]
                )
                return
            if time.time() > (p.gesendet or 0) + wol.WARTEN_S:
                p.phase, p.ende = "fehler", time.time()
                return

    # ── Hinzufügen (3.9): Einträge wie von Hand anlegen ──
    async def hinzufuegen(self, mac: str, mit_ping: bool) -> None:
        if mac in self.eintraege():
            raise Ungueltig("Dieses Gerät hat schon Wake on LAN")
        name, ip = self._name(mac), self._ip(mac)
        fl = self.hass.config_entries.flow
        r = await fl.async_init(WOL, context={"source": SOURCE_USER})
        r = await fl.async_configure(
            r["flow_id"],
            {"mac": mac, "broadcast_address": wol.broadcast_von(ip), "broadcast_port": wol.PORT},
        )
        if r.get("type") != "create_entry":
            raise Ungueltig(
                "Home Assistant hat „Wake on LAN“ nicht angelegt ({grund})",
                grund=r.get("reason") or r.get("errors") or "?",
            )
        eintraege = [r["result"]]
        if mit_ping and ip and ip not in self.pings():
            p = await fl.async_init(PING, context={"source": SOURCE_USER})
            p = await fl.async_configure(p["flow_id"], {"host": ip})
            if p.get("type") == "create_entry":
                eintraege.append(p["result"])
        s = ansichten.sprache(self.hass)
        self.lz.abruf.journal_merken([Ereignis(wol.ART, INFO, wol.text_eingerichtet(name, s), mac)])
        self._aufgabe(self._benennen(eintraege, name), "heimnetz wol benennen")

    async def _benennen(self, eintraege: list[Any], name: str) -> None:
        """Titel, Gerätename und Name des Knopfs wie beim Einrichten von Hand („<Name> Einschalten“)."""
        reg, geraete = er.async_get(self.hass), dr.async_get(self.hass)
        for e in eintraege:
            self.hass.config_entries.async_update_entry(e, title=name)
        for _ in range(30):
            ents = [
                x for e in eintraege for x in er.async_entries_for_config_entry(reg, e.entry_id)
            ]
            if any(x.domain == "button" for x in ents):
                break
            await asyncio.sleep(1)
        for x in ents:
            if x.device_id:
                geraete.async_update_device(x.device_id, name_by_user=name)
            if x.domain == "button":
                reg.async_update_entity(
                    x.entity_id, name=t("Einschalten", ansichten.sprache(self.hass))
                )

    # ── Ansicht ──
    async def ansicht(self, sprache: str) -> dict[str, Any]:
        eintraege, pings = self.eintraege(), self.pings()
        im = {m: self.im_netz(m, pings) for m in eintraege}
        ha = ansichten.ha_geraete(self.hass)
        return await self.hass.async_add_executor_job(
            self._ansicht, eintraege, pings, im, ha, sprache, time.time(), dt_util.now()
        )

    def _ansicht(
        self,
        eintraege: dict[str, Eintrag],
        pings: dict[str, bool | None],
        im: dict[str, bool],
        ha: dict[str, tuple[str, str]],
        sp: str,
        jetzt: float,
        jetzt_dt: datetime,
    ) -> dict[str, Any]:
        """Blockierend (Journal, Herstellerliste)."""
        lz = self.lz
        stand = lz.abruf.data
        ab_ = jetzt - TAG_S
        symbol = {k: text.split(" ")[0] for k, text in ar.alle(sp, lz.einstellungen.eigene)}
        w = stand.wlan if stand else None
        baender = {f.mac: wl.band_von(f, w.baender) for f in w.geraete} if w else {}
        journal = lz.datenbank.journal_lesen(jetzt - 30 * TAG_S, grenze=500, art=wol.ART)
        plaene = lz.einstellungen.wol_plaene
        geraete: list[dict[str, Any]] = []
        for mac, e in eintraege.items():
            g = self._box(mac)
            ip = g.ip if g else ""
            kennung = vl.geraete_id(mac, lz.salz)
            art = ansichten.art_von(lz, g, kennung, ha, sp) if g else None
            verbindung = gr.verbindung(g.art, g.aktiv, baender.get(mac), g.vpn) if g else ""
            eig = wol.eignung(art.kat if art else "", verbindung, e.name) or ("", "")
            ev = lz.datenbank.geraet_lesen(mac, ab_)
            arten = [(z.t, z.ereignis.art) for z in ev]
            start = vl.vorher(
                lz.datenbank.letzter_zustand(mac, ab_),
                next((a for _, a in arten if a in vl.WECHSEL), None),
                bool(g and g.aktiv),
            )
            wk = self.wecken.get(mac)
            weckt = bool(wk and wk.ende is None)
            fehler = bool(wk and wk.ok is False and jetzt - (wk.ende or 0) < wol.ERGEBNIS_ZEIGEN_S)
            wechsel = [t_ for t_, a in arten if a in ("online", "offline")]
            mp = [p for p in plaene if p.mac == mac]
            geraete.append(
                {
                    "id": kennung,
                    "name": e.name,
                    "symbol": symbol.get(art.kat, "❓") if art else "🖥️",
                    "zustand": wol.zustand(im.get(mac), weckt, fehler),
                    "ip": ip,
                    "weg": _weg(verbindung, sp),
                    "hinweis": eig[1],
                    "ping": None if not ip or ip not in pings else pings[ip],
                    "box": None if g is None else g.aktiv,
                    "seit": max(wechsel) if wechsel else None,
                    "mac": wol.mac_kurz(mac),
                    "ziel": e.ziel,
                    "streifen": vl.streifen(vl.abschnitte(start, arten, ab_, jetzt), ab_, jetzt),
                    "plaene": [wol.plan_text(p, sp) for p in mp if p.an],
                    "weckt": None
                    if not weckt
                    else {
                        "seit": wk.start,
                        "bis": wk.start + wol.WARTEN_S * (2 if wk.nachsenden else 1),
                    },
                    "fehler": None if not fehler else {"t": wk.ende, "start": wk.start},
                    "ereignisse": [
                        {"t": z.t, "stufe": z.ereignis.stufe, "text": z.ereignis.text}
                        for z in journal
                        if z.ereignis.mac == mac
                    ][:5],
                }
            )
        geraete.sort(key=lambda x: (x["zustand"] != "an", x["name"].lower()))
        name_von = {m: e.name for m, e in eintraege.items()}
        kennung_von = {m: vl.geraete_id(m, lz.salz) for m in eintraege}
        pl = []
        for p in plaene:
            if p.mac not in eintraege:
                continue  # Gerät gerade nicht in Home Assistant: Plan bleibt gespeichert, ruht
            n = wol.naechster(p, jetzt_dt)
            pl.append(
                {
                    **{k: v for k, v in p.als_dict().items() if k != "mac"},
                    "geraet": kennung_von[p.mac],
                    "name": name_von[p.mac],
                    "text": wol.plan_text(p, sp),
                    "naechstes": n.timestamp() if n else None,
                }
            )
        pl.sort(key=lambda x: x["naechstes"] or float("inf"))
        naechstes = next((x for x in pl if x["naechstes"]), None)
        ohne = self._kandidaten(eintraege, ha, sp, nur_zahl=True)
        return {
            "an": sum(1 for x in geraete if x["zustand"] == "an"),
            "gesamt": len(geraete),
            "naechstes": {"t": naechstes["naechstes"], "name": naechstes["name"]}
            if naechstes
            else None,
            "geraete": geraete,
            "plaene": pl,
            "verlauf": [
                {"t": z.t, "stufe": z.ereignis.stufe, "text": z.ereignis.text} for z in journal[:8]
            ],
            "ohne": ohne,
            "pruefung": self._pruefung_daten(jetzt, eintraege),
            "aktiv": any(x["weckt"] for x in geraete)
            or bool(self.pruefung and self.pruefung.phase in ("warten_aus", "gesendet")),
        }

    def _pruefung_daten(self, jetzt: float, eintraege: dict[str, Eintrag]) -> dict[str, Any] | None:
        """Im Executor: nur übergebene Einträge, keine Register (die sind nur im Event-Loop sicher)."""
        p = self.pruefung
        if p is None or (p.ende and jetzt - p.ende > wol.ERGEBNIS_ZEIGEN_S):
            return None
        return {
            "id": vl.geraete_id(p.mac, self.lz.salz),
            "name": p.name,
            "ip": p.ip,
            "phase": p.phase,
            "auto": p.auto,
            "start": p.start,
            "aus_seit": p.aus_seit,
            "gesendet": p.gesendet,
            "ende": p.ende,
            "warten_s": wol.WARTEN_S,
            "haken": self.lz.einstellungen.wol_haken.get(p.mac, {}),
            "eingerichtet": p.mac in eintraege,
        }

    async def kandidaten(self, sprache: str) -> dict[str, Any]:
        eintraege, ha = self.eintraege(), ansichten.ha_geraete(self.hass)
        return await self.hass.async_add_executor_job(self._kandidaten, eintraege, ha, sprache)

    def _kandidaten(
        self,
        eintraege: dict[str, Eintrag],
        ha: dict[str, tuple[str, str]],
        sp: str,
        nur_zahl: bool = False,
    ) -> dict[str, Any]:
        """Blockierend: Geräte der Box ohne Wake on LAN, nach Eignung. nur_zahl: nur „per Kabel, gut“ zählen."""
        lz = self.lz
        stand = lz.abruf.data
        if stand is None:
            return (
                {"gut": [], "weitere": [], "ausgeblendet": 0}
                if not nur_zahl
                else {"n": 0, "namen": []}
            )
        symbol = {k: text.split(" ")[0] for k, text in ar.alle(sp, lz.einstellungen.eigene)}
        w = stand.wlan
        baender = {f.mac: wl.band_von(f, w.baender) for f in w.geraete} if w else {}
        gut: list[dict[str, Any]] = []
        weitere: list[dict[str, Any]] = []
        aus = 0
        for mac, g in stand.geraete.items():
            if mac in eintraege or g.vpn or g.gast:
                continue
            kennung = vl.geraete_id(mac, lz.salz)
            art = ansichten.art_von(lz, g, kennung, ha, sp)
            verbindung = gr.verbindung(g.art, g.aktiv, baender.get(mac), g.vpn)
            name = ohne_mac(gr.anzeigename(g.name, sp))
            e = wol.eignung(art.kat, verbindung, name)
            if e is None:
                aus += 1
                continue
            zeile = {
                "id": kennung,
                "name": name,
                "symbol": symbol.get(art.kat, "❓"),
                "ip": g.ip,
                "weg": _weg(verbindung, sp),
                "aktiv": g.aktiv,
                "hinweis": e[1],
                "mac": wol.mac_kurz(mac),
                "haken": lz.einstellungen.wol_haken.get(mac, {}),
            }
            (gut if e[0] == "gut" else weitere).append(zeile)
        for liste in (gut, weitere):
            liste.sort(key=lambda x: (not x["aktiv"], x["name"].lower()))
        if nur_zahl:
            return {"n": len(gut), "namen": [x["name"] for x in gut[:3]]}
        return {"gut": gut, "weitere": weitere, "ausgeblendet": aus}

    def diagnose(self) -> dict[str, Any]:
        """Nur Zahlen."""
        return {
            "geraete": len(self.eintraege()),
            "plaene": len(self.lz.einstellungen.wol_plaene),
            "weckt": sum(1 for w in self.wecken.values() if w.ende is None),
        }


def _weg(verbindung: str, sp: str) -> str:
    if verbindung in ("LAN", "Powerline"):
        return t("Kabel", sp)
    return verbindung.replace(",", ".") if sp != "de" else verbindung or "–"
