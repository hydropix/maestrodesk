# Desk with many windows

Parent: [architecture](architecture.md). Related: [desk-tools](desk-tools.md) · [pitfalls](pitfalls.md).

What keeps the desk light when many windows are open (as of 2026-12-18). Code: `web/static/app.js` (section "many
windows"), `web/static/lod.js`, `web/static/app.css` (rules `.lod-*`). Tests: `tests/test_lod.py`,
`tests/test_bureau_charge.py`. Measure: `tests/bench_fenetres.py`.

## Windows out of sight

| Fact | Value |
|---|---|
| In sight | Tab shown, object within the view + 25 % (`IntersectionObserver`, root `#vp`), window not folded, zoom above the far level (0.19 / 0.22); a focused window or one with a dictation in progress counts as in sight. Phone layout: always in sight (one panel at a time) |
| Not reread out of sight | The timers of the task (`/api/task/<id>`, 4 s), discussion (`/api/talk/<id>`, 1 s / 10 s), Memory (30 s) and Journal (60 s) windows skip a window out of sight and mark it stale (`stale`) |
| Reread on return | A stale window is reread (forced) as soon as it is back in sight: scrolled into the view, unfolded, zoom back above the far level, tab shown again |
| Not concerned | Meeting windows (live replies, plan notification), module windows (their own timers), `/api/state` (every 2 s, 15 s tab hidden), documents and PDF already loaded (stay in the page) |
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

Zoom at 500 windows, one run (2026-12-18, dea2992 → b5b78d2): 32.6 → 13.6 frames/s, p95 83 → 833 ms; not yet
repeated. To tell noise, cost of the level changes (`switch_ms`, `zoom` against `zoom_nolod`) and the rest apart:
`--sizes 500 --phases zoom,zoom_nolod --repeat 5` on both commits.

## Not verified

- Zoom at 500 windows: the one-run drop (see Bench) is neither confirmed nor explained; repeated runs pending.
- Floor hidden at the tile level: the shimmer it removes was not reproduced in a browser (headless captures wait
  for the full raster); to be confirmed on the Director's screen.

Run in CI with Chromium (2026-12-18): `tests/test_bureau_charge.py` (including the panning probe
`test_deplacement_sans_bascule` and the floor), `tests/test_lod.py`. The bench itself has not been run since
its fix.
