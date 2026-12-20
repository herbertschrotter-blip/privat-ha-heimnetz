// Reiter „Verbrauch“: Kacheln und Balken je Tag (Download, Upload, davon Speedtests).
import { html, svg, nothing } from 'lit';
import { datum, zahl } from '../format.js';
import { t } from '../sprache.js';
import { kachel, seg } from './teile.js';

const W = 600;
const H = 160;

export function verbrauch(p, d) {
  const o = p._opt.verbrauch;
  const uni = d.unifi;
  if (!d.verfuegbar && !uni) {
    return html`<div class="glas-panel block"><div class="leer">${t('Keine Zähler von FRITZ!Box Tools gefunden („GB empfangen/gesendet“).')}</div></div>`;
  }
  if (!d.verfuegbar) return unifiTeile(p, uni);
  const k = d.kacheln;
  const tage = d.tage;
  const max = Math.max(0.1, ...tage.map((x) => x.down + x.up)) * 1.1;
  const bw = W / Math.max(1, tage.length);
  const balken = tage.map((x, i) => {
    const h1 = (x.down / max) * H, h2 = (x.up / max) * H, h3 = (Math.min(x.speedtest, x.down + x.up) / max) * H; // nie über den Balken des Tages hinaus (GitHub #1)
    const d0 = new Date(`${x.tag}T12:00`);
    return svg`<g><title>${datum(d0)}: ↓ ${zahl(x.down, 1)} GB, ↑ ${zahl(x.up, 1)} GB, ${t('davon Speedtests {gb} GB', { gb: zahl(x.speedtest, 2) })}</title>
      <rect x=${i * bw + 1} y=${H - h1} width=${Math.max(1, bw - 2)} height=${h1} rx="2" fill="var(--s1)"></rect>
      <rect x=${i * bw + 1} y=${H - h1 - h2} width=${Math.max(1, bw - 2)} height=${h2} rx="2" fill="var(--s2)"></rect>
      <rect x=${i * bw + 1} y=${H - h3} width=${Math.max(1, bw - 2)} height=${h3} fill="var(--s4)" opacity=".9"></rect></g>`;
  });
  return html`
    ${k ? html`<div class="glas-raster">
      ${kachel(t('Heute'), html`${zahl(k.heute.down + k.heute.up, 1)}<small> GB</small>`, `↓ ${zahl(k.heute.down, 1)} · ↑ ${zahl(k.heute.up, 1)}`)}
      ${kachel(t('Diese Woche'), html`${zahl(k.woche, 1)}<small> GB</small>`, t('seit Montag'))}
      ${kachel(t('Dieser Monat'), html`${zahl(k.monat, 1)}<small> GB</small>`, t('seit dem 1.'))}
      ${kachel(t('Ø je Tag'), html`${zahl(k.schnitt, 1)}<small> GB</small>`, t('letzte {n} Tage', { n: o.tage }))}
      ${kachel(t('Davon Speedtests'), html`${zahl(k.speedtest, 1)}<small> GB</small>`, t('geschätzt'))}
    </div>` : nothing}
    <div class="glas-panel block">
      <div class="block-kopf"><h3>${uni && !d.fritz ? t('Verbrauch über WAN') : t('Datenverbrauch der ganzen Box')}</h3>${seg([[7, t('{n} Tage', { n: 7 })], [30, t('{n} Tage', { n: 30 })]], o.tage, (v) => p.setze('verbrauch', { tage: v }))}</div>
      <svg class="dia" viewBox="-30 -6 ${W + 36} ${H + 24}">
        ${[0, 0.25, 0.5, 0.75, 1].map((f) => svg`<line class="gitter" x1="0" x2=${W} y1=${H - f * H} y2=${H - f * H}></line><text x="-4" y=${H - f * H + 3} text-anchor="end">${zahl(f * max)}</text>`)}
        ${balken}
        ${svg`<text x="0" y=${H + 16}>${t('vor {n} Tagen', { n: tage.length - 1 })}</text><text x=${W} y=${H + 16} text-anchor="end">${t('heute')}</text>`}
      </svg>
      <div class="legende"><span><i style="background:var(--s1)"></i>Download</span><span><i style="background:var(--s2)"></i>Upload</span><span><i style="background:var(--s4)"></i>${t('davon Speedtests')}</span><span>${t('GB je Tag')}</span></div>
      <p class="hinweis">${uni ? t('UniFi hebt Tagesberichte nur begrenzt auf – Heimnetz merkt sich jeden Tag selbst.') : t('Die FRITZ!Box zählt nur gesamt, nicht je Gerät.')}</p>
    </div>
    ${uni ? unifiTeile(p, uni) : nothing}`;
}

// ── UniFi Etappe 4 (1.5 Version 0.2): je Gerät, je Netz, je App ──
const FARBE = ['var(--blau)', '#bf5af2', 'var(--amber)', 'var(--nk-gruen)', 'var(--s5)', 'var(--ink2)'];

function unifiTeile(p, u) {
  const o = p._opt.verbrauch;
  const netz = (u.netze || []).some((n) => n.name === o.netz) ? o.netz : '';
  const liste = u.geraete.filter((g) => !netz || (g.netz.split(' · ')[0] || '–') === netz); // „–“ wie je Netz
  const max = Math.max(0.001, ...liste.map((g) => g.down + g.up));
  const summe = (u.netze || []).reduce((a, n) => a + n.gb, 0) || 1;
  const wann = { 1: t('heute'), 7: t('{n} Tage', { n: 7 }), 30: t('{n} Tage', { n: 30 }) }[u.zeitraum];
  const zeile = (g) => html`<div class="vb-zeile ${g.id ? 'klick' : ''}" @click=${() => g.id && p.geraetOeffnen(g.id)}>
    <span>${g.anzahl > 1 ? '🔌' : g.kabel ? '🖧' : '📶'}</span>
    <span>${g.anzahl > 1 ? t('{name} ({n} Geräte)', { name: g.name, n: g.anzahl }) : g.name}<small>${g.netz || '–'}</small>
      <div class="vb-balken"><i class="d" style="width:${(g.down / max) * 100}%"></i><i class="u" style="width:${(g.up / max) * 100}%"></i></div></span>
    <span class="vb-wert">${zahl(g.down + g.up, 1)} GB<small>↓ ${zahl(g.down, 1)} · ↑ ${zahl(g.up, 1)}</small></span></div>`;
  return html`<div class="leiste">${seg([[1, t('Heute')], [7, t('{n} Tage', { n: 7 })], [30, t('{n} Tage', { n: 30 })]], u.zeitraum, (v) => p.setze('verbrauch', { zeitraum: v }))}</div>
    <div class="glas-panel block">
      <div class="block-kopf"><h3>${t('Je Gerät')}</h3><span class="leise">${wann} · ${t('{n} Geräte mit Verkehr', { n: u.geraete.reduce((a, g) => a + g.anzahl, 0) })}</span></div>
      ${(u.netze || []).length > 1 ? html`<div class="ui-netz">${[['', t('Alle Netze')], ...u.netze.map((n) => [n.name, n.vlan ? `${n.name} · ${n.vlan}` : n.name])].map(([k, text]) => html`<button class="chip glas-panel ${k === netz ? 'on' : ''}" @click=${() => p.setze('verbrauch', { netz: k }, false)}>${text}</button>`)}</div>` : nothing}
      ${!u.lesbar ? html`<div class="leer">${t('UniFi liefert gerade keine Berichte je Gerät.')}</div>`
        : liste.length ? liste.slice(0, 25).map(zeile) : html`<div class="leer">${t('Noch kein Verkehr in diesem Zeitraum.')}</div>`}
      ${liste.length > 25 ? html`<div class="leise" style="font-size:12px;padding:6px 2px">${t('+ {n} weitere', { n: liste.length - 25 })}</div>` : nothing}
    </div>
    ${(u.netze || []).length ? html`<div class="glas-panel block"><div class="block-kopf"><h3>${t('Je Netz')}</h3><span class="leise">${wann}</span></div>
      <div class="vb-netze">${u.netze.map((n, i) => html`<i style="width:${(n.gb / summe) * 100}%;background:${FARBE[i % FARBE.length]}"></i>`)}</div>
      <div class="legende">${u.netze.map((n, i) => html`<span><i style="background:${FARBE[i % FARBE.length]}"></i>${n.name} ${zahl(n.gb, 1)} GB</span>`)}</div></div>` : nothing}
    <div class="glas-panel block"><div class="block-kopf"><h3>${t('Je App')}</h3></div>
      <div class="vb-hinweis">${u.dpi
        ? t('Die Datenverkehrserkennung von UniFi liefert Daten – die Liste je App kommt mit der nächsten Version von Heimnetz.')
        : t('In UniFi ist die Datenverkehrserkennung aus. Schalte sie ein (Einstellungen → CyberSecure bzw. Datenverkehr → „Traffic Identification“), dann zeigt Heimnetz hier, welche Apps wie viel verbrauchen – nach ein paar Stunden.')}</div></div>`;
}
