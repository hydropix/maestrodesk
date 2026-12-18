'use strict';
/* Maestro — zoom level of the desk (docs/desk-scale.md). Windows keep their real content at every level.
   0 = near; 1 = middle; 2 = far (windows not reread by their timers, dotted floor hidden).
   Each level is entered below its first bound and left above its second: the gap between them keeps a zoom
   that hovers around a threshold from flickering. Only constant to change to move the thresholds.
   Tested by tests/test_lod.py. */
const LOD = { frame: [0.33, 0.37], tile: [0.19, 0.22] }; // [enter below, leave above] (view scale V.z)
// Level for the scale z, knowing the current level prev (hysteresis)
function lodLevel(z, prev = 0) {
  if (!(z > 0)) return prev || 0;
  if (z < LOD.tile[prev >= 2 ? 1 : 0]) return 2;
  if (z < LOD.frame[prev >= 1 ? 1 : 0]) return 1;
  return 0;
}
