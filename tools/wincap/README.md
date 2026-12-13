# wincap

Fast video capture of the screen, a window or a region on Windows, made for agents that arrive over SSH. It outputs an MP4 (H.264, NVENC when available), a PNG, or keyframes plus a contact sheet that an agent can look at.

```
%USERPROFILE%\Tools\wincap\wincap.cmd record -Process Unity -Seconds 10 -Keyframes 6
```

## Why a scheduled task
An SSH session runs in Windows session 0, which has no desktop: ffmpeg's `ddagrab`, `gdigrab` and `gfxcapture` all fail there. `wincap.ps1` (session 0) writes `jobs\<id>.job.json` and starts the scheduled task **`WinCap-Host`**: interactive token, manual trigger, run through `conhost --headless`, so no window appears. The task runs `wincap-host.ps1` in the logged-in user's session. The host runs ffmpeg there and writes `jobs\<id>.result.json`, then exits after 6 idle seconds. This is the same pattern as `unity-ensure` / `unity-dialog`. Keyframe extraction and remuxing run directly in session 0.

Capture uses **ffmpeg `gfxcapture`** (Windows.Graphics.Capture, ffmpeg ≥ 8.1). It captures a window even when other windows cover it, has no yellow border, and keeps frames on the GPU up to `hwdownload`. Encoding tries in order `h264_nvenc` → `h264_amf` → `h264_qsv` → `libx264`.

wincap never focuses, moves, restores or closes a window.

## Commands
| Command | What it does |
|---|---|
| `wincap install` | Creates or updates the `WinCap-Host` task. Run it once per PC, from the user's account (SSH is fine). |
| `wincap status` | Interactive session? Screen locked? Task installed? ffmpeg version, running captures. |
| `wincap windows` | Monitors (index, position, size) and visible top-level windows (process, pid, size, title), plus the foreground window. |
| `wincap record <target> -Seconds N` | Records N seconds and waits for the end. |
| `wincap start <target>` / `wincap stop [-Id id]` | Starts a recording in the background; `stop` ends it (default: all running captures) and returns the file. The recording stops by itself after `-MaxSeconds` (600). |
| `wincap shot <target>` | Saves a single PNG. |
| `wincap frames -In video.mp4 [-Count 6] [-Mode uniform\|scene]` | Extracts keyframes plus `sheet.jpg` from any video. |

**Target** (one of):
- nothing: the primary monitor;
- `-Monitor <i>`;
- `-Window "<regex on title>"`;
- `-Process <name|pid>` (e.g. `Unity`, `chrome`, `1234`);
- `-Region x,y,w,h` (desktop pixels, must lie inside one monitor).

If several windows match, the largest one is used. A minimized window cannot be captured: exit 4.

**Options:**
- `-Out <file>`: default `captures\cap-<date>.mp4|png`. Files in `captures\` are purged after 7 days.
- `-Fps 30`: maximum frame rate.
- `-MaxWidth 1920`: downscales above this width.
- `-Quality 28`: CQ/CRF; lower means better and bigger.
- `-NoCursor`.
- `-Encoder auto|h264_nvenc|h264_amf|h264_qsv|libx264`.
- `-Keyframes N`: after `record`/`stop`, extracts N JPGs (≤ 1280 px, timestamp burnt in) plus a contact sheet ≤ 1568 px wide in `<name>_frames\`.
- `-Mode scene`: keyframes on picture changes.
- `-TimeoutSec`.
- `-Json`: a single JSON object on stdout. Fields: `file`, `durationSec`, `frames`, `capturedFrames`, `width`, `height`, `sizeBytes`, `encoder`, `source`, `keyframes[]`, `sheet`, `messages[]`, `exitCode`.

## For an agent
1. `wincap windows -Json` to find the target, if needed.
2. `wincap record -Process Unity -Seconds 8 -Keyframes 6 -Json`.
3. Read `sheet` (one image) or `keyframes[]` with the image reader. Claude cannot read video; never send the MP4 itself.

For a long sequence driven by the agent, use `start` → do things → `stop -Keyframes 8`.

## Exit codes
| Code | Meaning |
|---|---|
| 0 | ok |
| 2 | bad usage |
| 3 | the desktop is locked and the capture failed |
| 4 | target not found, minimized, or no running capture to stop |
| 5 | timeout (host did not answer or did not finish) |
| 6 | no interactive session (nobody logged in), task missing (`install`), or ffmpeg missing |
| 7 | ffmpeg failure: `logTail` in the JSON, full log next to the file |

## Behaviour to know
- **Frames only when the picture changes.** Windows.Graphics.Capture only sends a frame when the content changes; the MP4 keeps the real capture times (variable frame rate). `capturedFrames` is the number of real distinct frames: a Unity editor at rest gives about 7/s, a static window gives 1. For a static capture, wincap holds the last picture until the requested duration (message `Static content`), re-encoded at `-Fps`.
- For a static source, ffmpeg ignores `q`, so the host kills it 3 s after the deadline. The capture is written as MPEG-TS with one flush per packet (`<file>.part.ts`) and then remuxed to MP4, so nothing is lost.
- **Timing:** `record -Seconds N` takes about N + 1.5 s, plus keyframe extraction (≈ 0.3 s per frame). With a static source it takes about N + 6 s. The first call starts the task (≈ 1 s); calls made during the 6 idle seconds reuse the running host.
- **Large output:** a 4K screen is downscaled to 1920 px by default; `-MaxWidth 3840` keeps 4K. 4K at 60 fps with NVENC keeps up in real time on the RTX 4090; the real frame rate is how often the content changes. Expect about 0.1–0.5 MB per 5 s for desktop/editor content.

## Limits
- Someone must be logged in (explorer.exe in a session ≥ 1).
- Locked screen: not tested. Window capture *may* still work; monitor capture shows the lock screen or fails (exit 3).
- Disconnected RDP: not tested.
- No audio.
- Protected content (DRM video, some password fields) comes out black.
- A window on another virtual desktop is cloaked and is not listed.
- Windows 10 1903+ is required (Windows.Graphics.Capture). The yellow capture border is disabled (`display_border=0` default); on Windows 10 it may still show.
- One host task per user; several captures can run at the same time.

## Install on another PC
1. Copy the folder `%USERPROFILE%\Tools\wincap\` (scripts plus `ffmpeg\`, about 440 MB because the ffmpeg binaries are static).
   - Without `ffmpeg\`, wincap falls back to the `ffmpeg.exe` on PATH. It must be ≥ 8.1 for `gfxcapture`: check `ffmpeg -filters | findstr gfxcapture`.
   - To fetch the same build: `winget download --id Gyan.FFmpeg --version 9.1 -d <tmp>`, then copy `ffmpeg.exe` and `ffprobe.exe` from the zip's `bin\` into `wincap\ffmpeg\`.
2. Run `wincap install` once, from the user's account (SSH is fine).
3. Run `wincap status`, then `wincap record -Seconds 2 -Keyframes 2` to test.

## Files
- `wincap.ps1`: CLI (session 0).
- `wincap-host.ps1`: runs in the desktop session.
- `wincap.cmd`: shim.
- `ffmpeg\`: Gyan full build 9.1, GPL, its LICENSE is included.
- `jobs\`: requests and results, plus `host.log` (reset above 1 MB).
- `captures\`: default output.

## Credits and licences
- FFmpeg (GPL build by gyan.dev) does the capture and encoding. The `gfxcapture` filter is by the FFmpeg developers.
- The scheduled-task / `conhost --headless` / request-file pattern comes from `unity-ensure`.
- No third-party code is copied.
  - The contact-sheet idea comes from watch-mcp (MIT).
  - The kill-safe-file and size-limit ideas come from wcap by mmozeiko (Unlicense).
