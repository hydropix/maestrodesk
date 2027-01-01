"""Dates, amounts and percentages the desk writes itself, in every language of i18n/ (sheet `lang.*`): the real functions of web/static run in node
with the real catalogues (no browser). French is the reference: it must not change. Skipped without node.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_desk_formats"""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"

JS = """
const TEXTS = %s, i18n = { lang: %s, locale: %s, t: (k, ...a) => { if (!(k in TEXTS)) throw new Error('text ' + k); return TEXTS[k].replace(/\\{(\\d)\\}/g, (_, i) => a[+i]); } };
%s
const at = (day, h) => ({ at: new Date(2027, 0, day, h).getTime() });
console.log(JSON.stringify({
  evening: boxTitle([at(8, 19), at(8, 20)]), morning: boxTitle([at(8, 9)]), night: boxTitle([at(7, 22), at(8, 2)]),
  early: boxTitle([at(8, 3)]), days: boxTitle([at(7, 9), at(9, 10)]),
  usd: [tuUsd(1.2), tuUsd(250)], tokens: [kTok(1234567), kTok(52000)], pc: i18n.t('ui.pourcent', 46),
}));
"""


def piece(name, start, end):
    """The source of one function or constant, taken from the desk's own file."""
    src = (STATIC / name).read_text(encoding="utf-8")
    m = re.search(rf"^{re.escape(start)}.*?{end}", src, re.M | re.S)
    if not m:
        raise AssertionError(f"{start!r} not found in {name}")
    return m.group(0)


@unittest.skipUnless(shutil.which("node"), "node missing")
class Formats(unittest.TestCase):
    def run_js(self, lang, **sheet):
        code = "\n".join((piece("win-boxes.js", "const dayMonth =", r";$"), piece("win-boxes.js", "function boxTitle(", r"^\}"),
                          piece("win-aside.js", "const DECSEP =", r"$"), piece("win-aside.js", "const kTok =", r"$"),
                          piece("win-task.js", "const tuUsd =", r"$")))
        en, texts = (json.loads((ROOT / "i18n" / f"{lg}.json").read_text(encoding="utf-8")) for lg in ("en", lang))
        texts = {**en, **texts, **sheet}
        r = subprocess.run(["node", "-"], input=JS % (json.dumps(texts), json.dumps(lang), json.dumps(texts["lang.locale"]), code),
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_french_unchanged(self):
        self.assertEqual(self.run_js("fr"), {
            "evening": "Soirée du 8", "morning": "Matinée du 8", "night": "Nuit du 7 au 8", "early": "Nuit du 7 au 8",
            "days": "Du 7 au 9", "usd": ["1,20 $", "250 $"], "tokens": ["1,2M", "52k"], "pc": "46 %"})

    def test_english(self):
        self.assertEqual(self.run_js("en"), {
            "evening": "Evening of 8 Jan", "morning": "Morning of 8 Jan", "night": "Night of 7 Jan", "early": "Night of 7 Jan",
            "days": "7 Jan to 9 Jan", "usd": ["$1.20", "$250"], "tokens": ["1.2M", "52k"], "pc": "46%"})

    def test_sheet_of_another_language(self):
        got = self.run_js("en", **{"lang.locale": "de-DE", "lang.box_day": "day", "ui.pourcent": "{0} %", "ui.cout_usd": "{0} $"})
        self.assertEqual((got["evening"], got["usd"], got["tokens"], got["pc"]), ("Evening of 8", ["1,20 $", "250 $"], ["1,2M", "52k"], "46 %"))

    def test_every_language(self):
        for p in sorted((ROOT / "i18n").glob("*.json")):
            got = self.run_js(p.stem)
            self.assertNotRegex(json.dumps(got), r"\{\d\}|NaN|undefined|Invalid", p.stem)

    def test_server_writes_like_the_desk(self):
        """dispatch/i18n.py number, percent, usd: same form as the page."""
        for p in sorted((ROOT / "i18n").glob("*.json")):
            out = subprocess.run([sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import i18n; "
                                  "print(json.dumps([i18n.usd(1.2), i18n.percent(46)]))", str(ROOT / "dispatch")], capture_output=True, text=True,
                                 env={**os.environ, "MAESTRO_LANG": p.stem}, timeout=60)
            got = self.run_js(p.stem)
            self.assertEqual(json.loads(out.stdout), [got["usd"][0], got["pc"]], p.stem)


if __name__ == "__main__":
    unittest.main()
