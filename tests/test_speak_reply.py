"""Module `speak`, microphone after a question (modules/speak/reply.md): modules/speak/static/reply.js in node with synthetic sounds and a
small fake page (who speaks, when it opens, when it closes), and the question told by web.py. The real page: test_speak_module.
Run: python -m unittest tests.test_speak_reply"""
import importlib
import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPLY = (ROOT / "modules" / "speak" / "static" / "reply.js").read_text(encoding="utf-8")

SOUND = r"""
const RATE = 48000, N = 2048;
let seed = 7; const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 1073741823.5 - 1; };
const level = (db) => 10 ** (db / 20);
// Sounds: t in s -> sample; `voice` = harmonics of 130 Hz with syllables, 5 a second
const noise = (db) => () => rnd() * 1.7 * level(db);
const voice = (db, hz = 130) => (t) => { let s = 0; for (let k = 1; k < 9; k++) s += Math.sin(2 * Math.PI * hz * k * t) / k; return s * level(db) * (0.25 + 0.75 * Math.abs(Math.sin(Math.PI * 5 * t))); };
const hum = (db, hz = 180) => (t) => Math.sin(2 * Math.PI * hz * t) * 1.4 * level(db);
const click = (db) => (t) => (t % 0.25 < 0.004 ? rnd() * level(db) : 0);
// Opening sound as the microphone would take it back, without echo cancellation, then its tail in the room; over at OVER s
const OPEN = MAESTRO_REPLY_SOUNDS.open, OVER = Math.max(...OPEN.notes.map((n) => n[1] + n[2])) + 0.01;
const echo = (t) => { let s = 0; for (const [hz, at, long] of OPEN.notes) { const u = t - 0.01 - at; if (u >= 0 && u < long + 0.3) s += OPEN.gain * Math.exp(-Math.max(0, u - long * 0.4) * 30) * Math.sin(2 * Math.PI * hz * u); } return s; };
// Runs the gate over parts [[until s, sound, …]]; every part adds the noise of a quiet room, and the opening sound. -> [[event, s]]
function run(parts, o = {}) {
  let rung = null; // s
  const gate = MaestroReplyGate({ wait: 3000, pause: 1500, opened: (ms) => { rung = ms / 1000; return ms + OVER * 1000 + 100; }, ...o });
  const out = [], room = noise(-62), buf = new Float32Array(N);
  for (let ms = 0; ms < 60000; ms += 40) {
    const t = ms / 1000, part = parts.find((p) => t < p[0]) || [0];
    let s = 0;
    for (let i = 0; i < N; i++) { const at = t + i / RATE; buf[i] = part[1] === null ? 0 : room(at) + (rung === null ? 0 : echo(at - rung)) + part.slice(1).reduce((a, f) => a + f(at), 0); s += buf[i] ** 2; }
    const e = gate(ms, 10 * Math.log10(s / N + 1e-12), maestroVoiced(buf, RATE));
    if (e) out.push([e, t]);
    if (e === 'drop' || e === 'done') break;
  }
  return out;
}
"""

PAGE = r"""
const on = {}, onDoc = {}, store = {}, log = [], timers = [];
let now = 1e6; Date.now = () => now; performance.now = () => now;
globalThis.setTimeout = (f, ms) => timers.push([now + ms, f, 0]); globalThis.setInterval = (f, ms) => timers.push([now + ms, f, ms]);
globalThis.clearTimeout = globalThis.clearInterval = (i) => { if (timers[i - 1]) timers[i - 1][1] = null; };
const go = (ms) => { for (const end = now + ms; now < end;) { now += 10; for (const t of timers.slice()) if (t[1] && t[0] <= now) { const f = t[1]; if (t[2]) t[0] += t[2]; else t[1] = null; f(); } } };
const node = () => ({ hidden: false, innerHTML: '', textContent: '', style: { setProperty(k, v) { this[k] = v; } }, parts: {}, querySelector(q) { return this.parts[q] ??= node(); }, ev: {}, classList: { toggle() {} }, attr: {}, setAttribute(k, v) { this.attr[k] = v; }, addEventListener(e, f) { this.ev[e] = f; } });
globalThis.addEventListener = (e, f) => { on[e] = f; };
globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
const body = { map: false, append(n) { this.sign = n; }, classList: { contains: () => body.map } };
globalThis.document = { hidden: false, body, createElement: node, addEventListener: (e, f) => { onDoc[e] = f; } };
let state = 'granted', busy = false, taken = null, sound = () => 0;
Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { permissions: { query: async () => ({ get state() { return state; } }) } } });
const plug = () => ({ connect() {}, disconnect() {}, frequency: {} });
const played = []; // [s, Hz] of the fundamentals: opening 784 1175, closing 523 349
const ctx = { sampleRate: RATE, state: 'running', outputLatency: 0, get currentTime() { return now / 1000; },
  createOscillator: () => ({ frequency: {}, connect() {}, stop() {}, start() { if (MAESTRO_REPLY_SOUNDS.open.notes.concat(MAESTRO_REPLY_SOUNDS.close.notes).some((n) => n[0] === this.frequency.value)) played.push(this.frequency.value); } }),
  createGain: () => ({ gain: { setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} }),
  createMediaStreamSource: plug, createBiquadFilter: plug, createAnalyser: () => ({ ...plug(), getFloatTimeDomainData(b) { for (let i = 0; i < b.length; i++) b[i] = sound(now / 1000 + i / RATE) + rnd() * 0.001; } }) };
const desk = { esc: String, t: (k) => k, active: () => true,
  listen(a) { if (busy) return null; taken = a; const end = (x) => { if (taken === a) { taken = null; log.push(x); a.end(); } }; return { drop: () => end('drop'), finish: () => end('finish') }; } };
const R = MaestroReply(desk);
const key = (k) => { const e = { key: k, used: false, preventDefault() { this.used = true; }, stopImmediatePropagation() {} }; on.keydown(e); return e.used; };
const press = (ours) => on.pointerdown({ target: { closest: () => (ours ? {} : null) } });
const ready = async () => { R.prepare(); await null; await null; await null; };
const open = (spec = '3;1.5') => { const r = R.ask(spec); if (r) taken.open({}, ctx); return r; };
"""


@unittest.skipUnless(shutil.which("node"), "node absent")
class Node(unittest.TestCase):
    def js(self, body, page=False):
        with tempfile.TemporaryDirectory(prefix="reply-") as t:
            f = Path(t) / "x.js"
            f.write_text(REPLY + SOUND + (PAGE if page else "") + "\n(async () => {" + body + "})();", encoding="utf-8")
            r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    # ---------- is somebody speaking? ----------
    def heard_nothing(self, parts, latest=4.1):
        got = self.js(f"console.log(JSON.stringify(run({parts})));")
        self.assertEqual([e for e, _ in got], ["drop"], parts)
        self.assertTrue(3.4 <= got[0][1] <= latest, (parts, got))

    def test_nobody(self):
        self.heard_nothing("[[60, null]]", 5.6)  # muted: declared open after 1.5 s
        for parts in ("[]", "[[60, noise(-35)]]", "[[60, noise(-20)]]", "[[60, hum(-30)]]", "[[2, () => 0], [60, noise(-30)]]",
                      "[[60, click(-6)]]"):  # quiet room, fans, hum, noise that starts, keyboard; the opening sound in all of them
            self.heard_nothing(parts)

    def test_answer_then_end_of_the_sentence(self):
        for start, long, extra in ((0.45, 2, ""), (1, 0.5, ""), (1, 2, ", noise(-45)"), (3.35, 2, ""), (1, 20, "")):
            parts = f"[[{start}, () => 0{extra}], [{start + long}, voice(-24){extra}], [60, () => 0{extra}]]"
            got = self.js(f"console.log(JSON.stringify(run({parts})));")
            self.assertEqual([e for e, _ in got], ["heard", "done"], (parts, got))
            self.assertLess(got[0][1], start + 0.6, parts)
            self.assertTrue(1.2 <= got[1][1] - start - long <= 1.8, (parts, got))

    def test_short_answer_right_after_the_opening_sound(self):
        for gap, long in ((0, 0.3), (0.05, 0.25), (0.1, 0.2), (0.25, 0.2)):  # "oui", "B": s after the sound, length
            got = self.js(f"console.log(JSON.stringify([OVER, run([[OVER + {gap}, () => 0], [OVER + {gap + long}, voice(-24)], [60, () => 0]])]));")
            self.assertEqual([e for e, _ in got[1]], ["heard", "done"], (gap, long, got))
            self.assertTrue(1.2 <= got[1][1][1] - got[0] - gap - long <= 1.8, (gap, long, got))

    def test_time_left(self):
        got = self.js("""const g = MaestroReplyGate({ wait: 3000, pause: 1500, opened: (t) => t + 400 }), out = [g.left(0)];
g(0, -150, false); out.push(g.left(0)); g(40, -62, false); out.push(g.left(40), g.left(440), g.left(1440), g.left(9000));
for (let t = 1000; t <= 1200; t += 40) g(t, t % 80 ? -20 : -28, true); out.push(g.left(1200), g.left(1700), g.left(9000));
console.log(JSON.stringify(out));""")
        self.assertEqual(got, [3000, 3000, 3000, 3000, 2000, 0, 1500, 1000, 0])

    def test_pause_inside_the_answer(self):
        got = self.js("console.log(JSON.stringify(run([[1, () => 0], [2, voice(-24)], [3.1, () => 0], [4, voice(-24)], [60, () => 0]])));")
        self.assertEqual([e for e, _ in got], ["heard", "done"])
        self.assertGreater(got[1][1], 5)

    def test_noise_after_the_answer_does_not_hold_it(self):
        for rest in ("noise(-30)", "hum(-30)", "voice(-54, 170)"):  # fan, hum, somebody far away
            got = self.js(f"console.log(JSON.stringify(run([[1, () => 0], [3, voice(-22)], [60, {rest}]])));")
            self.assertEqual([e for e, _ in got], ["heard", "done"], rest)
            self.assertLess(got[1][1], 9, rest)

    # ---------- when it opens and closes ----------
    def test_opens_then_closes_alone(self):
        """3 s counted from the end of the opening sound; one sound at each end; sign only while the microphone is open."""
        got = self.js("""await ready(); const n = () => body.sign.querySelector('.sl-n').textContent, out = [open(), R.listening, body.sign.hidden];
go(100); out.push(body.sign.hidden, played.slice(), n()); go(1500); out.push(n()); go(1700); out.push(R.listening, n()); go(400); out.push(R.listening, body.sign.hidden, log, played);
console.log(JSON.stringify(out));""", page=True)
        self.assertEqual(got, [True, True, True, False, [784, 1175], "3", "2", True, "1", False, True, ["drop"], [784, 1175, 523, 349]])

    def test_loudspeaker_delay_is_added(self):
        got = self.js("await ready(); ctx.outputLatency = 0.3; open(); go(3600); const a = R.listening; go(300); console.log(JSON.stringify([a, R.listening]));", page=True)
        self.assertEqual(got, [True, False])

    def test_sound_never_late(self):
        self.assertEqual(self.js("await ready(); ctx.state = 'suspended'; open(); go(5000); console.log(JSON.stringify([played, R.listening, log]));", page=True), [[], False, ["drop"]])

    def test_answer_is_finished_not_dropped(self):
        got = self.js("""await ready(); open(); go(500); sound = voice(-24); go(800); const h = R.heard, text = body.sign.querySelector('b').textContent; press(false); key('a'); const kept = R.listening; sound = () => 0; go(1800);
console.log(JSON.stringify([h, text, kept, R.listening, log, played.slice(2)]));""", page=True)
        self.assertEqual(got, [True, "ui.speak_ecoute_voix", True, False, ["finish"], [523, 349]])

    def test_text_typed_wins_over_a_voice(self):
        got = self.js("await ready(); open(); go(500); sound = voice(-24); go(800); const h = R.heard; on.input(); console.log(JSON.stringify([h, R.listening, log]));", page=True)
        self.assertEqual(got, [True, False, ["drop"]])

    def test_refusals(self):
        got = self.js("""const out = {};
out.unknown = open(); await ready();
state = 'prompt'; out.prompt = open(); state = 'denied'; out.denied = open(); state = 'granted';
document.hidden = true; out.hidden = open(); document.hidden = false;
body.map = true; out.map = open(); body.map = false;
on.input(); go(5000); out.typing = open(); go(4000);
busy = true; out.busy = open(); busy = false;
R.item.ev.click(); out.off = open(); out.stored = store['speak-reply']; out.checked = R.item.attr['aria-checked']; R.item.ev.click();
on.storage({ key: 'speak-reply', newValue: '0' }); out.otherTab = open(); on.storage({ key: 'speak-reply', newValue: null });
out.zero = open('0;1.5'); out.bad = open('x');
out.yes = open(); out.twice = R.ask('3;1.5');
console.log(JSON.stringify(out));""", page=True)
        self.assertEqual(got, {**dict.fromkeys(("unknown", "prompt", "denied", "hidden", "map", "typing", "busy", "off", "otherTab", "zero", "bad", "twice"), False),
                               "stored": "0", "checked": "false", "yes": True})

    def test_no_permission_api(self):
        self.assertEqual(self.js("navigator.permissions.query = () => { throw new TypeError('microphone'); }; await ready(); console.log(open());", page=True), False)

    def test_closed_by_hand(self):
        got = self.js("""await ready(); const out = {};
const t = (name, f) => { open(); go(200); const r = f(); out[name] = [R.listening, r ?? null]; R.drop(); };
t('escape', () => key('Escape')); t('typing', () => key('a')); t('shift', () => key('Shift')); t('click', () => press(false)); t('mic', () => press(true));
t('sign', () => body.sign.ev.click()); t('hidden', () => { document.hidden = true; onDoc.visibilitychange(); document.hidden = false; });
out.after = key('Escape');
console.log(JSON.stringify(out));""", page=True)
        self.assertEqual(got, {"escape": [False, True], "typing": [False, False], "shift": [True, False], "click": [False, None], "mic": [True, None],
                               "sign": [False, None], "hidden": [False, None], "after": False})

    def test_microphone_that_never_opens(self):
        got = self.js("await ready(); R.ask('3;1.5'); go(7500); const a = R.listening; go(1000); console.log(JSON.stringify([a, body.sign.hidden, R.listening, log, played]));", page=True)
        self.assertEqual(got, [True, True, False, ["drop"], []])  # not open: no sign, no sound


class Question(unittest.TestCase):
    """reply_to of modules/speak/web.py: what counts as a question."""

    def setUp(self):
        for d in ("modules/speak", "dispatch"):
            sys.path.insert(0, str(ROOT / d))
            self.addCleanup(sys.path.remove, str(ROOT / d))
        try:
            self.web = importlib.import_module("web")
        except ImportError as e:  # Windows: loops_reminder needs fcntl
            self.skipTest(str(e))
        self.values = {"speak_reply_wait": 3, "speak_reply_pause": 1.5}
        self.web.app = types.SimpleNamespace(dispatch=types.SimpleNamespace(settings=types.SimpleNamespace(get=self.values.get)))
        self.addCleanup(setattr, self.web, "app", None)
        self.addCleanup(sys.modules.pop, "web", None)

    def test_kinds_of_the_desk(self):
        asks = {k: bool(self.web.reply_to({"events": [{"kind": k}]}, "Phrase.")) for k in self.web.watch.ORDER}
        self.assertEqual({k for k, v in asks.items() if v}, {"question", "decision"})
        self.assertTrue(self.web.reply_to({"events": [{"kind": "failed"}, {"kind": "question"}]}, "Phrase."))

    def test_sentence_of_the_producer(self):
        for text, want in (("On publie ?", True), ("On publie ? Dis-moi.", True), ("Tu préfères « la rouge ? »", True), ("C'est prêt.", False), ("", False)):
            self.assertEqual(bool(self.web.reply_to({"a": {}}, text)), want, text)

    def test_settings(self):
        for wait, pause, want in ((6, 2, "6;2"), (0.2, 0.1, "1;0.5"), (99, 99, "30;10"), (0, 1, None), (-1, 1, None), ("x", 1, None)):
            self.values.update(speak_reply_wait=wait, speak_reply_pause=pause)
            got = self.web.reply_to({"a": {}}, "Oui ?")
            self.assertEqual(got[0][1] if got else None, want)


if __name__ == "__main__":
    unittest.main()
