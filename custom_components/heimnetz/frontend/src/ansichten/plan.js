// Geräte › Plan (1.13, abgenommen 20.12.2026, Mockup mockups/seiten/topologie.html 0.1): Abgleich mit dem IP-Plan –
// Zähler als Filter (wie geplant, andere IP, falsches Netz, fehlen, nicht im Plan), Suche, Gruppen mit Abweichungen
// zuerst, Fenster je Gerät mit Plan, Wirklichkeit und was zu tun ist. Abgleich und Texte macht die Integration
// (heimnetz/plan); die Seite filtert nur nach dem Status.
import { html, nothing } from 'lit';
import { merke, t } from '../sprache.js';

const ZEICHEN = { ok: '✓', ip: '⚠', netz: '⚠', fehlt: '✗', neu: '?' };
const GRUPPE = { ip: merke('Abweichungen'), netz: merke('Abweichungen'), fehlt: merke('Fehlen (geplant, nie gesehen)'), neu: merke('Nicht im Plan'), ok: merke('Wie geplant') };
const ZAHL = [['alle', null], ['ok', merke('✓ {n} wie geplant')], ['ip', merke('⚠ {n} andere IP')], ['netz', merke('⚠ {n} falsches Netz')],
  ['fehlt', merke('✗ {n} fehlen')], ['neu', merke('? {n} nicht im Plan')]];

export function plan(p, d) {
  if (!d.vorhanden) {
    return html`<div class="glas-panel block"><div class="leer">${t('Noch kein IP-Plan eingelesen.')}</div></div>`;
  }
  const o = p._opt.geraete;
  const filter = o.plan_filter || 'alle';
  const suche = (o.plan_suche || '').toLowerCase();
  const alle = d.zeilen.length;
  const zeilen = d.zeilen.filter((z) => (filter === 'alle' || z.status === filter)
    && (!suche || `${z.name} ${z.unter} ${z.kurz}`.toLowerCase().includes(suche)));
  let gruppe = '';
  return html`<div class="glas-panel block">
    <div class="block-kopf"><h3>${t('Plan und Wirklichkeit')}</h3><span class="leise">${t('IP-Plan vom {datum} · {n} geplante Geräte', { datum: d.datum || '–', n: d.geplant })}</span></div>
    <div class="tp-zahlen">${ZAHL.filter(([k]) => k === 'alle' || d.zahlen[k]).map(([k, text]) => html`<button class="chip glas-panel ${k === filter ? 'on' : ''}" @click=${() => p.setze('geraete', { plan_filter: k }, false)}>${k === 'alle' ? t('Alle {n}', { n: alle }) : t(text, { n: d.zahlen[k] })}</button>`)}</div>
    <div class="leiste"><input class="suche" placeholder=${t('Suchen (Name, Raum, IP)')} .value=${o.plan_suche || ''} @input=${(e) => p.setze('geraete', { plan_suche: e.target.value }, false)}></div>
    ${zeilen.length ? zeilen.map((z) => {
      const g = t(GRUPPE[z.status]);
      const kopf = g !== gruppe ? ((gruppe = g), html`<div class="gruppe">${g}</div>`) : nothing;
      return html`${kopf}<div class="tp-zeile" role="button" tabindex="0" @click=${() => p.planOeffnen(z)}>
        <span>${ZEICHEN[z.status]}</span><span>${z.name}<small>${z.unter}</small></span>
        <span class="r ${z.rot ? 'tp-ab rot' : z.status === 'ip' || z.status === 'netz' ? 'tp-ab' : 'leise'}">${z.kurz}</span></div>`;
    }) : html`<div class="leer">${t('Kein Eintrag passt.')}</div>`}
    <div class="tp-quelle" style="margin-top:10px"><span>📄 ${t('Quelle: {quelle} – ohne Kennwörter, nur in Home Assistant gespeichert', { quelle: d.quelle || t('IP-Plan') })}</span><span>${t('neu einlesen über Claude')}</span></div>
  </div>`;
}

/** Fenster eines Eintrags: Plan, Wirklichkeit, Abweichung, was zu tun ist. */
export function planBlatt(p) {
  const z = p._blatt.zeile;
  const zeilen = [
    z.plan ? [t('Plan'), [z.plan.ip, z.plan.netz, z.plan.funktion].filter(Boolean).join(' · ')] : null,
    z.ist ? [t('Wirklich'), [z.ist.ip, z.ist.netz, z.ist.fest ? t('feste IP') : 'DHCP', z.ist.aktiv ? t('online') : t('offline')].filter(Boolean).join(' · ')] : [t('Wirklich'), t('nicht im Netz gesehen')],
    z.status !== 'ok' ? [t('Abweichung'), z.kurz] : null,
    z.was_tun ? [t('Was tun'), z.was_tun] : null,
    z.plan && z.plan.bedienung ? [t('Bedienung'), z.plan.bedienung] : null,
  ].filter(Boolean);
  return html`<div class="griff"></div><button class="zu" aria-label=${t('Schließen')} @click=${() => p.zu()}>✕</button>
    <h3>${ZEICHEN[z.status]} ${z.name}</h3>
    <div class="leise">${[z.plan && z.plan.modell, z.plan && z.plan.raum].filter(Boolean).join(' · ')}</div>
    <dl class="ui-dl" style="margin:10px 0">${zeilen.map(([a, w]) => html`<dt>${a}</dt><dd class=${a === t('Abweichung') ? 'tp-ab' : ''}>${w}</dd>`)}</dl>
    <p class="hinweis">${t('Heimnetz ändert nichts in UniFi.')}</p>
    ${z.id ? html`<div class="leiste"><button class="knopf" @click=${() => p.geraetOeffnen(z.id)}>${t('Gerät öffnen ›')}</button></div>` : nothing}`;
}
