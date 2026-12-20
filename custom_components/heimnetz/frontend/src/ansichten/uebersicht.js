// Reiter „Übersicht“ – Lagebild (1.1, abgenommen 20.11.2026, Mockup mockups/seiten/uebersicht.html 0.3; 0.5 vom
// 20.12.2026: Leitung des gefundenen Routers – mit UniFi Pi → Gateway → WAN → Internet, die FRITZ!Box daneben als eine
// Zeile, Punktfeld mit Herkunft, ohne Wächter die Kachel Wake on LAN): schlanke
// Kopfzeile, Leitung Pi → FRITZ!Box → Zugang → Internet, Punktfeld der Geräte mit „🗺️ Netzkarte ›“, Mini-Kacheln Heute
// und Wächter, Meldezeile; Befunde, Prüfungen und wichtige Ereignisse im Fenster „Befunde und Ereignisse“.
// Zustände, Texte und die wichtigste Meldung liefert die Integration (heimnetz/uebersicht → kopf, leitung, meldung,
// waechter); die Seite zeichnet nur.
import { html, nothing } from 'lit';
import { zahl, zeit, vor, punkt } from '../format.js';
import { t } from '../sprache.js';
import { taste } from './teile.js';

const standZeit = (s) => zeit(s).replace(new RegExp(`^${t('Heute {uhr}', { uhr: '' })}`), '');

const ZIEL = { pi: 'geraete', box: 'geraete', gateway: 'geraete', zugang: 'internet', internet: 'protokoll' };
const SYMBOL = { pi: '🍓', box: '🛜', internet: '🌐' };

/** Gibt es den Reiter gerade? (UniFi Etappe 1: die Integration liefert die Liste je nach Router.) */
const gibt = (u, reiter) => !Array.isArray(u.reiter) || u.reiter.includes(reiter);

/** Zu einem Reiter, wenn es ihn gibt; Geräte immer mit der Liste (die Karte bleibt sonst als gewählter Teil stehen). */
function gehe(p, reiter) {
  const u = p._daten.uebersicht || {};
  if (!gibt(u, reiter)) return;
  if (reiter === 'geraete') p.setze('geraete', { teil: 'geraete' }, false);
  p.geh(reiter);
}

const balken = (n) => html`<span class="lb-balken">${[1, 2, 3, 4].map((i) => html`<i class=${i <= n ? 'an' : ''}></i>`)}</span>`;

function leitung(p, u) {
  const l = u.leitung;
  if (!l) return nothing;
  const s = u.speedtest;
  const inetWeg = l.knoten[3].zustand === 'weg';
  const unifi = l.knoten[1].teil === 'gateway';
  return html`<div class="glas-panel lb-leitung">
    <div class="lb-innen"><div class="lb-draht">${l.draehte.map((d) => html`<i class=${d}></i>`)}</div>
    <div class="lb-reihe">${l.knoten.map((k) => html`
      <button class="lb-knoten ${k.zustand}" @click=${() => gehe(p, ZIEL[k.teil])}>
        <span class="rund">${k.symbol || SYMBOL[k.teil]}</span><b>${k.name}</b><small>${k.text}${k.balken != null ? balken(k.balken) : nothing}</small>
      </button>`)}</div></div>
    ${l.hinweis
      ? html`<div class="lb-tempo"><span class="amber">${l.hinweis}</span></div>`
      : inetWeg
      ? html`<div class="lb-tempo"><span class="rot-t">${unifi ? t('Das Gateway antwortet, das Internet nicht.') : t('Die FRITZ!Box antwortet, das Internet nicht.')}</span></div>`
      : s && s.down != null
        ? html`<button class="lb-tempo" @click=${() => p.geh('speedtest')}><span>↓ <b>${zahl(s.down)}</b> Mbit/s</span><span>↑ <b>${zahl(s.up)}</b></span><span><b>${zahl(s.ping)}</b> ms</span><span class="leise">${vor(s.t)}</span></button>`
        : nothing}
  </div>`;
}

/** FRITZ!Box neben UniFi in einer Zeile (1.1 Version 0.5, Herbert: schmal). */
function fritzKurz(p, u) {
  const f = u.fritz_kurz;
  if (!f) return nothing;
  return html`<button class="glas-panel lb-kurz" @click=${() => gehe(p, 'internet')}>
    <span class="rund">🛜</span>
    <span class="kt"><b>${f.name}</b><small>${f.text}${f.balken != null ? balken(f.balken) : nothing}</small></span>
    <span class="punkt ${f.zustand === 'weg' ? 'rot' : f.zustand === 'gut' ? '' : 'grau'}"></span><span class="leise">›</span></button>`;
}

function punktfeld(p, u) {
  const g = u.geraete || {};
  const aus = g.aus != null ? g.aus : !u.box_erreichbar;
  const liste_da = gibt(u, 'geraete');
  const online = aus ? 0 : g.online || 0;
  const neu = aus ? 0 : g.neu || 0;
  const wackelt = aus ? 0 : g.wackelt || 0;
  // Punkte je Router fertig von der Integration (UniFi Etappe 1); ältere Antwort: aus den Zahlen
  let punkte = [];
  if (Array.isArray(g.punkte) && !aus) punkte = g.punkte.map((x) => [x.z, x.fb]);
  else for (let i = 0; i < (g.bekannt || 0); i++) punkte.push([i < online - wackelt - neu ? 'an' : i < online - neu ? 'wa' : i < online ? 'neu' : '', false]);
  const liste = () => gehe(p, 'geraete');
  const inhalt = html`
    <div class="lb-pf-kopf"><span class="lb-pf-zahl">${aus ? '–' : online}<small> / ${t('{n} Geräte online', { n: g.bekannt || 0 })}</small></span>
      <span class="leise">${wackelt ? html`<span class="amber">● ${wackelt === 1 ? t('{n} wackelt', { n: wackelt }) : t('{n} wackeln', { n: wackelt })}</span>` : t('alle ruhig')}${neu ? html` · <span class="blau">● ${t('{n} neu', { n: neu })}</span>` : nothing}</span></div>
    <div class="lb-pf-punkte">${punkte.map(([c, fb]) => html`<i class="${c} ${fb ? 'fb' : ''}"></i>`)}</div>
    ${(g.herkunft || []).length ? html`<div class="lb-herkunft">${g.herkunft.map((h) => html`<span><i class=${h.fb ? 'fb' : ''}></i>${h.name}: ${h.online} / ${h.bekannt}</span>`)}</div>` : nothing}
    ${liste_da ? html`<div class="lb-pf-fuss"><span class="leise">${t('Tippen: Geräteliste')}</span>
      <button class="chip glas-panel" @click=${(e) => { e.stopPropagation(); p.setze('geraete', { teil: 'karte' }, false); p.geh('geraete'); }}>🗺️ ${t('Netzkarte ›')}</button></div>` : nothing}`;
  return liste_da
    ? html`<div class="glas-panel lb-punktfeld" role="button" tabindex="0" aria-label=${t('Geräteliste öffnen')} @click=${liste} @keydown=${taste(liste)}>${inhalt}</div>`
    : html`<div class="glas-panel lb-punktfeld">${inhalt}</div>`;
}

function mini(p, u) {
  const h = u.verbrauch_heute;
  const w = u.waechter || {};
  return html`<div class="lb-mini">
    <button class="glas-k glas-panel" @click=${() => gehe(p, 'verbrauch')}><span class="glas-klein">${t('Heute')}</span>
      <span class="glas-wert">${h ? html`${zahl(h.down + h.up, 1)}<small> GB</small>` : '–'}</span>
      <span class="glas-kwk">${h ? `↓ ${zahl(h.down, 1)} · ↑ ${zahl(h.up, 1)}` : t('keine Zählerdaten')}</span></button>
    ${u.waechter || !u.wol
      ? html`<button class="glas-k glas-panel" @click=${() => gehe(p, 'waechter')}><span class="glas-klein">🛡️ ${t('Wächter')}</span>
      <span class="glas-wert lb-wort"><span class="punkt ${w.punkt === 'ok' ? '' : w.punkt || 'grau'}"></span>${w.wort || '–'}</span>
      <span class="glas-kwk">${w.text || ''}${w.t ? ` ${vor(w.t)}` : ''}</span></button>`
      : html`<button class="glas-k glas-panel" @click=${() => gehe(p, 'wol')}><span class="glas-klein">💤 ${t('Wake on LAN')}</span>
      <span class="glas-wert lb-wort">${u.wol.wort}</span><span class="glas-kwk">${u.wol.text}</span></button>`}
  </div>`;
}

function meldezeile(p, u) {
  const m = u.meldung;
  if (!m) return nothing;
  return html`<button class="glas-panel lb-meldezeile" @click=${() => p.befundeOeffnen()}>
    <span class="anzahl ${m.art}">${m.n}</span>
    <span class="text"><b>${m.titel}</b><span>${m.t ? `${t('zuletzt:')} ${m.text} · ${zeit(m.t)}` : m.text}</span></span>
    <span class="leise">›</span></button>`;
}

export function uebersicht(p, u) {
  const k = u.kopf || { punkt: 'grau', titel: '' };
  return html`<div class="lb">
    <div class="lb-kopf"><span class="lb-titel"><span class="punkt ${k.punkt}"></span>${k.titel}</span>
      <span class="lb-stand">${t('Stand {zeit}', { zeit: standZeit(u.stand) })}
        <button class="chip glas-panel" title=${t('Einstellungen')} @click=${() => p.einstellungenOeffnen()}>⚙</button></span></div>
    ${(u.fehler || []).length ? html`<p class="fein">${t('Abfrage unvollständig: {fehler}', { fehler: u.fehler.join(' · ') })}</p>` : nothing}
    ${leitung(p, u)}${fritzKurz(p, u)}${punktfeld(p, u)}${mini(p, u)}${meldezeile(p, u)}
  </div>`;
}

/** Fenster „Befunde und Ereignisse“ (Tipp auf die Meldezeile). */
export function befundeBlatt(p) {
  const u = p._daten.uebersicht || {};
  const befunde = u.befunde || [];
  return html`<div class="griff"></div><button class="zu" aria-label=${t('Schließen')} @click=${() => p.zu()}>✕</button>
    <h3>${t('Befunde und Ereignisse')}</h3><div class="leise">${t('{n} offen', { n: befunde.length })} · ${t('aus den Prüfungen jede Minute')}</div>
    <div class="gruppe">${t('Befunde')}</div>
    ${befunde.length
      ? befunde.map((b) => html`<div class="befund"><span class="punkt ${punkt(b.stufe)}"></span><div><b>${b.titel}</b><p>${b.text}</p></div></div>`)
      : html`<div class="leer">${t('Im Moment nichts Auffälliges.')}</div>`}
    <div class="gruppe">${t('Prüfungen')}</div>
    ${(u.pruefungen || []).map((x) => html`<div class="zeile">
      <span style="display:flex;gap:10px;align-items:center"><span class="punkt ${x.ok === true ? '' : x.ok === false ? 'rot' : 'grau'}"></span>${x.name}</span>
      <span class="leise" style="text-align:right">${x.wert}</span></div>`)}
    <div class="gruppe">${t('Wichtige Ereignisse')}</div>
    ${(u.wichtig || []).length
      ? u.wichtig.map((z) => html`<div class="ereig"><span class="punkt ${punkt(z.stufe)}"></span><time>${zeit(z.t)}</time><span>${z.text}</span></div>`)
      : html`<div class="leer">${t('Noch keine.')}</div>`}
    <div class="leiste" style="margin-top:6px"><button class="knopf" @click=${() => { p.zu(); p.geh('protokoll'); }}>${t('ganzes Journal ›')}</button></div>`;
}
