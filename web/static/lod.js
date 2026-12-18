'use strict';
/* Maestro — level of detail of the desk windows by zoom (docs/desk-scale.md).
   0 = full window; 1 = frame, large title and state (content not painted); 2 = plain colour tile.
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
