// Geräte › Karte mit UniFi: Topologie (1.13, abgenommen 20.12.2026, Mockup mockups/seiten/topologie.html 0.1).
// Nach Anschluss: Baum ab dem Gateway – Switch mit Ports, Access Point mit den Geräten im WLAN (als VLAN-Chips, zum
// Aufklappen). Nach VLAN: je Netz eine Karte (Subnetz, Gateway, DHCP aus dem Plan, Belegung, Abweichungen).
// Filter je Netz und „nur Abweichungen“. Baum, Abweichungen und Texte liefert die Integration (netzkarte → topologie).
import { html, nothing } from 'lit';
import { zahl } from '../format.js';
import { merke, t, tl } from '../sprache.js';
import { seg } from './teile.js';

const SICHT = [['anschluss', merke('nach Anschluss')], ['vlan', merke('nach VLAN')]];
const SYMBOL = { gateway: '🔷', switch: '🔀', ap: '📡', geraet: '•' };
const vlanKlasse = (v) => (v ? `v${v % 6}` : 'v0');

/** Gibt es im Teilbaum ein Gerät, das zum Filter passt? (Wege zu Treffern bleiben sichtbar) */
function passt(k, f) {
  const selbst = k.art === 'geraet' && (!f.netz || k.netz === f.netz) && (!f.abw || !!k.abw);
  return selbst || k.kinder.some((x) => passt(x, f)) || k.wlan.some((x) => passt(x, f));
}

function zeile(p, k, tiefe, f) {
  const unter = [
    k.ip,
    k.netz ? k.netz : null,
    k.ports ? t('{n} von {gesamt} Ports belegt', { n: k.ports[0], gesamt: k.ports[1] }) : null,
    k.poe != null ? `PoE ${zahl(k.poe, 1)} W` : null,
    k.link ? `${k.link} Mbit/s` : null,
    k.signal != null ? `${k.signal} dBm`.replace('-', '−') : null,
  ].filter(Boolean).join(' · ');
  return html`<div class="tp-k ${tiefe ? '' : 'e0'}" style="margin-left:${Math.min(tiefe, 6) * 16}px">
    <span class="rund">${SYMBOL[k.art] || '•'}</span>
    <span>${k.port != null ? html`<span class="tp-port">${t('Port')} ${k.port}</span>` : nothing}<b>${k.name}</b><small>${unter}</small></span>
    <span class="rechts">${k.abw ? html`<span class="tp-ab">${k.abw}</span>` : html`<span class="punkt ${k.verbunden ? '' : 'rot'}"></span>`}</span></div>`;
}

function wlanGruppe(p, ap, tiefe, f) {
  const offen = (p._opt.geraete.aufgeklappt || []).includes(ap.name) || f.abw || f.netz;
  const geraete = ap.wlan.filter((x) => passt(x, f));
  if (!geraete.length) return nothing;
  const je = {};
  for (const g of geraete) je[g.netz || '–'] = (je[g.netz || '–'] || 0) + 1;
  const umschalten = () => {
    const a = p._opt.geraete.aufgeklappt || [];
    p.setze('geraete', { aufgeklappt: a.includes(ap.name) ? a.filter((x) => x !== ap.name) : [...a, ap.name] }, false);
  };
  return html`<div class="tp-gruppe" style="margin-left:${Math.min(tiefe, 6) * 16 + 38}px">
      ${Object.entries(je).map(([n, z]) => html`<span class="tp-vl ${vlanKlasse(geraete.find((g) => (g.netz || '–') === n).vlan)}">${n.split(' · ')[0]} ${z}</span>`)}
      <button class="leise" @click=${umschalten}>${offen ? t('▾ zuklappen') : t('▸ aufklappen')}</button></div>
    ${offen ? geraete.map((g) => zeile(p, g, tiefe + 1, f)) : nothing}`;
}

function baum(p, k, tiefe, f) {
  if (tiefe > 0 && !passt(k, f) && k.art === 'geraet') return nothing;
  if (tiefe > 0 && (f.netz || f.abw) && !passt(k, f)) return nothing;
  return html`${zeile(p, k, tiefe, f)}
    ${k.wlan.length ? wlanGruppe(p, k, tiefe, f) : nothing}
    ${k.kinder.map((x) => baum(p, x, tiefe + 1, f))}`;
}

function netzKarte(n) {
  const gesamt = 254;
  return html`<div class="glas-panel tp-netz">
    <h4><span><span class="tp-vl ${vlanKlasse(n.vlan)}">${n.vlan ? `VLAN ${n.vlan}` : 'Default'}</span> ${n.name}</span><span class="leise" style="font-size:12px">${t('{n} online', { n: n.online })}</span></h4>
    <dl class="tp-dl"><dt>${t('Subnetz')}</dt><dd>${n.subnetz || '–'}</dd><dt>Gateway</dt><dd>${n.gateway}</dd><dt>DHCP</dt><dd>${n.dhcp_bereich}</dd></dl>
    <div class="tp-bel"><i class="fest" style="width:${(n.fest / gesamt) * 100}%"></i><i class="dhcp" style="width:${(n.dhcp / gesamt) * 100}%"></i></div>
    <div class="leise" style="font-size:11.5px">${t('fest {fest} · DHCP {dhcp} von {gesamt} Adressen', { fest: n.fest, dhcp: n.dhcp, gesamt })}</div>
    ${n.hinweis ? html`<div class="tp-ab" style="font-size:12px">⚠ ${n.hinweis}</div>` : !n.im_plan && n.hinweis !== undefined ? nothing : nothing}
  </div>`;
}

export function topologie(p, d) {
  if (!d) return html`<div class="glas-panel block"><div class="leer">${t('Keine Topologie – UniFi meldet kein Gateway.')}</div></div>`;
  const o = p._opt.geraete;
  const sicht = o.topo === 'vlan' ? 'vlan' : 'anschluss';
  const f = { netz: d.netze.some((n) => n.filter === o.topo_netz) ? o.topo_netz : '', abw: !!o.topo_abw };
  const chips = html`<div class="ui-netz">
    ${[['', t('Alle Netze')], ...d.netze.map((n) => [n.filter, n.vlan ? `${n.name} · ${n.vlan}` : n.name])].map(([k, text]) => html`<button class="chip glas-panel ${k === f.netz ? 'on' : ''}" @click=${() => p.setze('geraete', { topo_netz: k }, false)}>${text}</button>`)}
    <button class="chip glas-panel ${f.abw ? 'on' : ''}" @click=${() => p.setze('geraete', { topo_abw: !f.abw }, false)}>⚠ ${t('nur Abweichungen')}</button></div>`;
  return html`<div class="glas-panel block">
    <div class="block-kopf"><h3>${t('Topologie')}</h3>${seg(tl(SICHT), sicht, (v) => p.setze('geraete', { topo: v }, false))}</div>
    ${d.fritz ? html`<div class="leiste"><button class="knopf" @click=${() => p.setze('geraete', { fritzkarte: true }, false)}>🛜 ${t('Sternkarte der FRITZ!Box ›')}</button></div>` : nothing}
    ${chips}
    ${sicht === 'anschluss'
      ? html`<div class="tp-baum">${baum(p, d.baum, 0, f)}</div>
        ${f.abw ? html`<p class="hinweis">${t('Nur Geräte mit Abweichung vom Plan, schwachem Signal oder unbekannt – die Wege dorthin bleiben sichtbar.')}</p>` : nothing}`
      : html`<div class="tp-netze">${d.netze.filter((n) => !f.netz || n.filter === f.netz).filter((n) => !f.abw || n.hinweis).map(netzKarte)}</div>
        <p class="hinweis">${d.plan ? t('Subnetz und DHCP-Bereich aus dem IP-Plan; was UniFi selbst nicht meldet, steht mit „(Plan)“.') : t('Ohne IP-Plan: Subnetz aus den Adressen der Geräte.')}</p>`}
  </div>`;
}
