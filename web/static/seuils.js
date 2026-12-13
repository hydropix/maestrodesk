'use strict';
/* Maestro — color of the resource gauges of the PC cards.
   Green (--t) as long as all is well, orange (--o) from warn, red (--r) from alert.
   Only constant to change to change the thresholds. Tested by tests/test_seuils.py. */
const SEUILS = {
  cpu: { warn: 75, alert: 90, samples: 3 }, // %; average of the last `samples` readings (1 / min): an isolated spike does not color
  ram: { warn: 75, alert: 90 },             // % busy
  vram: { warn: 75, alert: 90 },            // % busy (the GPU bar); the compute % is not colored: 100 % = GPU well used
  gpuTemp: { warn: 83, alert: 88 },         // °C: consumer NVIDIA lowers its clock around 83-87 °C
  disk: { warn: 85, alert: 95, warnFree: 30, alertFree: 10 }, // % busy, or fewer than N GB free (small disks)
};
const NIV = ['', 'warn', 'alert'];
// '' (green), 'warn' (orange) or 'alert' (red); unknown value → ''
function niveau(v, s) {
  return v == null || Number.isNaN(v) ? '' : v >= s.alert ? 'alert' : v >= s.warn ? 'warn' : '';
}
// The most severe of several levels
const pire = (...lv) => NIV[Math.max(0, ...lv.map((l) => NIV.indexOf(l || '')))];
// Disk: % busy or free space (bytes) too low
function niveauDisque(pc, free) {
  const s = SEUILS.disk, go = free == null ? null : free / 2 ** 30;
  return pire(niveau(pc, s), go == null ? '' : go < s.alertFree ? 'alert' : go < s.warnFree ? 'warn' : '');
}
// Smoothed CPU: average of the latest readings of hist (column i), current reading included; null if none
function moyenneRecente(hist, i, n = SEUILS.cpu.samples) {
  const recent = (hist || []).slice(-n);
  return recent.length ? recent.reduce((a, r) => a + (r[i] ?? 0), 0) / recent.length : null;
}
