"""Decision cards on the page, without a browser: title of a registry item, letter repeated in a label, whole pictures,
"recommended" out of the picture (docs/registry-desk.md). The functions of app.js run in node, when present.
Run: python3 -m unittest tests.test_decision_page"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "static" / "app.css").read_text(encoding="utf-8")
NODE = shutil.which("node")


def fn(name):
    return re.search(rf"^function {name}\(.*?^}}", JS, re.M | re.S).group(0)


def const(name):
    return re.search(rf"^const {name} = .*$", JS, re.M).group(0)


PARSE = "\n".join([const(n) for n in ("OPT_LINE", "REC_MARK", "REC_REF", "REC_TAIL", "REC_LINE", "REC_SENT", "optSplit", "recKey", "ansOf")]
                  + [fn(n) for n in ("splitOptions", "noKey", "optOf", "parseQuestion", "loopOptions")])


def node(body, code=PARSE):
    r = subprocess.run([NODE, "-"], input=code + "\nconst out = [];\n" + body + "\nconsole.log(JSON.stringify(out));",
                       capture_output=True, text=True, encoding="utf-8", timeout=20)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "node missing")
class Labels(unittest.TestCase):
    def loop(self, labels, **k):
        item = {"question": "Which?", "options": [{"label": x} for x in labels], **k}
        return node(f"out.push(loopOptions({json.dumps(item)}).opts.map((o) => [ansOf(o), o.rec]))")[0]

    def test_repeated_letter_removed(self):
        self.assertEqual([a for a, _ in self.loop(["A — Red", "B · Blue", "C : Green", "**D** — Grey"])],
                         ["A — Red", "B — Blue", "C — Green", "D — Grey"])

    def test_normal_labels_untouched(self):
        for x in ("A new look", "A/B test", "A-frame", "A:b", "À — part", "B — Blue", "A", "A —"):
            self.assertEqual(self.loop([x, "Other"])[0][0], "A — " + x)

    def test_recommended_label_written_with_its_letter(self):
        for r in ("B — Blue", "blue", "B", 1):
            self.assertEqual([rec for _, rec in self.loop(["A — Red", "B — Blue"], recommended=r)], [False, True], r)

    def test_worker_question(self):
        got = node("out.push(parseQuestion('Which?\\nA : A — Red — warm\\nB : Blue — cold (recommended)').opts)")[0]
        self.assertEqual(got, [{"key": "A", "label": "Red", "desc": "warm", "rec": False}, {"key": "B", "label": "Blue", "desc": "cold", "rec": True}])

    def test_title_is_the_label(self):
        code = "const i18n = { t: (k) => k }, taskTitle = (t) => t?.title || t?.project || '', loopAge = () => '', loopAgeHtml = loopAge, decOrigin = loopAge, histSteps = () => [], taskLink = loopAge, loopOptions = () => ({ opts: [] });\n"
        got = node("""const l = { id: 'x', project: 'site', task_id: 't' }, t = { t: { id: 't', title: 'Task' } };
out.push(loopCard({ ...l, label: 'Colour' }, {}).title, loopCard({ ...l, label: 'Colour' }, t).title, loopCard(l, t).title, loopCard(l, {}).title);""",
                   code + fn("cardOpts") + "\n" + fn("loopCard"))
        self.assertEqual(got, ["Colour", "Colour", "Task", "site"])

    def test_recommended_outside_the_picture(self):
        code = "const i18n = { t: (k) => k }, inline = String, esc = String, qiBroken = new Set();\n" + "\n".join((const("ansOf"), const("loopImg"), fn("qiRowHtml")))
        html = node("out.push(qiRowHtml({ loop: 'x', opts: [{ key: 'A', label: 'Red', i: 0, img: true, rec: true }] }, '', 'data-pick'))", code)[0]
        self.assertNotIn("q-opt-rec", re.search(r'<button type="button" class="qi-fig".*?</button>', html).group(0))
        self.assertEqual(html.count("q-opt-rec"), 1)


class Pictures(unittest.TestCase):
    def test_never_cropped(self):
        for sel in (".qi-img", ".dv-strip .att-img img", ".dv-strip .vt-img"):
            rule = re.search(rf"^{re.escape(sel)}\{{(.*?)\}}", CSS, re.M).group(1)
            self.assertIn("object-fit:contain", rule, sel)
        self.assertNotIn(".qi-fig .q-opt-rec", CSS)


if __name__ == "__main__":
    unittest.main()
