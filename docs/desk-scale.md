# Desk with many windows

Parent: [architecture](architecture.md). Related: [desk-tools](desk-tools.md) · [pitfalls](pitfalls.md).

What keeps the desk light when many windows are open (as of 2026-12-18). Code: `web/static/app.js` (section "many
windows"), `web/static/lod.js`, `web/static/app.css` (rules `.lod-*`). Tests: `tests/test_lod.py`,
`tests/test_bureau_charge.py`. `tests/test_charge_dessin.py`. Measures: `tests/bench_fenetres.py`,
`tests/bench_dessin.py`.

## Windows out of sight

| Fact | Value |
|---|---|
| In sight | Tab shown, object within the view + 25 % (`IntersectionObserver`, root `#vp`), window not folded, zoom above the far level (0.19 / 0.22); a focused window or one with a dictation in progress counts as in sight. Phone layout: always in sight (one panel at a time) |
| Not reread out of sight | The timers of the task (`/api/task/<id>`, 4 s), discussion (`/api/talk/<id>`, 1 s / 10 s), Memory (30 s) and Journal (60 s) windows skip a window out of sight and mark it stale (`stale`) |
| Reread on return | A stale window is reread (forced) once it is back in sight: scrolled into the view, unfolded, zoom back above the far level, tab shown again. Spread out (`wakeRun`): first one 350 ms after the view stopped moving (`WAKE_MS`), then one every 60 ms (`WAKE_GAP`), so a zoom out does not reread and redraw every window during the gesture |
| Not concerned | Meeting windows (live replies, plan notification), module windows (their own timers; module `screen` cuts its stream out of sight, [README](../modules/screen/README.md#card-of-the-desk)), `/api/state` (every 2 s, 15 s tab hidden), documents and PDF already loaded (stay in the page) |
| Manual unloading | A window filed in a box is closed (only its card stays) |

## Zoom levels

Windows keep their real content at every zoom (Director, 2026-12-18): the visual levels of detail of #55 (frame with
a large title below 0.33, colour tile below 0.19) were removed, they were unpleasant and did not cure the glitches.

| Level | Zoom (enter below / leave above) | Effect |
|---|---|---|
| 0 (near) | above 0.37 | None |
| 1 (middle) | 0.33 / 0.37 | None (class `lod-1` on `#world`, no rule) |
| 2 (far) | 0.19 / 0.22 | Windows not reread by their timers (texts under ~3 px), reread when the zoom comes back; dotted floor hidden (faded out in 0.25 s, see [pitfalls](pitfalls.md)) |

- Thresholds: `LOD` in `web/static/lod.js` (only place to change them); the gap between the two bounds of a level
  keeps a zoom hovering around it from flickering.
- Class `lod-1` / `lod-2` on `#world`; the only rule on it is `#world.lod-2 .floor`.
- Not on the phone layout (`html.phone`).

## Drawing load

Cause of the holes and flicker seen when many windows are in view (2026-12-21): with a permanent `will-change:
transform` on `#world`, Chromium keeps the plane drawn at the scale of before a zoom out, so the graphics memory grows
as (1 / zoom)² up to the budget of the page (512 MB in the measures); past it, pieces are left undrawn.

| Piece | Rule |
|---|---|
| `rasterStep` (`app.js`, called by `applyView`) | Inline `will-change: transform` on `#world` only while the view moves; dropped for one frame when the zoom falls under `RASTER_STEP` (0.75) × the scale drawn, and `RASTER_REST` (180 ms) after the last movement: the plane is drawn again at the scale shown |
| `translateZ(0)` | Keeps `#world` a layer of its own without `will-change` |
| `?rendu=a` | As before (permanent `will-change`), to compare |
| `?rendu=b` | Current + no blur behind the controls, no animation in the plane |
| `?rendu=c` | No layer for the plane at all |

`?rendu=` is read at load, never saved; it combines with `?readonly=1` and `?stab=1`.

Figures (2026-12-22, `tests/bench_dessin.py`, emulated GPU, view 2560 × 1300 at density 1.5, 40 documents, zoom 1 → 0.15):

| | Before (`a`) | Current |
|---|---|---|
| Runs with undrawn pieces | 6 of 6 | 1 of 10 |
| Most pieces undrawn in a frame | 73 to 129 | 8 (that run), 0 otherwise |
| Tiles at the end | 512 to 513 MB (budget reached) | 210 to 513 MB |

Before, the same view reached the budget from 5 documents on and left pieces undrawn from 10 on. On a view of
1280 × 695 at density 1.5, 20 documents, zoom 0.29: 174 MB before, 89 MB with a step of 0.6. Frames per second
unchanged (`tests/bench_fenetres.py --sizes 40`).

## Mini-map

- Redrawn at most every `MINI_MS` (100 ms) while the view moves, the last drawing always made (`miniSoon`).
- Object sizes kept by a `ResizeObserver` (`sizeOf`, `rectKept`): no forced layout per drawing. `bounds()` and
  `rectOf()` elsewhere still read `offsetWidth` / `offsetHeight`.

## Bench

`tests/bench_fenetres.py` (not run by `tests/run.sh`): for N = 50, 100, 200, 500, a fresh desk (fake instance) and
headless Chromium, N windows on a grid (30 % task windows reread like running tasks, 2 to 8 PDF, the rest long
Markdown documents). Measures: requests/s idle near one window and with the whole desk in view; frames/s, p95 frame
time, frames > 50 ms and main-thread time while panning (mini-map closed, open), zooming 1 → 0.15 → 1, panning at
0.15; JS heap, DOM nodes, documents, RSS of the Chromium processes. Software rendering (no GPU): compare runs made
on the same host.

```sh
# from a clone of the engine on Linux (chromium, ~/dispatch/.venv); "before" = an older commit in a worktree
git worktree add /tmp/md-avant <commit before>
tests/isolated.sh ~/dispatch/.venv/bin/python tests/bench_fenetres.py --root /tmp/md-avant --out /tmp/bench-avant.json
tests/isolated.sh ~/dispatch/.venv/bin/python tests/bench_fenetres.py --out /tmp/bench-apres.json
~/dispatch/.venv/bin/python tests/bench_fenetres.py --compare /tmp/bench-avant.json /tmp/bench-apres.json
git worktree remove /tmp/md-avant
```

Options: `--sizes 50,100` (subset), `--idle 15` (seconds per idle measure), `--phases zoom,zoom_nolod` (gestures
measured; `zoom_nolod` = the zoom gesture with the `LOD` thresholds at 0, no change of level), `--repeat 5` (runs per
size, each on a fresh desk and browser: one run is noise). Every zoom starts at zoom 1 on the first window. For each
zoom the output adds the longest frame, the frames that follow a change of level (`switch_ms`) and the main-thread
split (script, style, layout).

Figures (2026-12-18, GitHub runner, 2 vCPU, software rendering; 2 runs each, `--sizes 50,150,500 --idle 10`):
A = dea2992 (before #55), B = 9a7f45b (#55 with the visual levels of detail), C = this version (real content at
every zoom). Frames/s, p95 in ms in brackets.

| N | Requests/s idle near (A / B / C) | Zoom 1 → 0.15 → 1 (A / B / C) | Pan at 0.15 (A / B / C) |
|---|---|---|---|
| 50 | 4.5–5.1 / 0.9 / 0.9 | 59.8 (17) / 55.8 (17) / 54.3–54.8 (33) | 59.7 / 60 / 59.7 |
| 150 | 10.7–11.1 / 0.9 / 0.9 | 48.3–48.5 (33–50) / 49.3–50.8 (17–33) / 41.8–43.3 (50–67) | 39.4–40.3 / 60 / 30.2–37 |
| 500 | 32.1–32.2 / 0.8 / 0.8 | 42.3–45 (67) / 23.5–25 (133) / 34.6–36.5 (83) | 8.5 / 59.7 / 7.3–7.7 |

- The zoom regression of B at 500 windows was real: each change of level took 420–570 ms (style recalculation
  1.7–1.8 s over the gesture: `visibility` switched on every window subtree at once).
- Without the visual levels (C), panning far out costs what it cost before #55 (all content painted); the drop of
  requests (rereading out of sight) is kept.

## Not verified

- Drawing load: holes reproduced, and nearly all removed, with an emulated GPU only; to be confirmed on the Director's screen.
- Floor hidden far out: the shimmer it removes was not reproduced in a browser (headless captures wait for the full
  raster); to be confirmed on the Director's screen.

Run in CI with Chromium (2026-12-18): `tests/test_bureau_charge.py` (including the panning probe
`test_deplacement_sans_bascule`, the real content at every zoom and the floor), `tests/test_lod.py`, the bench.
