'use strict';
/* Maestro — gauges of the PC cards: quota dials and chips of the account, resources of the PC.
   Loaded before app.js, whose names it uses at the call only. */

const ago = (sec) => (sec < 90 ? i18n.t('ui.a_linstant') : sec < 5400 ? i18n.t('ui.il_y_a_0_min', Math.round(sec / 60)) : sec < 129600 ? i18n.t('ui.il_y_a_0_h', Math.round(sec / 3600)) : i18n.t('ui.il_y_a_0_j', Math.round(sec / 86400)));
function resetAt(sec) {
  const d = new Date(sec * 1000);
  const opt = d - Date.now() < 20 * 36e5 ? { hour: '2-digit', minute: '2-digit' } : { weekday: 'short', hour: '2-digit', minute: '2-digit' };
  return d.toLocaleString(i18n.locale, opt);
}
// Quota window: share used (0-100), or 0 if the window restarted since the reading.
// pace = ideal pace (0-100) = share of the window already elapsed; ahead = consumption ahead of it.
const WIN = { five_hour: 5 * 3600, seven_day: 7 * 86400 };
const left = (sec) => {
  const m = Math.max(1, Math.round(sec / 60));
  return m < 60 ? i18n.t('ui.0_min', m) : m < 1440 ? i18n.t('ui.0_h_1', Math.floor(m / 60), m % 60 ? ' ' + String(m % 60).padStart(2, '0') : '') : i18n.t('ui.0_j_1_h', Math.floor(m / 1440), Math.floor((m % 1440) / 60));
};
function win(w, len) {
  if (!w || w.used == null) return null;
  const done = w.resets && w.resets * 1000 < Date.now();
  const pc = done ? 0 : clamp(Math.round(w.used * 100), 0, 100);
  const rest = !done && w.resets ? w.resets - Date.now() / 1000 : null;
  const pace = rest != null ? clamp(Math.round(100 * (1 - rest / len)), 0, 100) : null;
  const tip = i18n.t('ui.utilises', pc) + (pace != null ? (` ` + i18n.t('ui.rythme_ideal_reset_dans', pace, left(rest))) : done ? (' ' + i18n.t('ui.fenetre_repartie')) : '');
  return { pc, reset: done ? null : w.resets, fresh: done, pace, ahead: pace != null && pc > pace, tip };
}
function quotaParts(q, account) {
  const five = win(q && q.five_hour, WIN.five_hour), week = win(q && q.seven_day, WIN.seven_day);
  const hot = (w) => (w && w.pc >= 85 ? 'var(--r)' : null);
  const p5 = five ? five.pc : 0, p7 = week ? week.pc : 0;
  const tips = [five && i18n.t('ui.5_h_0', five.tip), week && i18n.t('ui.7_jours_0', week.tip)].filter(Boolean);
  return {
    q, five, week, p5, p7, c5: hot(five) || 'var(--o)', c7: hot(week) || 'var(--v)', tips,
    crit: p5 > CRIT || p7 > CRIT,
    stale: q && Date.now() / 1000 - q.at > 12 * 3600,
    seen: q ? ' ' + i18n.t('ui.releve_0', ago(Date.now() / 1000 - q.at)) : '',
    aria: five ? i18n.t('ui.quota_du_compte_sur_5_heures', account || '', p5, p7) : i18n.t('ui.quota_pas_encore_releve_2'),
  };
}
// Cards are rebuilt when what they show changes (renderMachines, machKey): without alignment, the orbit and indicator lights would restart from
// zero (jump). --ph = negative delay that aligns their phase with the animation clock (1.6 s period).
// Beyond CRIT % (95; 5 h or 7 d window), the red gauge (≥ 85 %) pulses: halo aligned on the animation clock
// (3.2 s period) so it does not restart from zero at each reading.
const CRIT = 95;
const critPhase = () => `;--pc:-${Math.round((document.timeline?.currentTime ?? performance.now()) % 3200)}ms`;
const phase = () => `--ph:-${Math.round((document.timeline?.currentTime ?? performance.now()) % 1600)}ms`;
// Pace marker: small dot placed on the ring at the angle of elapsed time; the share consumed beyond it
// (--k = start of the lead) takes the --ahead tint; before it, the share left up to the marker (--m = its end)
// takes the pale color of the ring. Marker reached, passed or unknown: --m = --p, no margin.
const paceDot = (w, ring) => (w && w.pace != null ? `<i class="pace ${ring}${w.ahead ? ' ahead' : ''}" style="--a:${w.pace / 100}turn"></i>` : '');
const kOf = (w) => (w && w.ahead ? w.pace : w ? w.pc : 0);
const mOf = (w) => (w ? Math.max(w.pc, w.pace ?? 0) : 0);
// title null: no tooltip (row of pc-list.js), the label stays
function dialHtml(Q, busy, title, cls = '') {
  return `<div class="dial ${cls}${busy ? ' busy' : ''}${Q.five ? '' : ' dim'}${Q.stale ? ' stale' : ''}${Q.crit ? ' crit' : ''}" data-tm role="img" aria-label="${esc([Q.aria, ...Q.tips].join('. '))}" ${title == null ? '' : `title="${esc([title, ...Q.tips].join('\n'))}"`}
    style="--c5:${Q.c5};--c7:${Q.c7};--p5:${Q.p5}%;--p7:${Q.p7}%;--k5:${kOf(Q.five)}%;--k7:${kOf(Q.week)}%;--m5:${mOf(Q.five)}%;--m7:${mOf(Q.week)}%;${phase()}${critPhase()}">
    <div class="dial-gap"><div class="dial-wk"><div class="dial-core"><b>${Q.five ? Q.p5 : '—'}</b>${Q.five ? '<small>%</small>' : ''}</div></div></div>
    ${paceDot(Q.five, 'p5')}${paceDot(Q.week, 'p7')}
  </div>`;
}
function chipsHtml(Q, none) {
  const chip = (c, k, p, w) => `<span class="q-chip${w.ahead ? ' ahead' : ''}${p > CRIT ? ' crit' : ''}" data-tm title="${esc(w.tip)}"${p > CRIT ? ` style="${critPhase()}"` : ''}><i style="background:${c}"></i>${k} <b>${i18n.t('ui.pourcent', p)}</b>${w.ahead ? `<span class="q-ahead" aria-label="${i18n.t('ui.en_avance_de_points_sur_le', p - w.pace)}">+${p - w.pace}</span>` : ''}<span class="q-r">${w.fresh ? i18n.t('ui.repartie') : '↻ ' + resetAt(w.reset)}</span></span>`;
  return Q.five ? chip(Q.c5, '5 h', Q.p5, Q.five) + (Q.week ? chip(Q.c7, i18n.t('ui.sem'), Q.p7, Q.week) : '') : `<span class="q-none">${none}</span>`;
}
// Header of the console: one bar per window, same colors, pace marker and lead as the dial
function barsHtml(Q, none) {
  const bar = (k, c, v, w) => `<div class="qb${w.ahead ? ' ahead' : ''}${w.pc > CRIT ? ' crit' : ''}" data-tm title="${esc(w.tip + Q.seen)}" style="--c:${c};--m:var(${v})${w.pc > CRIT ? critPhase() : ''}"><span>${k}</span><span class="qb-t"><i class="qb-m" style="width:${mOf(w)}%"></i><i class="qb-a" style="width:${w.pc}%"></i><i class="qb-u" style="width:${kOf(w)}%"></i>${w.pace != null ? `<u style="left:${w.pace}%"></u>` : ''}</span>` +
    `<span class="qb-v"><b>${i18n.t('ui.pourcent', w.pc)}</b>${w.ahead ? ` <span class="q-ahead" aria-label="${i18n.t('ui.en_avance_de_points_sur_le', w.pc - w.pace)}">+${w.pc - w.pace}</span>` : ''}</span></div>`;
  return Q.five ? `<div class="qbs${Q.stale ? ' stale' : ''}" role="group" aria-label="${esc(Q.aria)}">${bar('5 h', Q.c5, '--o', Q.five)}${Q.week ? bar(i18n.t('ui.sem'), Q.c7, '--v', Q.week) : ''}</div>` : `<span class="q-none">${none}</span>`;
}
// PC resources (metrics_probe.py, every minute): gauge color based on SEUILS (seuils.js)
const GiB = 2 ** 30;
const GO_DEC = (0.5).toLocaleString(i18n.locale).charAt(1); // decimal separator of the locale
const go = (b) => i18n.t('ui.0_go', b >= 100 * GiB ? Math.round(b / GiB) : (b / GiB).toFixed(1).replace('.', GO_DEC));
const pair = (a, b) => i18n.t('ui.0_1_go', (a / GiB).toFixed(1).replace('.', GO_DEC), Math.round(b / GiB));
function resParts(x) {
  if (!x || !x.at) return null;
  const h = x.hist || [];
  const cpuAvg = moyenneRecente(h, 1);
  const peak = (i) => h.reduce((a, r) => Math.max(a, r[i] ?? 0), 0);
  const ramPc = x.ram && x.ram.total ? (100 * x.ram.used) / x.ram.total : null;
  const libre = x.commit && x.commit.total ? x.commit.total - x.commit.used : null; // reservable memory (docs/memory.md)
  const g = (x.gpus || [])[0];
  const vram = g && g.mem_total ? (100 * g.mem_used) / g.mem_total : null;
  const disks = (x.disks || []).map((d) => ({ ...d, pc: d.size ? 100 - (100 * d.free) / d.size : 0 }));
  const dlvl = (d) => niveauDisque(d.pc, d.free);
  const tlvl = g ? niveau(g.temp, SEUILS.gpuTemp) : '';
  const worst = disks.slice().sort((a, b) => NIV.indexOf(dlvl(b)) - NIV.indexOf(dlvl(a)) || a.free - b.free)[0];
  const r = {
    age: Date.now() / 1000 - x.at, offline: !!x.offline,
    cpu: { v: x.cpu, peak: peak(1), lvl: niveau(cpuAvg, SEUILS.cpu) },
    ram: { v: ramPc, peak: peak(2), lvl: x.commit_low ? 'alert' : niveau(ramPc, SEUILS.ram),
      txt: x.commit_low ? i18n.t('ui.memoire_reservable_court', go(libre)) : x.ram ? pair(x.ram.used, x.ram.total) : '',
      tip: libre == null ? '' : i18n.t('ui.memoire_reservable', go(libre)) },
    gpu: g && { v: g.util, peak: peak(3), vram, temp: g.temp, name: g.name,
      lvl: pire(niveau(vram, SEUILS.vram), tlvl),
      txt: pair(g.mem_used * 2 ** 20, g.mem_total * 2 ** 20) },
    disk: worst && { ...worst, lvl: dlvl(worst), others: disks.filter((d) => d !== worst) },
  };
  r.alerts = [];
  if (r.cpu.lvl === 'alert') r.alerts.push('CPU ' + i18n.t('ui.pourcent', Math.round(cpuAvg)));
  if (x.commit_low) r.alerts.push(i18n.t('ui.memoire_reservable_court', go(libre)));
  else if (r.ram.lvl === 'alert') r.alerts.push(i18n.t('ui.memoire_3', Math.round(ramPc)));
  if (r.gpu && r.gpu.lvl === 'alert') r.alerts.push(tlvl === 'alert' ? `GPU ${g.temp} °C` : 'VRAM ' + i18n.t('ui.pourcent', Math.round(vram)));
  if (r.disk && r.disk.lvl === 'alert') r.alerts.push(i18n.t('ui.0_1_libres', r.disk.id, go(r.disk.free)));
  return r;
}
function meter(v, peak, lv) {
  const w = clamp(v ?? 0, 0, 100);
  return `<div class="bar ${lv}"><i style="width:${w}%"></i>${peak > w + 2 ? `<b style="left:${clamp(peak, 0, 100)}%" title="${i18n.t('ui.pic_sur_30_min', Math.round(peak))}"></b>` : ''}</div>`;
}
function resHtml(R) {
  if (!R) return ('<div class="m-res none">' + i18n.t('ui.ressources_premier_releve_dans_la_minute') + '</div>');
  const pc = (v) => (v == null ? '—' : i18n.t('ui.pourcent', Math.round(v)));
  const cell = (k, val, bar, sub, lv, title = '') => `<div class="res ${lv}" title="${esc(title)}"><div class="res-h"><span class="res-k">${k}</span><span class="res-v">${val}</span></div>${bar}<div class="res-s">${sub}</div></div>`;
  const cells = [
    cell('CPU', pc(R.cpu.v), meter(R.cpu.v, R.cpu.peak, R.cpu.lvl), i18n.t('ui.pic_0', pc(R.cpu.peak)), R.cpu.lvl, i18n.t('ui.charge_processeur_trait_pic_sur_30')),
    cell(i18n.t('ui.memoire_2'), pc(R.ram.v), meter(R.ram.v, R.ram.peak, R.ram.lvl), R.ram.txt, R.ram.lvl, R.ram.tip),
    R.gpu ? cell('GPU', pc(R.gpu.v), meter(R.gpu.vram, 0, R.gpu.lvl) , R.gpu.temp >= 75 ? `${R.gpu.temp} °C · ${R.gpu.txt}` : R.gpu.txt, R.gpu.lvl, i18n.t('ui.calcul_pic_c_barre_memoire_video', R.gpu.name, pc(R.gpu.v), pc(R.gpu.peak), R.gpu.temp ?? '?')) : '',
    R.disk ? cell(i18n.t('ui.disque'), go(R.disk.free), meter(R.disk.pc, 0, R.disk.lvl), i18n.t('ui.libres_sur', esc(R.disk.id)), R.disk.lvl, i18n.t('ui.espace_libre_barre_place_occupee') + (R.disk.others.length ? ' · ' + i18n.t('ui.autres_0', R.disk.others.map((d) => i18n.t('ui.0_1_libres', d.id, go(d.free))).join(', ')) : '')) : '',
  ].filter(Boolean);
  const stale = R.offline || R.age > 180;
  return `<div class="m-res${stale ? ' stale' : ''}" style="--n:${cells.length}">${cells.join('')}${stale ? `<div class="res-note">${i18n.t('ui.dernier_releve', tm(esc(ago(R.age))))}</div>` : ''}</div>`;
}
