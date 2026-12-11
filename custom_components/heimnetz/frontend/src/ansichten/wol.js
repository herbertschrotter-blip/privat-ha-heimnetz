// Reiter „Wake on LAN“ und Fenster „Zeitplan“ / „Wake on LAN hinzufügen“ (Mockup 1.12 und 3.9, Herbert 11.12.2026).
// Welche Geräte, ob sie im Netz sind, Zeitpläne, Eignung und Prüfen liefert die Integration fertig; hier nur Anzeige und
// Bedienung. Heimnetz schaltet nur ein, nie aus.
import { html, nothing } from 'lit';
import { uhr, zeit } from '../format.js';
import { merke, t } from '../sprache.js';
import { seg, streifen, taste } from './teile.js';

const PUNKT = { an: '', aus: 'grau', weckt: 'amber', fehler: 'rot' };
const TAGE = [merke('Mo'), merke('Di'), merke('Mi'), merke('Do'), merke('Fr'), merke('Sa'), merke('So')];
const HINWEIS = {
  wlan: merke('über WLAN: klappt nur, wenn das Gerät auch im WLAN geweckt werden kann (Fernseher: „Über Mobilgerät einschalten“)'),
  standby: merke('Laptop: weckbar meist nur aus dem Standby, am Netzteil und mit Kabel oder Dock – nicht ausgeschaltet, nicht über WLAN. Darum besser ohne Zeitplan.'),
};
// 3.9 „Vorbereiten“: je System, was man am Gerät einstellt (Schlüssel wie logik/wol.py HAKEN)
const SYSTEME = [['windows', 'Windows'], ['linux', 'Linux'], ['nas', 'NAS'], ['tv', merke('Fernseher')]];
const HAKEN = {
  windows: [
    [merke('BIOS / UEFI'), merke('beim Start mit Entf oder F2')],
    ['bios_wol', merke('Wake on LAN eingeschaltet'), merke('oft „Power On By PCI-E“, „PCIE Devices Power On“ oder „Wake on LAN“')],
    ['bios_tief', merke('Tiefschlaf aus'), merke('„Deep Sleep“ bzw. „ErP Ready“ auf Disabled – sonst bekommt die Netzwerkkarte keinen Strom')],
    [merke('Netzwerkkarte'), merke('Geräte-Manager → Netzwerkadapter')],
    ['nic_magic', merke('Wake on Magic Packet an'), merke('Erweitert → „Wake on Magic Packet“ = Aktiviert')],
    ['nic_aus', merke('Wecken aus dem Ausschalten an'), merke('Erweitert → „Shutdown Wake-On-Lan“ (Realtek) bzw. „Wake from S5“')],
    ['nic_wecken', merke('Gerät darf den Computer wecken'), merke('Energieverwaltung → „Gerät kann den Computer aus dem Standby aktivieren“')],
    ['Windows', ''],
    ['schnellstart', merke('Schnellstart aus'), merke('Energieoptionen → „Schnellstart aktivieren“ aus – sonst ist „Herunterfahren“ kein echtes Aus')],
  ],
  linux: [
    [merke('BIOS / UEFI'), merke('beim Start mit Entf oder F2')],
    ['bios_wol', merke('Wake on LAN eingeschaltet'), merke('oft „Power On By PCI-E“, „PCIE Devices Power On“ oder „Wake on LAN“')],
    ['bios_tief', merke('Tiefschlaf aus'), merke('„Deep Sleep“ bzw. „ErP Ready“ auf Disabled – sonst bekommt die Netzwerkkarte keinen Strom')],
    ['Linux', ''],
    ['linux_ethtool', merke('Wake on LAN der Netzwerkkarte an'), merke('„ethtool -s <karte> wol g“, dauerhaft z. B. über NetworkManager „802-3-ethernet.wake-on-lan magic“')],
  ],
  nas: [
    ['NAS', ''],
    ['nas_wol', merke('Wake on LAN in den Einstellungen des NAS an'), merke('Synology: Hardware & Energie → „WOL auf LAN aktivieren“; QNAP: Energie → „Wake on LAN“')],
  ],
  tv: [
    [merke('Fernseher'), ''],
    ['tv_mobil', merke('Einschalten über das Netz erlaubt'), merke('Samsung: Allgemein → Netzwerk → Experteneinstellungen → „Über Mobilgerät einschalten“; LG: „Mobil-TV ein“')],
  ],
};

const naechstes = (d) => (d.naechstes ? t('nächstes Wecken {zeit} {name}', { zeit: zeit(d.naechstes.t), name: d.naechstes.name }) : '');

function aktion(p, g) {
  if (g.zustand === 'an') return html`<span class="leise wl-k">${t('läuft')}</span>`;
  if (g.zustand === 'weckt') return html`<button class="knopf amber wl-k-knopf" disabled>${t('weckt …')}</button>`;
  return p.istAdmin ? html`<button class="knopf haupt wl-k-knopf" @click=${(e) => { e.stopPropagation(); p.wolEinschalten(g.id); }}>⏻ ${t('Einschalten')}</button>` : nothing;
}

function seit(g) {
  if (g.zustand === 'weckt') return t('weckt seit {uhr}', { uhr: uhr(g.weckt.seit) });
  if (g.zustand === 'fehler') return t('nicht aufgewacht ({uhr})', { uhr: uhr(g.fehler.t) });
  if (!g.seit) return g.zustand === 'an' ? t('im Netz') : t('aus');
  return g.zustand === 'an' ? t('an seit {zeit}', { zeit: zeit(g.seit) }) : t('aus seit {zeit}', { zeit: zeit(g.seit) });
}

const ping = (g) => (g.ping == null ? t('kein Ping eingerichtet') : g.ping ? t('antwortet') : t('antwortet nicht'));
const box = (g) => (g.box == null ? t('nicht in der Geräteliste') : g.box ? t('online') : t('offline'));

function reihe(p, g, offen) {
  const plan = g.plaene.length ? `⏰ ${g.plaene.join(' · ')}` : '';
  const auf = () => p.wolOffen(offen ? null : g.id);
  return html`<div class="wl-r ${offen ? 'offen' : ''}" role="button" tabindex="0" aria-expanded=${offen ? 'true' : 'false'} @click=${auf} @keydown=${taste(auf)}>
    <span class="wl-name"><span class="punkt ${PUNKT[g.zustand]}"></span><span>${g.symbol}</span><b>${g.name}</b></span>
    <span class="wl-k">${g.ip || '–'} · ${g.weg}</span>
    <span class="wl-k">${ping(g)}</span>
    <span class="wl-mini">${streifen(g.streifen)}</span>
    <span class="wl-k">${plan || html`<span class="leise">${t('kein Zeitplan')}</span>`}</span>
    <span class="wl-aktion">${aktion(p, g)}</span>
    <span class="wl-info">${seit(g)} · ${g.ip || '–'} · ${g.weg}${plan ? ` · ${plan}` : ''}</span>
  </div>`;
}

function detail(p, g) {
  return html`<div class="wl-detail">
    <div class="zeile"><span>${t('Zustand')}</span><span class="leise">${seit(g)}</span></div>
    <div class="zeile"><span>Ping</span><span class="leise">${ping(g)}</span></div>
    <div class="zeile"><span>FRITZ!Box</span><span class="leise">${box(g)}</span></div>
    <div class="zeile"><span>Wake on LAN</span><span class="leise">MAC ${g.mac} · ${t('an {ziel}', { ziel: g.ziel })}</span></div>
    <div class="wl-ganz">${streifen(g.streifen)}<div class="wl-achse"><span>${t('vor 24 h')}</span><span>${t('jetzt')}</span></div></div>
    ${g.weckt ? html`<div class="vs-kopf wl-ganz"><b>${t('Paket gesendet um {uhr}', { uhr: uhr(g.weckt.seit) })}</b><br><span class="leise">${t('Ein PC braucht meist 1–3 Minuten, bis er antwortet · gilt bis {uhr} als unterwegs', { uhr: uhr(g.weckt.bis) })}</span></div>` : nothing}
    ${g.zustand === 'fehler' ? html`<div class="vs-kopf wl-ganz"><b>${t('Kein Lebenszeichen nach dem Wecken')}</b><br><span class="leise">${t('Meist liegt es am Gerät: Netzwerkkarte ohne Strom (BIOS „Deep Sleep“/„ErP“), Wecken in Windows aus oder Schnellstart an. Nach einem Stromausfall einmal von Hand starten. Gegenprobe: mit einem anderen PC im Netz wecken.')}</span></div>` : nothing}
    ${g.hinweis && HINWEIS[g.hinweis] ? html`<p class="hinweis wl-ganz">${t(HINWEIS[g.hinweis])}</p>` : nothing}
    <div class="wl-ganz">${g.ereignisse.length
      ? g.ereignisse.map((e) => html`<div class="ereig"><span class="punkt ${e.stufe === 'warnung' ? 'amber' : ''}"></span><time>${zeit(e.t)}</time><span>${e.text}</span></div>`)
      : html`<div class="leer">${t('Noch nichts geweckt.')}</div>`}</div>
    ${p.istAdmin ? html`<div class="leiste wl-ganz">
      ${g.hinweis === 'standby' ? nothing : html`<button class="knopf leise-k" @click=${() => p.wolPlanOeffnen(null, g.id)}>⏰ ${t('Zeitplan')}</button>`}
      <span style="flex:1"></span>${aktion(p, g)}</div>` : nothing}
  </div>`;
}

function liste(p, d) {
  const offen = p._opt.wol.offen;
  const zeilen = (l) => l.map((g) => html`${reihe(p, g, g.id === offen)}${g.id === offen ? detail(p, g) : nothing}`);
  const im = d.geraete.filter((g) => g.zustand === 'an');
  const aus = d.geraete.filter((g) => g.zustand !== 'an');
  return html`<div class="glas-panel block">
    <div class="block-kopf"><h3>${t('{an} von {n} an', { an: d.an, n: d.gesamt })}</h3><span class="leise">${naechstes(d) || t('antippen für Details')}</span></div>
    <div class="wl-kopfz"><span>${t('Gerät')}</span><span>${t('Adresse')}</span><span>Ping</span><span>${t('letzte 24 h im Netz')}</span><span>${t('Zeitplan')}</span><span></span></div>
    ${im.length ? html`<div class="wl-gruppe">${t('Im Netz')} · ${im.length}</div>${zeilen(im)}` : nothing}
    ${aus.length ? html`<div class="wl-gruppe">${t('Aus')} · ${aus.length}</div>${zeilen(aus)}` : nothing}
  </div>`;
}

function plaene(p, d) {
  const admin = p.istAdmin;
  return html`<div class="glas-panel block">
    <div class="block-kopf"><h3>${t('Zeitpläne')}</h3><span class="leise">${t('nur einschalten · nur wenn es nicht schon läuft')}</span></div>
    ${d.plaene.length ? d.plaene.map((x) => html`<div class="zeile">
        <span>⏰ ${x.text} · <b>${x.name}</b>${x.ohne_feiertage ? html` <span class="leise">· ${t('nicht an Feiertagen')}</span>` : nothing}</span>
        <span class="wl-rechts"><span class="leise">${x.naechstes ? t('nächstes {zeit}', { zeit: zeit(x.naechstes) }) : t('aus')}</span>
          ${admin ? html`<button class="sw ${x.an ? 'on' : ''}" role="switch" aria-checked=${x.an ? 'true' : 'false'} aria-label=${t('Zeitplan an')} @click=${() => p.wolPlanAn(x, !x.an)}><i></i></button>
            <button class="knopf leise-k wl-k-knopf" @click=${() => p.wolPlanOeffnen(x)}>${t('Bearbeiten')}</button>` : nothing}</span>
      </div>`)
      : html`<div class="leer">${t('Noch kein Zeitplan.')}</div>`}
    ${admin && d.geraete.length ? html`<div class="leiste"><span style="flex:1"></span><button class="knopf leise-k" @click=${() => p.wolPlanOeffnen(null)}>＋ ${t('Zeitplan')}</button></div>` : nothing}
  </div>`;
}

function verlauf(d) {
  return html`<div class="glas-panel block">
    <div class="block-kopf"><h3>${t('Verlauf')}</h3><span class="leise">${t('letzte 30 Tage')}</span></div>
    ${d.verlauf.length
      ? d.verlauf.map((e) => html`<div class="ereig"><span class="punkt ${e.stufe === 'warnung' ? 'amber' : ''}"></span><time>${zeit(e.t)}</time><span>${e.text}</span></div>`)
      : html`<div class="leer">${t('Noch nichts geweckt.')}</div>`}
  </div>`;
}

export function wol(p, d) {
  const admin = p.istAdmin;
  const ohne = d.ohne && d.ohne.n
    ? html`<div class="glas-panel block"><div class="zeile wl-ohne"><span>🔎 ${d.ohne.n === 1 ? t('1 Gerät per Kabel ohne Wake on LAN') : t('{n} Geräte per Kabel ohne Wake on LAN', { n: d.ohne.n })} <span class="leise">· ${d.ohne.namen.join(', ')}</span></span>
        ${admin ? html`<button class="knopf leise-k" @click=${() => p.wolHinzu()}>${t('Hinzufügen und prüfen ›')}</button>` : nothing}</div></div>`
    : nothing;
  if (!d.geraete.length) {
    return html`<div class="glas-panel block"><div class="block-kopf"><h3>${t('Was ist Wake on LAN?')}</h3></div>
      <p class="hinweis">${t('Ein ausgeschalteter PC, Server oder Fernseher (ein Laptop meist nur aus dem Standby) lauscht mit seiner Netzwerkkarte auf ein „Magic Packet“ und startet, wenn es ankommt.')}</p>
      <p class="hinweis">${t('Heimnetz führt durch das Einrichten: Gerät aus der Geräteliste wählen, Einstellungen am Gerät abhaken, testen – dann legt es in Home Assistant „Wake on LAN“ und „Ping“ an. Schon dort eingerichtete Geräte erscheinen von selbst.')}</p>
      ${admin ? html`<div class="leiste"><button class="knopf haupt" @click=${() => p.wolHinzu()}>＋ ${t('Gerät aus der Geräteliste hinzufügen')}</button></div>` : nothing}
    </div>${ohne}`;
  }
  return html`
    ${liste(p, d)}
    <div class="raster2">${plaene(p, d)}${verlauf(d)}</div>
    ${ohne}
    ${admin ? html`<div class="leiste"><button class="knopf" @click=${() => p.wolHinzu()}>＋ ${t('Gerät hinzufügen')}</button></div>` : nothing}
    <p class="hinweis" style="padding:0 4px">${t('Geräte kommen aus der Integration „Wake on LAN“ von Home Assistant und werden über die Hardware-Adresse den Geräten der FRITZ!Box zugeordnet. „Einschalten“ drückt deren Knopf – das Paket schickt Home Assistant. „Im Netz“ kommt aus „Ping“ (wenn eingerichtet) und der Geräteliste der Box. Ausschalten kann Heimnetz nicht. Einschalten und Zeitpläne nur für Admins.')}</p>`;
}

// ── Fenster „Zeitplan“ ──

export function wolPlanBlatt(p) {
  const b = p._blatt, f = b.form;
  const geraete = (p._daten.wol && p._daten.wol.geraete) || [];
  const schalter = (k, text, klein) => html`<div class="ez"><span>${t(text)}${klein ? html`<small>${t(klein)}</small>` : nothing}</span>
    <button class="sw ${f[k] ? 'on' : ''}" role="switch" aria-checked=${f[k] ? 'true' : 'false'} @click=${() => p.wolPlanSetze({ [k]: !f[k] })}><i></i></button></div>`;
  return html`<button class="zu" aria-label=${t('Schließen')} @click=${() => p.zu()}>✕</button>
    <h3>${t('Zeitplan')}</h3><div class="leise">${t('Heimnetz schaltet zur Zeit ein – nur wenn das Gerät nicht schon läuft')}</div>
    <div class="ek"><div class="ek-inhalt">
      <div class="ez"><span>${t('Gerät')}</span><select @change=${(e) => p.wolPlanSetze({ geraet: e.target.value })}>
        ${geraete.map((g) => html`<option value=${g.id} ?selected=${g.id === f.geraet} ?disabled=${g.hinweis === 'standby'}>${g.symbol} ${g.name}${g.hinweis === 'standby' ? ` – ${t('nur aus dem Standby, kein Zeitplan')}` : ''}</option>`)}
      </select></div>
      <div class="ez"><span>${t('Einschalten um')}</span><label class="ein"><input type="time" .value=${f.zeit} @change=${(e) => p.wolPlanSetze({ zeit: e.target.value })}></label></div>
      <div class="ez"><span>${t('An diesen Tagen')}</span><div class="seg klein wl-tage" role="group">
        ${TAGE.map((name, i) => html`<button class=${f.tage.includes(i) ? 'on' : ''} aria-pressed=${f.tage.includes(i) ? 'true' : 'false'} @click=${() => p.wolPlanSetze({ tage: f.tage.includes(i) ? f.tage.filter((x) => x !== i) : [...f.tage, i].sort() })}>${t(name)}</button>`)}
      </div></div>
      ${schalter('ohne_feiertage', merke('Nicht an Feiertagen'), merke('Österreich'))}
      <div class="ez"><span>${t('Kommt es nicht ins Netz')}<small>${t('nach 5 Minuten')}</small></span>
        ${seg([[true, t('einmal neu senden')], [false, t('nur melden')]], f.nachsenden, (v) => p.wolPlanSetze({ nachsenden: v }))}</div>
      ${schalter('warnen', merke('Warnung, wenn es nicht klappt'), merke('über das Ziel aus ⚙ → Warnungen'))}
      ${b.fehler ? html`<div class="fehler-band glas-panel">${b.fehler}</div>` : nothing}
      <div class="wa-knoepfe">
        ${f.id ? html`<button class="knopf amber" @click=${() => p.wolPlanLoeschen()}>${b.frage ? t('Wirklich löschen?') : t('Löschen')}</button>` : html`<button class="knopf leise-k" @click=${() => p.zu()}>${t('Abbrechen')}</button>`}
        <button class="knopf haupt" ?disabled=${b.laeuft || !f.geraet || !f.tage.length || !f.zeit} @click=${() => p.wolPlanSpeichern()}>${t('Speichern')}</button>
      </div>
    </div></div>`;
}

// ── Fenster „Wake on LAN hinzufügen“ (3.9) ──

const marke = (text, ok) => html`<span class="leise wa-marke"><span class="vs-st ${ok === true ? 'ok' : ok === false ? 'fehlt' : 'aus'}">${ok === true ? '✓' : ok === false ? '!' : '–'}</span>${text}</span>`;

function schritte(p, b) {
  return html`<div class="seg e-reiter">${[merke('1 Gerät'), merke('2 Vorbereiten'), merke('3 Prüfen')].map((name, i) =>
    html`<button class=${b.schritt === i + 1 ? 'on' : ''} @click=${() => i + 1 < b.schritt && p.wolSetze({ schritt: i + 1, fehler: '' })}>${i + 1 < b.schritt ? '✓ ' : ''}${t(name)}</button>`)}</div>`;
}

function wahl(p, b, x) {
  const zuletzt = x.aktiv ? t('gerade online') : t('offline');
  const rechts = x.hinweis === 'standby' ? marke(t('nur Standby')) : x.hinweis === 'wlan' ? marke(t('WLAN – unsicher')) : marke(x.weg, true);
  return html`<button class="zg" @click=${() => p.wolSetze({ wahl: x.id, system: x.hinweis === 'wlan' && x.symbol === '📺' ? 'tv' : b.system })}>
    <span class="zg-r ${b.wahl === x.id ? 'on' : ''}"></span>
    <span class="wl-zg"><span>${x.symbol} ${x.name}<small>${x.ip || '–'} · ${x.weg} · MAC ${x.mac} · ${zuletzt}</small></span>${rechts}</span></button>`;
}

function schritt1(p, b) {
  const k = b.kandidaten;
  if (!k) return html`<div class="leer">${t('lädt …')}</div>`;
  const such = (b.suche || '').toLowerCase();
  const passt = (x) => !such || x.name.toLowerCase().includes(such) || (x.ip || '').includes(such);
  return html`
    <label class="feld"><input type="search" placeholder=${t('Gerät suchen …')} .value=${b.suche || ''} @input=${(e) => p.wolSetze({ suche: e.target.value })}></label>
    <div class="vs-stufe"><span>${t('Gute Kandidaten')}</span><span class="leise">${t('per Kabel · PC, Server, NAS')}</span></div>
    ${k.gut.filter(passt).map((x) => wahl(p, b, x))}
    ${k.gut.length ? nothing : html`<div class="leer">${t('Kein PC oder Server per Kabel gefunden.')}</div>`}
    ${k.weitere.length ? html`<div class="vs-stufe"><span>${t('Weitere')}</span><span class="leise">${t('meist nicht weckbar')}</span></div>${k.weitere.filter(passt).map((x) => wahl(p, b, x))}` : nothing}
    ${k.ausgeblendet ? html`<div class="zeile"><span class="leise">📱 ${t('{n} Handys, Tablets, Steckdosen …', { n: k.ausgeblendet })}</span><span class="leise">${t('nicht weckbar · ausgeblendet')}</span></div>` : nothing}
    <p class="hinweis">${t('Ob ein Gerät Wake on LAN kann, meldet es nirgends – das zeigt erst der Test im 3. Schritt. Die Vorschläge kommen aus der Geräteliste der FRITZ!Box: Anschlussart, Hardware-Adresse und Art des Geräts.')}</p>`;
}

function schritt2(p, b) {
  const liste = HAKEN[b.system] || HAKEN.windows;
  const offen = liste.filter((z) => z.length === 3 && !b.haken[z[0]]).length;
  return html`
    <p class="hinweis">${t('Diese Einstellungen macht man einmal am Gerät selbst. Heimnetz kann sie von außen nicht sehen – hake ab, was erledigt ist. Der Test im nächsten Schritt zeigt dann, ob es reicht.')}</p>
    ${seg(SYSTEME.map(([k, n]) => [k, t(n)]), b.system, (v) => p.wolSetze({ system: v }))}
    ${liste.map((z) => (z.length === 3
      ? html`<div class="ez"><span>${t(z[1])}<small>${t(z[2])}</small></span><button class="sw ${b.haken[z[0]] ? 'on' : ''}" role="switch" aria-checked=${b.haken[z[0]] ? 'true' : 'false'} @click=${() => p.wolHaken(z[0], !b.haken[z[0]])}><i></i></button></div>`
      : html`<div class="vs-stufe"><span>${t(z[0])}</span><span class="leise">${z[1] ? t(z[1]) : ''}</span></div>`))}
    <div class="vs-stufe"><span>${t('Anzeige „im Netz“')}</span><span></span></div>
    <div class="ez"><span>${t('Ping dazu einrichten')}<small>${t('legt in Home Assistant auch „Ping“ für diese Adresse an')}</small></span>
      <button class="sw ${b.ping ? 'on' : ''}" role="switch" aria-checked=${b.ping ? 'true' : 'false'} @click=${() => p.wolSetze({ ping: !b.ping })}><i></i></button></div>
    ${offen ? html`<div class="vs-kopf"><b>${offen === 1 ? t('1 Punkt offen') : t('{n} Punkte offen', { n: offen })}</b><br><span class="leise">${t('Du kannst trotzdem prüfen – schlägt der Test fehl, zeigt Heimnetz sie als erste Ursache.')}</span></div>` : nothing}`;
}

function zeilen(liste) {
  return liste.map(([ok, text, rechts]) => html`<div class="zeile"><span>${text}</span>${marke(rechts, ok)}</div>`);
}

function schritt3(p, b, x, pr) {
  if (!pr || pr.id !== b.wahl || pr.phase === 'abgebrochen') {
    return html`
      <div class="vs-kopf"><b>${t('Fahr {name} jetzt herunter', { name: x.name })}</b><br><span class="leise">${t('Ganz normal herunterfahren (beim Laptop: Energiesparmodus). Heimnetz wartet, bis das Gerät aus dem Netz ist, und schickt dann das Magic Packet.')}</span></div>
      <div class="ez"><span>${t('Automatisch senden, sobald es aus ist')}<small>${t('sonst mit „Jetzt senden“')}</small></span>
        <button class="sw ${b.auto ? 'on' : ''}" role="switch" aria-checked=${b.auto ? 'true' : 'false'} @click=${() => p.wolSetze({ auto: !b.auto })}><i></i></button></div>`;
  }
  const aus = pr.aus_seit ? t('seit {uhr}', { uhr: uhr(pr.aus_seit) }) : t('noch im Netz');
  const z = [[pr.aus_seit ? true : null, t('{name} aus dem Netz', { name: x.name }), aus]];
  if (pr.gesendet) z.push([true, t('Magic Packet gesendet'), uhr(pr.gesendet)]);
  if (pr.phase === 'warten_aus') {
    return html`${zeilen(z)}<p class="hinweis">${t('Wartet, bis das Gerät nicht mehr antwortet (höchstens 15 Minuten).')}</p>`;
  }
  if (pr.phase === 'zeit_um') {
    return html`${zeilen(z)}<div class="vs-kopf"><b>${t('Das Gerät ist nicht aus dem Netz gegangen')}</b><br><span class="leise">${t('Nach 15 Minuten antwortet es noch. Herunterfahren und nochmal prüfen.')}</span></div>`;
  }
  if (pr.phase === 'gesendet') {
    const s = Math.max(0, Math.round((Date.now() / 1000 - pr.gesendet)));
    z.push([null, t('Wartet auf Antwort'), t('{a} von {b} · alle 5 s', { a: `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`, b: `${pr.warten_s / 60}:00` })]);
    return html`${zeilen(z)}<p class="hinweis">${t('Ein PC braucht meist 1–3 Minuten bis zur ersten Antwort. Schau ruhig am Gerät, ob die Lüfter anlaufen.')}</p>`;
  }
  if (pr.phase === 'ok') {
    z.push([true, t('{name} wieder im Netz', { name: x.name }), t('nach {s} s', { s: Math.round(pr.ende - pr.gesendet) })]);
    return html`${zeilen(z)}<div class="vs-kopf"><b>${t('Geklappt – {name} lässt sich wecken', { name: x.name })}</b><br><span class="leise">${pr.eingerichtet ? t('In Home Assistant eingerichtet – das Gerät steht jetzt in der Liste.') : t('Heimnetz legt in Home Assistant „Wake on LAN“ (Knopf „Einschalten“) und, wenn gewählt, „Ping“ an. Danach steht es in der Liste.')}</span></div>`;
  }
  // fehler: Ursachen in der Reihenfolge der offenen Punkte
  const liste = HAKEN[b.system] || HAKEN.windows;
  const offen = liste.filter((h) => h.length === 3 && !pr.haken[h[0]]);
  z.push([false, t('Keine Antwort'), t('nach 5 Minuten')]);
  return html`${zeilen(z)}
    <div class="vs-stufe"><span>${t('Woran es wahrscheinlich liegt')}</span><span></span></div>
    ${offen.map((h, i) => html`<div class="zeile"><span>${i + 1}. ${t(h[1])}<small class="leise wa-klein">${t('im 2. Schritt offen')}</small></span>${marke(t('offen'), false)}</div>`)}
    <div class="zeile"><span>${offen.length + 1}. ${t('LED an der Buchse aus, wenn das Gerät aus ist?')}<small class="leise wa-klein">${t('dann bekommt die Karte keinen Strom: BIOS „Deep Sleep“/„ErP“')}</small></span>${marke('BIOS')}</div>
    <div class="zeile"><span>${offen.length + 2}. Home Assistant<small class="leise wa-klein">${t('gleiches Netz, Paket ging raus')}</small></span>${marke(t('in Ordnung'), true)}</div>
    <p class="hinweis">${t('Gegenprobe: Mit einem anderen PC im Netz wecken (z. B. WakeMeOnLan). Klappt das auch nicht, liegt es sicher am Gerät.')}</p>`;
}

export function wolBlatt(p) {
  const b = p._blatt;
  const k = b.kandidaten;
  const x = k && [...k.gut, ...k.weitere].find((y) => y.id === b.wahl);
  const pr = p._daten.wol && p._daten.wol.pruefung;
  const laeuft = pr && pr.id === b.wahl && ['warten_aus', 'gesendet'].includes(pr.phase);
  const unter = b.schritt === 1 || !x ? t('Welches Gerät aus der Geräteliste soll sich wecken lassen?') : `${x.symbol} ${x.name} · ${x.ip || '–'} · ${x.weg}`;
  let knoepfe;
  if (b.schritt === 1) {
    knoepfe = html`<button class="knopf leise-k" @click=${() => p.zu()}>${t('Abbrechen')}</button>
      <button class="knopf haupt" ?disabled=${!x} @click=${() => p.wolSetze({ schritt: 2 })}>${t('Weiter')}</button>`;
  } else if (b.schritt === 2) {
    knoepfe = html`<button class="knopf leise-k" @click=${() => p.wolSetze({ schritt: 1 })}>‹ ${t('Zurück')}</button>
      <button class="knopf haupt" @click=${() => p.wolSetze({ schritt: 3 })}>${t('Weiter zum Test')}</button>`;
  } else if (laeuft) {
    knoepfe = html`<button class="knopf leise-k" @click=${() => p.wolPruefen('abbrechen')}>${t('Abbrechen')}</button>
      ${pr.phase === 'warten_aus' ? html`<button class="knopf haupt" ?disabled=${!pr.aus_seit} title=${pr.aus_seit ? '' : t('erst wenn das Gerät aus ist')} @click=${() => p.wolPruefen('senden')}>${t('Jetzt senden')}</button>` : html`<button class="knopf haupt" disabled>${t('Warten …')}</button>`}`;
  } else if (pr && pr.id === b.wahl && pr.phase === 'ok' && !pr.eingerichtet) {
    knoepfe = html`<button class="knopf leise-k" @click=${() => p.zu()}>${t('Nicht hinzufügen')}</button>
      <button class="knopf haupt" ?disabled=${b.laeuft} @click=${() => p.wolHinzufuegen()}>${t('Hinzufügen')}</button>`;
  } else if (pr && pr.id === b.wahl && pr.phase === 'ok') {
    knoepfe = html`<span></span><button class="knopf haupt" @click=${() => p.zu()}>${t('Fertig')}</button>`;
  } else {
    const nochmal = pr && pr.id === b.wahl && ['fehler', 'zeit_um'].includes(pr.phase);
    knoepfe = html`<button class="knopf leise-k" @click=${() => p.wolSetze({ schritt: 2 })}>‹ ${nochmal ? t('Einstellungen prüfen') : t('Zurück')}</button>
      <button class="knopf haupt" @click=${() => p.wolPruefen('start')}>${nochmal ? t('Nochmal testen') : t('Prüfen starten')}</button>`;
  }
  return html`<button class="zu" aria-label=${t('Schließen')} @click=${() => p.zu()}>✕</button>
    <h3>${t('Wake on LAN hinzufügen')}</h3><div class="leise">${unter}</div>
    ${schritte(p, b)}
    <div class="ek"><div class="ek-inhalt">
      ${b.schritt === 1 || !x ? schritt1(p, b) : b.schritt === 2 ? schritt2(p, b) : schritt3(p, b, x, pr)}
      ${b.fehler ? html`<div class="fehler-band glas-panel">${b.fehler}</div>` : nothing}
      <div class="wa-knoepfe">${knoepfe}</div>
    </div></div>`;
}
