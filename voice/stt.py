#!/usr/bin/env python3
"""Local speech recognition for the dictation of Maestro's desk: Parakeet Ultra (Moondream,
post-training of NVIDIA Parakeet-TDT-0.6B-v3), int8 ONNX, sherpa-onnx, CPU, greedy decoding. Nothing leaves the machine.

Small HTTP server on 127.0.0.1: the desk (web/app.py) passes it the recording, already
converted by the browser to 16-bit mono 16 kHz PCM, and receives the raw text.

  POST /transcribe   body = PCM s16le mono 16 kHz
                     -> {"text", "duration", "seconds", "recovered", "unheard", "corrected",
                        "applied" ({"vers" of a correction: replacements made})}
  GET  /health       -> {"model", "threads"}

Chunking taken from an earlier speech-to-text project, three defects measured in this model:
  1. a chunk that stops mid-speech comes back truncated or empty -> each chunk is surrounded
     by silence;
  2. a long recording in one piece drifts (switch to English, middle lost) -> chunks
     of 12 s at most, cut at the quietest moment between 5 and 12 s;
  3. a chunk may skip a passage -> any passage where voice is heard without a recognized word is
     re-decoded alone (then with 1 s of context), otherwise marked "[...]".
No hotwords (they require beam search, which makes this model drift): proper
nouns are corrected by the list kept by Maestro (corrections.py, applied here before returning
the text), then by Maestro from context (message prefixed "[voice]").

Model: parakeet-ultra/ folder next to this script (put in place and verified by install.sh).
Settings: PARAKEET_THREADS (6), STT_BIND (127.0.0.1), STT_PORT (8741).
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import sherpa_onnx

from corrections import Corrections

MODEL = "parakeet-ultra"
MODEL_DIR = Path(__file__).parent / MODEL
THREADS = int(os.environ.get("PARAKEET_THREADS", "6"))
BIND = os.environ.get("STT_BIND", "127.0.0.1")
PORT = int(os.environ.get("STT_PORT", "8741"))
RATE = 16000
MAX_SECONDS = 600

PAD_BEFORE, PAD_AFTER = 0.3, 0.6  # silence added around each chunk (s)
MAX_PIECE, MIN_PIECE = 12, 5      # longest chunk, and the shortest a cut may leave (s)
GAP, GAP_VOICE = 1.0, 0.6         # gap without a word of this duration, containing this much voice -> re-decoded
UNHEARD = "[…]"

recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
    encoder=str(MODEL_DIR / "encoder.int8.onnx"), decoder=str(MODEL_DIR / "decoder.int8.onnx"),
    joiner=str(MODEL_DIR / "joiner.int8.onnx"), tokens=str(MODEL_DIR / "tokens.txt"),
    num_threads=THREADS, sample_rate=RATE, feature_dim=80, decoding_method="greedy_search",
    model_type="nemo_transducer", provider="cpu")
LOCK = threading.Lock()  # a single decoding at a time
correct = Corrections()  # Maestro's list, re-read when the file changes


def decode(samples):
    padded = np.concatenate([np.zeros(round(PAD_BEFORE * RATE), np.float32), samples,
                             np.zeros(round(PAD_AFTER * RATE), np.float32)])
    stream = recognizer.create_stream()
    stream.accept_waveform(RATE, padded)
    recognizer.decode_stream(stream)
    return stream.result.tokens, stream.result.timestamps


def pause_bounds(x, a, b):
    """Cuts [a, b) into chunks of at most MAX_PIECE s, at the quietest 200 ms between MIN and MAX."""
    mx, mn, win, hop = MAX_PIECE * RATE, MIN_PIECE * RATE, RATE // 5, RATE // 50
    energy = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    bounds, start = [a], a
    while b - start > mx:
        starts = np.arange(start + mn, start + mx - win + 1, hop)
        best = starts[np.argmin(energy[starts + win] - energy[starts])] + win // 2
        bounds.append(int(best))
        start = int(best)
    bounds.append(b)
    return bounds


def voice_map(x):
    """One cell per 50 ms slice: voice if louder than 10 % of the "loud" level (90th percentile)."""
    frame = RATE // 20
    n = len(x) // frame
    rms = np.sqrt((x[:n * frame].astype(np.float64).reshape(n, frame) ** 2).mean(axis=1)) if n else np.zeros(0)
    loud = np.sort(rms)[int(n * 0.9)] if n else 0.0
    return frame, (rms > loud * 0.1) if loud > 0 else np.zeros(n, bool)


def to_words(tokens, stamps, s0):
    words = []
    for tok, ts in zip(tokens, stamps):
        t = ts - PAD_BEFORE + s0 / RATE
        if tok.startswith(" ") or not words:
            words.append([t, tok.strip()])
        else:
            words[-1][1] += tok
    return [w for w in words if w[1]]


def transcribe(x):
    frame, voiced = voice_map(x)
    stats = {"recovered": 0, "unheard": 0}

    def span(s0, s1, depth):
        bounds = pause_bounds(x, s0, s1)
        words = []
        for a, b in zip(bounds, bounds[1:]):
            if b - a >= RATE // 10:
                words += to_words(*decode(x[a:b]), a)
        words.sort(key=lambda w: w[0])
        if depth >= 1:
            return words
        # Sound without a word is a lost word: these passages are re-decoded alone
        times = [s0 / RATE] + [w[0] for w in words] + [s1 / RATE]
        extra = []
        for k in range(len(times) - 1):
            lo = times[k] + (0 if k == 0 else 0.5)  # a word lasts ~0.5 s from its start
            hi = times[k + 1] - 0.05
            if hi - lo < GAP:
                continue
            voice = voiced[int(lo * RATE) // frame:-(-int(hi * RATE) // frame)].sum() * frame / RATE
            if voice < GAP_VOICE:
                continue
            inside = lambda w, k=k: times[k] < w[0] < times[k + 1]
            a = max(0, round((lo - 0.4) * RATE))
            b = min(len(x), round((hi + 0.1) * RATE))
            found = [w for w in span(a, b, depth + 1) if inside(w)]
            if not found:  # second chance, with a second of context
                found = [w for w in span(max(0, a - RATE), min(len(x), b + RATE // 2), depth + 1) if inside(w)]
            if not found and voice >= 2 * GAP_VOICE:
                found = [[lo, UNHEARD]]
                stats["unheard"] += 1
            else:
                stats["recovered"] += len(found)
            extra += found
        return sorted(words + extra, key=lambda w: w[0])

    text = " ".join(w[1] for w in span(0, len(x), 0))
    return text, stats


class Handler(BaseHTTPRequestHandler):
    server_version = "maestro-stt"
    sys_version = ""

    def log_message(self, fmt, *args):
        sys.stderr.write("%s\n" % (fmt % args))

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {"model": MODEL, "threads": THREADS})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/transcribe":
            return self._json(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= MAX_SECONDS * RATE * 2 or length % 2:
            return self._json(400, {"error": "audio empty, too long or malformed"})
        x = np.frombuffer(self.rfile.read(length), "<i2").astype(np.float32) / 32768
        t0 = time.monotonic()
        with LOCK:
            text, stats = transcribe(x)
            stats["fixes"] = []
            text, stats["applied"] = correct(text, stats["fixes"])
            stats["corrected"] = sum(stats["applied"].values())
        self._json(200, {"text": text, "duration": round(len(x) / RATE, 1),
                         "seconds": round(time.monotonic() - t0, 2), **stats})


def main():
    decode(np.zeros(RATE, np.float32))  # warm-up: the first decoding is slower
    correct.load()  # state of the list in the journal from startup
    httpd = ThreadingHTTPServer((BIND, PORT), Handler)
    httpd.daemon_threads = True
    print(f"Dictation ({MODEL}, {THREADS} threads) on {BIND}:{PORT}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
