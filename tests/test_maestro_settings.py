"""Maestro permissions (maestro/.claude/settings.json): the files that maestro/CLAUDE.md has it write are
allowed, the files of ~/.dispatch that are protected stay so. Run: python3 -m unittest discover tests
Model of Claude Code's `Edit(...)` rules (gitignore syntax):
- `*` = one segment without `/`, `**` = anything; a rule that targets a folder targets everything it contains;
- trap of 2026-12-06: a `deny` rule with a segment that is **entirely** a wildcard (`<folder>/*`,
  `<folder>/*/**`) forbids the folder itself -> "File is in a directory that is denied" on everything it
  contains, even allowed by `allow` (`files/*/**` blocked files/dictee-corrections.json, `~/.dispatch/*`
  all of ~/.dispatch). A prefix (`files/0*/**`) or a suffix (`*.json`) does not trigger this block.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "maestro" / ".claude" / "settings.json"
from tests.producer_prompt import HAS_INSTANCE, SKIP_REASON, producer_text  # noqa: E402  (Producer prompt)

# Written by Maestro according to its prompt (prompts/producer.md + instance)
MUST_WRITE = [
    "~/.dispatch/files/dictee-corrections.json",
    "~/.dispatch/files/dictee-corrections.json.bak",
    "~/maestro/open-loops.json",
    "~/maestro/frictions.md",
    "~/maestro/handoff.md",
    "~/.claude/projects/-home-maestro-maestro/memory/MEMORY.md",
    "~/.claude/projects/-home-maestro-maestro/memory/alice.md",
    "~/.claude/projects/-home-maestro-maestro/memory/archive/pc-2026.md",
    "~/.claude/projects/-home-maestro-maestro/memory/.last-consolidation",
]
# Written by dispatch, the probes, the desk, the observer: never by Maestro
PROTECTED = [
    "~/.dispatch/config.json",
    "~/.dispatch/health.json",
    "~/.dispatch/quota.json",
    "~/.dispatch/metrics.json",
    "~/.dispatch/hygiene.json",
    "~/.dispatch/loops-reminder.json",
    "~/.dispatch/events/state.json",
    "~/.dispatch/events/send.lock",
    "~/.dispatch/outputs/1206-232936-aeb2/rapport.pdf",
    "~/.dispatch/push/vapid.pem",
    "~/.dispatch/push/subscriptions.json",
    "~/.dispatch/tasks/1206-232936-aeb2/meta.json",
    "~/.dispatch/tasks/1206-232936-aeb2/exit",
    "~/.dispatch/uploads/2026-12-06/capture.png",
    "~/.dispatch/web/state.json",
    "~/.dispatch/files/1206-232936-aeb2/capture.png",
    "~/.dispatch/files/0101-080000-abcd/a.txt",
    "~/.dispatch/files/dictee-stats.json",
    "~/.dispatch/files/dictee-refus.json",       # Director's deletions: only the desk and corrections.py write it
    "~/.dispatch/files/dictee-candidats.json",   # corrections.py --propose
    "~/.dispatch/files/session-reset.json",
]


def rules(kind, tool="Edit"):
    perms = json.loads(SETTINGS.read_text(encoding="utf-8"))["permissions"]
    return [m.group(1) for r in perms.get(kind, []) if (m := re.fullmatch(rf"{tool}\((.+)\)", r))]


def glob_rx(pattern):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("/**", i) and i + 3 == len(pattern):
            out += "/.+"  # everything the folder contains
            i += 3
        elif pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out)


def ancestors(path):
    parts = path.split("/")
    return ["/".join(parts[:n]) for n in range(1, len(parts))]


def denied_by(rule, path):
    """Does the deny rule forbid writing `path`?"""
    rx = glob_rx(rule)
    if rx.fullmatch(path) or any(rx.fullmatch(a) for a in ancestors(path)):
        return True
    # trap: entirely wildcard segment right under a folder -> that whole folder is refused
    segs = rule.split("/")
    for n, seg in enumerate(segs):
        if seg in ("*", "**") and n > 0:
            folder = "/".join(segs[:n])
            if "*" not in folder and (path.startswith(folder + "/")):
                return True
            break
        if "*" in seg:
            break
    return False


def allowed_by(rule, path):
    return glob_rx(rule).fullmatch(path) is not None


def verdict(path, deny=None, allow=None):
    deny = rules("deny") if deny is None else deny
    allow = rules("allow") if allow is None else allow
    blockers = [r for r in deny if denied_by(r, path)]
    if blockers:
        return "deny", blockers
    return ("allow", []) if any(allowed_by(r, path) for r in allow) else ("ask", [])


class Model(unittest.TestCase):
    """The model reproduces the two real blocks of 2026-12-06."""

    def test_pitfall_files_star(self):
        self.assertTrue(denied_by("~/.dispatch/files/*/**", "~/.dispatch/files/dictee-corrections.json"))

    def test_pitfall_dispatch_star(self):
        self.assertTrue(denied_by("~/.dispatch/*", "~/.dispatch/files/dictee-corrections.json"))

    def test_prefix_and_suffix_ok(self):
        self.assertFalse(denied_by("~/.dispatch/files/1*/**", "~/.dispatch/files/dictee-corrections.json"))
        self.assertFalse(denied_by("~/.dispatch/*.json", "~/.dispatch/files/dictee-corrections.json"))
        self.assertTrue(denied_by("~/.dispatch/*.json", "~/.dispatch/config.json"))
        self.assertTrue(denied_by("~/.dispatch/tasks/**", "~/.dispatch/tasks/x/meta.json"))


class Settings(unittest.TestCase):
    def test_must_write_allowed(self):
        for p in MUST_WRITE:
            with self.subTest(p):
                v, why = verdict(p)
                self.assertEqual(v, "allow", f"{p} : {v} {why}")

    def test_protected_denied(self):
        for p in PROTECTED:
            with self.subTest(p):
                self.assertEqual(verdict(p)[0], "deny", p)

    def test_no_whole_folder_wildcard_deny(self):
        for r in rules("deny"):
            with self.subTest(r):
                segs = r.split("/")
                # only entire wildcard allowed: final `**` under a segment that names something (`tasks/**`,
                # `files/0*/**`)
                bad = [n for n, s in enumerate(segs) if n > 0 and s in ("*", "**")
                       and not (s == "**" and n == len(segs) - 1 and segs[n - 1] not in ("*", "**"))]
                self.assertFalse(bad, f"{r} : segment entièrement joker, bloque tout le dossier")

    def test_no_ssh(self):
        perms = json.loads(SETTINGS.read_text(encoding="utf-8"))["permissions"]
        self.assertIn("Bash(ssh:*)", perms["deny"])
        self.assertIn("Bash(scp:*)", perms["deny"])

    @unittest.skipUnless(HAS_INSTANCE, SKIP_REASON)
    def test_claude_md_files_listed(self):
        """The files that CLAUDE.md names as written by Maestro are covered by this test."""
        text = producer_text()
        for name in ("dictee-corrections.json", "open-loops.json", "frictions.md", "handoff.md", "memory/"):
            with self.subTest(name):
                self.assertIn(name, text)
                self.assertTrue(any(name.rstrip("/") in p for p in MUST_WRITE))


if __name__ == "__main__":
    unittest.main()
