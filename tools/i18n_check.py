#!/usr/bin/env python3
"""Checks the language files `i18n/<lang>.json` (docs/i18n.md#adding-a-language) and refuses texts put back in the code.

    python3 tools/i18n_check.py                 result, and the share of each language that is translated
    python3 tools/i18n_check.py --missing de    texts left to translate, with their English

French and English are complete: a text missing in one of them is an error. Another language may be partial (English fills
the gaps). In every file a key that does not exist, a parameter that does not exist or is forgotten, a key written twice and
an empty text are errors. Exit code 1 when there is one. Standard library, any system; played by tests/test_i18n_catalogues.py.
"""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPLETE = ("fr", "en")
CODE = re.compile(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*")
LOCALE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
PARAM = re.compile(r"\{(\w+)\}")  # {0}, {user}
PERSONA = {"user", "assistant", "USER", "ASSISTANT"}  # filled everywhere
BOX_DAYS = ("day", "day month")


def read(path):
    """({key: text}, [errors])."""
    errors = []

    def pairs(items):
        d = {}
        for k, v in items:
            if k in d:
                errors.append(f"{path.name}: {k} written twice")
            d[k] = v
        return d
    try:
        d = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=pairs)
    except (OSError, ValueError) as e:
        return {}, [f"{path.name}: {e}"]
    if not isinstance(d, dict):
        return {}, [f"{path.name}: an object {{key: text}} is expected"]
    bad = [k for k, v in d.items() if not isinstance(v, str) or not v.strip()]
    return {k: v for k, v in d.items() if k not in bad}, errors + [f"{path.name}: {k}: empty, or not a text" for k in bad]


def params(text):
    return set(PARAM.findall(text))


def sheet_errors(name, d):
    """Errors in the sheet of the language (`lang.*`)."""
    out = []
    if "lang.locale" in d and not LOCALE.fullmatch(d["lang.locale"]):
        out.append(f"{name}: lang.locale: {d['lang.locale']!r} is not a locale, like fr-FR")
    if d.get("lang.box_day", "day") not in BOX_DAYS:
        out.append(f"{name}: lang.box_day: one of {', '.join(map(repr, BOX_DAYS))}")
    for k in (k for k in d if k.startswith("lang.rec_")):
        try:
            if re.compile(d[k]).groups or re.search(r"\(\?(?:P|[a-zA-Z]+[:)])", d[k]):
                out.append(f"{name}: {k}: no group nor flag, write (?:…)")
        except re.error as e:
            out.append(f"{name}: {k}: {e}")
    return out


def check(folder=ROOT / "i18n"):
    """(errors, {language: [missing keys]}, number of texts)."""
    files = {p.stem: p for p in sorted(Path(folder).glob("*.json"))}
    texts, errors = {}, [f"{lg}.json: absent" for lg in COMPLETE if lg not in files]
    for lg, p in files.items():
        texts[lg], found = read(p)
        errors += found + sheet_errors(p.name, texts[lg])
        if not CODE.fullmatch(lg):
            errors.append(f"{p.name}: name it after the code of the language, in lower case: de.json, pt-br.json")
    known = dict.fromkeys(k for lg in COMPLETE for k in texts.get(lg, {}))
    fr, en = (texts.get(lg, {}) for lg in COMPLETE)
    missing = {}
    for lg, d in texts.items():
        name = files[lg].name
        missing[lg] = [k for k in known if k not in d]
        if lg in COMPLETE:
            errors += [f"{name}: {k}: missing" for k in missing[lg]]
        for k, v in d.items():
            if k not in known:
                errors.append(f"{name}: {k}: unknown key")
                continue
            if k.startswith("lang.rec_"):  # regular expressions
                continue
            # The code gives what the French asks for, which may be more than the English needs (agreements)
            wrong, gone = params(v) - params(fr.get(k, v)) - PERSONA, params(en.get(k, "")) - params(v) - PERSONA
            errors += [f"{name}: {k}: unknown parameter {{{x}}}" for x in sorted(wrong)]
            errors += [f"{name}: {k}: parameter {{{x}}} forgotten" for x in sorted(gone)]
    return errors, missing, len(known)


JS_TABLE = re.compile(r"""(?:^|[{,(])\s*['"]?(fr|en)['"]?\s*:\s*[{\['"`]""", re.M)
LANG_TEST = re.compile(r"""\blang(?:\(\))?\s*(?:[!=]==?|in)\s*[(\[]?\s*['"](?:fr|en)['"]""")


def python_tables(source):
    """Lines of the dictionaries {"fr": texts, "en": texts}."""
    return [n.lineno for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Dict) for k, v in zip(n.keys, n.values)
            if isinstance(k, ast.Constant) and k.value in COMPLETE and isinstance(v, (ast.Dict, ast.List, ast.Constant, ast.JoinedStr))]


def texts_in_code(root=ROOT):
    """Tables of texts by language in the modules, and code of the engine that asks whether the language is this one or that one."""
    root, out = Path(root), []
    for p in sorted(root.glob("modules/*/*.py")) + sorted(root.glob("modules/*/static/*.js")) + sorted(root.glob("modules/*/*.js")):
        src = p.read_text(encoding="utf-8")
        rows = python_tables(src) if p.suffix == ".py" else [src.count("\n", 0, m.start(1)) + 1 for m in JS_TABLE.finditer(src)]
        out += [f"{p.relative_to(root).as_posix()}:{n}: table of texts by language: put them in i18n/<lang>.json" for n in sorted(set(rows))]
    for pattern in ("dispatch/*.py", "web/*.py", "web/static/*.js", "modules/*/*.py", "modules/*/static/*.js"):
        for p in sorted(root.glob(pattern)):
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if LANG_TEST.search(line):
                    out.append(f"{p.relative_to(root).as_posix()}:{n}: asks which language it is: put the difference in the sheet (lang.*)")
    return out


def main(args):
    sys.stdout.reconfigure(encoding="utf-8")
    errors, missing, total = check()
    if args[:1] == ["--missing"] and len(args) == 2:
        if args[1] not in missing:
            print(f"no i18n/{args[1]}.json")
            return 1
        en = read(ROOT / "i18n" / "en.json")[0]
        for k in missing[args[1]]:
            print(f" {json.dumps(k)}: {json.dumps(en.get(k, ''), ensure_ascii=False)},")
        return 0
    if args:
        print(__doc__)
        return 2
    errors += texts_in_code()
    for lg, keys in missing.items():
        done = total - len(keys)
        print(f"{lg}: {done} of {total} texts ({100 * done // total if total else 0}%)" + (f", {len(keys)} missing: --missing {lg}" if keys else ""))
    print("\n".join(errors) if errors else "OK")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
