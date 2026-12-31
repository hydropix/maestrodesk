"""Shape of the code (CONTRIBUTING.md#shape-of-the-code): size of files and functions, who may import whom, names shared
by the page scripts, files cited by the table of docs/architecture.md. Also the tests of check_move.py.

Each rule is a function root -> list of problems: run on the repository, then on a small tree that breaks it.
Standard library only, no git (the suite runs in WSL on a Windows disk).
Alone: python3 tests/test_structure.py
"""
import ast
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import check_move  # noqa: E402

# ---------- tables ----------

FILE_MAX = 800  # lines of a code file
MARGIN = 1.02   # a ceiling = the size when it was written + 2 %
SLACK = 1.05    # a ceiling more than 5 % above the size must be lowered

# Files above FILE_MAX: (ceiling, why it is above). Lower the ceiling when code leaves the file, delete the row at
# FILE_MAX or less. Raising one is allowed: write the reason on the row.
FILES = {
    "bin/maestro": (1081, "one command file, runs before anything is installed; mark of an update in progress; why a service does not run; modules on and off"),
    "deploy.sh": (937, "one script, copied and run alone; parts of core.py: order of the copy, date"),
    "dispatch/core.py": (1655, "to be split into dispatch/<part>.py"),
    "dispatch/events.py": (1620, "one service; not split yet; --check reads the environment of its own unit"),
    "dispatch/quota_routing.py": (849, "end of a cut left unfinished; the survival mode could be a part of its own"),
    "tools/secret-guard/command_guard.py": (1020, "hook copied alone to the PCs"),
    "web/app.py": (1282, "to be split into web/<part>.py; an answer to every error; AnswerPort, used by web/answer_queue.py; tables of the routes"),
    "web/static/app.css": (2352, "one style sheet; not split yet"),
    "web/static/app.js": (2470, "to be split into web/static/<name>.js"),
    "web/static/mindmap-ui.js": (1103, "one window in one closure"),
}

FUNC_LINES, FUNC_BRANCHES = 80, 30
# Python functions above one of the limits: (lines, branches) they may not exceed, same margin. Delete the row once the
# function is under both limits; when it moves to another file, move its row. Raising one: reason in a comment on the row.
FUNCTIONS = {
    "bin/maestro::cmd_doctor": (152, 72),
    "dispatch/decision_card.py::build": (108, 85),
    "dispatch/events.py::unreachable_pass": (85, 30),
    "tools/secret-guard/command_guard.py::Parser.tokenize": (83, 32),
    "voice/backfill.py::suspects": (80, 34),
    "web/session_reset.py::SessionReset.tick": (85, 36),
    "web/boxes.py::Store._apply": (83, 35),
    "web/mindmaps.py::Store._apply": (126, 41),
}

# Who may not import whom: {folder: (modules, files the rule does not apply to)}
IMPORTS = {
    "dispatch": (("core", "server"), ("core.py", "server.py")),  # server.py runs core.py: same thing for a part
    "web": (("app",), ("app.py",)),
}
OWN_PROCESS = "program of its own (service or timer), never loaded by core.py"
IMPORT_EXCEPTIONS = {
    "dispatch/events.py": OWN_PROCESS,
    "dispatch/health_check.py": OWN_PROCESS,
    "dispatch/hygiene.py": OWN_PROCESS,
    "dispatch/metrics_probe.py": OWN_PROCESS,
    "dispatch/quota_probe.py": OWN_PROCESS,
    "dispatch/registry_upkeep.py": "timer; core.py also loads it, so the import is inside task_waiting(), at the call",
}

NOT_PAGE = ("sw.js",)          # service worker: its own scope
NO_TAG = ("app.js", "sw.js")   # app.js is added by layout.js

# ---------- files ----------

SKIP_DIRS = {".git", "tests", "node_modules", "__pycache__", ".venv", "venv"}
CODE = {".py", ".js", ".mjs", ".css", ".html", ".sh", ".ps1", ".cmd", ".bat", ".cs"}


def read(path):
    return path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")


def code_files(root):
    """{path relative to root: text}: the code outside tests/, extensionless scripts (#!) included."""
    out = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for n in sorted(names):
            p = Path(folder) / n
            if p.suffix in CODE or (not p.suffix and p.read_bytes()[:2] == b"#!"):
                out[p.relative_to(root).as_posix()] = read(p)
    return out


def is_python(path, text):
    return path.endswith(".py") or ("." not in path.rsplit("/", 1)[-1] and "python" in text.split("\n", 1)[0])


def n_lines(text):
    return text.count("\n") + (not text.endswith("\n") and text != "")


def ceiling(n):
    return math.ceil(n * MARGIN)


# ---------- rules ----------

def file_sizes(files, table):
    bad = []
    for path, text in files.items():
        n = n_lines(text)
        if path not in table:
            if n > FILE_MAX:
                bad.append(f"{path}: {n} lines, {FILE_MAX} at most. Split it by subject (docs/architecture.md, « Where to "
                           f"change what »); if it cannot be, add a row to FILES in tests/test_structure.py: "
                           f"({ceiling(n)}, \"why\").")
            continue
        top, why = table[path]
        if not why.strip():
            bad.append(f"{path}: its row in FILES has no reason. Write why the file is above {FILE_MAX} lines.")
        if n > top:
            bad.append(f"{path}: {n} lines, ceiling {top}. Put the new code in another file, or move some out; if it must "
                       f"stay here, raise the ceiling in FILES to {ceiling(n)} and write the reason on the row.")
        elif n <= FILE_MAX:
            bad.append(f"{path}: {n} lines, no longer above {FILE_MAX}: delete its row in FILES.")
        elif top > math.ceil(n * SLACK):
            bad.append(f"{path}: {n} lines for a ceiling of {top}: lower it to {ceiling(n)} in FILES.")
    bad += [f"{path}: in FILES but not in the repository: delete or rename its row." for path in table if path not in files]
    return bad


# One branch each: if / elif, for, while, except, case, conditional expression, `for` of a comprehension
BRANCH = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.match_case, ast.IfExp, ast.comprehension)


def functions(tree, prefix=""):
    """(qualified name, lines, branches) of every function, nested ones included (also counted in the outer one)."""
    for node in ast.iter_child_nodes(tree):
        name = prefix
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{prefix}{node.name}."
            if not isinstance(node, ast.ClassDef):
                yield (name[:-1], node.end_lineno - node.lineno + 1,
                       sum(isinstance(x, BRANCH) for x in ast.walk(node)))
        yield from functions(node, name)


def function_sizes(trees, table):
    bad, big = [], set()
    for path, tree in trees.items():
        for name, lines, branches in functions(tree):
            if lines <= FUNC_LINES and branches <= FUNC_BRANCHES:
                continue
            key = f"{path}::{name}"
            big.add(key)
            top = table.get(key)
            if top is None:
                bad.append(f"{key}: {lines} lines and {branches} branches, {FUNC_LINES} and {FUNC_BRANCHES} at most. Take "
                           "steps out of it into functions of their own. Function moved from another file: move its row "
                           "in FUNCTIONS (tests/test_structure.py).")
            elif lines > top[0] or branches > top[1]:
                bad.append(f"{key}: {lines} lines and {branches} branches, its row in FUNCTIONS allows {top[0]} and {top[1]}. "
                           f"Put the addition in another function, or raise the row to "
                           f"({max(FUNC_LINES, ceiling(lines))}, {max(FUNC_BRANCHES, ceiling(branches))}) with the reason in a comment on it.")
    bad += [f"{key}: in FUNCTIONS, but gone from this file or now under both limits: move or delete its row."
            for key in table if key not in big]
    return bad


LOADERS = {"import_module", "__import__", "_engine_module", "_part"}


def imported(tree):
    """(module, line) of every import, inside functions too, and of the calls that load a module by its name."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((a.name, node.lineno) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module, node.lineno
            yield from ((f"{node.module or ''}.{a.name}", node.lineno) for a in node.names
                        if node.module in (None, "dispatch", "web"))
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            f = node.func
            if (getattr(f, "id", None) or getattr(f, "attr", None)) in LOADERS:
                yield str(node.args[0].value), node.lineno


def import_directions(trees, exceptions):
    bad, used = [], set()
    for path, tree in trees.items():
        folder, _, name = path.rpartition("/")
        banned, free = IMPORTS.get(folder, ((), ()))
        if name in free:
            continue
        for mod, line in imported(tree):
            last = mod.removeprefix(folder + ".").lstrip(".")
            if last.split(".")[0] not in banned:
                continue
            used.add(path)
            if not exceptions.get(path, "").strip():
                bad.append(f"{path}:{line}: imports {last}. A part never imports the file it was taken from: receive what it "
                           "needs as arguments, or move the shared code to a part that both import. A program of its own: "
                           "name it in IMPORT_EXCEPTIONS (tests/test_structure.py) with the reason.")
    bad += [f"{path}: in IMPORT_EXCEPTIONS without needing it: delete its row." for path in exceptions if path not in used]
    return bad


# ---------- parts of core.py (docs/architecture.md, « Parts of core.py ») ----------

CORE = "dispatch/core.py"
PART_CALL = re.compile(r'^(?:[A-Za-z_]+ = )?_part\("([A-Za-z0-9_]+)"\)', re.M)  # as in deploy.sh and bin/maestro


def python_names(files):
    """A module of dispatch/ and one of web/ may not share a name: the desk loads both folders in one process."""
    names = {f: {p.rsplit("/", 1)[-1] for p in files if re.fullmatch(f + r"/[^/]+\.py", p)} for f in ("dispatch", "web")}
    return [f"{n}: in dispatch/ and in web/. The desk loads both folders by short name and would get only one: rename one."
            for n in sorted(names["dispatch"] & names["web"])]


def core_parts(files, trees):
    """The calls of _part() are readable by deploy.sh; a part gets the reloaded siblings and loads no part at run time."""
    tree, bad = trees[CORE], []
    calls = [n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_part"]
    if calls != PART_CALL.findall(files[CORE]):
        bad.append(f"{CORE}: a _part() call that deploy.sh does not read. Write _part(\"name\") at the start of a line.")
    deps = next((ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", "") == "SIBLING_DEPS"), {})
    for name in calls:
        path = f"dispatch/{name}.py"
        if path not in trees:
            bad.append(f"{CORE}: _part(\"{name}\"), but {path} does not exist.")
            continue
        top = trees[path].body
        for node in ast.walk(trees[path]):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) else []
            for mod in names:
                if mod in ("settings", *deps) and not (node in top and isinstance(node, ast.Import)
                                                       and not any(a.asname for a in node.names)):
                    bad.append(f"{path}:{node.lineno}: write `import {mod}` at the top of the part: any other form keeps the "
                               "version of the load, or another folder's.")
                elif mod in calls and node not in top:
                    bad.append(f"{path}:{node.lineno}: import the part {mod} at the top: inside a function it could get the "
                               "version of another core.py.")
    return bad


# ---------- JavaScript: names declared at the top level ----------

JS = re.compile(r"""(?P<space>\s+|//[^\n]*|/\*.*?\*/)|(?P<word>[\w$\u0080-\uffff]+)
    |(?P<str>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|(?P<op>=>|\.\.\.|\+\+|--|.)""", re.S | re.X)
JS_REGEX = re.compile(r"/(?:[^/\\\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[a-z]*")
JS_TEMPLATE = re.compile(r"(?:[^`\\$]|\\.|\$(?!\{))*(`|\$\{)", re.S)
BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do", "await", "yield"}
NOT_A_START = {"in", "of", "instanceof"}


def js_tokens(text):
    """[(token, depth of brackets, kind, first on its line)], comments left out, a string or a template as one token
    (plus the code of its ${}). A bracket has the depth of what surrounds it."""
    out, pos, depth, templates, newline = [], 0, 0, [], True

    def add(tok, kind, at):
        nonlocal newline
        out.append((tok, at, kind, newline))
        newline = False

    def template(pos):
        nonlocal depth
        m = JS_TEMPLATE.match(text, pos)
        if not m:
            raise ValueError("template string not closed")
        if m.group(1) == "${":
            templates.append(depth)
            depth += 1
        return m.end()

    while pos < len(text):
        m = JS.match(text, pos)
        kind, tok = m.lastgroup, m.group()
        if kind == "space":
            newline = newline or "\n" in tok
        elif tok == "`":
            add("``", "str", depth)
            pos = template(pos + 1)
            continue
        elif tok == "}" and templates and templates[-1] == depth - 1:
            depth = templates.pop()
            pos = template(pos + 1)
            continue
        elif tok == "/" and (not out or (out[-1][2] == "op" and out[-1][0] not in (")", "]", "}"))
                             or out[-1][0] in BEFORE_REGEX) and JS_REGEX.match(text, pos):
            m = JS_REGEX.match(text, pos)
            add("//", "str", depth)
        elif tok in ("(", "[", "{"):
            add(tok, "op", depth)
            depth += 1
        elif tok in (")", "]", "}"):
            depth -= 1
            add(tok, "op", depth)
        else:
            add(tok, kind, depth)
        pos = m.end()
    if depth or templates:
        raise ValueError("unbalanced brackets")
    return out


def js_pattern(tokens, i, names):
    """Adds the names bound by the pattern that starts at i (name, {…} or […]); index after it."""
    tok, depth = tokens[i][:2]
    if tok not in ("{", "["):
        names.append(tok)
        return i + 1
    i += 1
    while tokens[i][1] > depth:
        if tokens[i][0] in (",", "..."):
            i += 1
            continue
        if tok == "{":  # key: pattern, or the name alone
            j = i
            while tokens[j][1] > depth + 1 or tokens[j][0] not in (":", ",", "=", "}"):
                j += 1
            if tokens[j][0] == ":":
                i = j + 1
        i = js_pattern(tokens, i, names)
        while tokens[i][1] > depth and not (tokens[i][1] == depth + 1 and tokens[i][0] == ","):
            i += 1  # default value
    return i + 1


def js_names(text):
    """Names declared at the top level of a script: const, let, var, function, class."""
    tokens, names, i = js_tokens(text), [], 0

    def starts(i):
        tok, depth, kind, newline = tokens[i]
        if depth or kind != "word" or tok in NOT_A_START:
            return False
        before = tokens[i - 1] if i else (";", 0, "op", True)
        return before[0] in (";", "}") or (newline and (before[2] != "op" or before[0] in (")", "]", "++", "--")))

    while i < len(tokens):
        if not starts(i):
            i += 1
            continue
        if tokens[i][0] == "async" and i + 1 < len(tokens) and tokens[i + 1][0] == "function":
            i += 1
        tok = tokens[i][0]
        if tok in ("function", "class"):
            i += 2 if tokens[i + 1][0] == "*" else 1
            names.append(tokens[i][0])
        elif tok in ("const", "let", "var"):
            i = js_pattern(tokens, i + 1, names)
            while i < len(tokens) and tokens[i][:2] != (";", 0) and not (tokens[i][3] and starts(i)):
                i = js_pattern(tokens, i + 1, names) if tokens[i][:2] == (",", 0) else i + 1
        else:
            i += 1
    return names


def page_scripts(files):
    """{path: text} of the scripts that share the page: web/static/*.js and those of the modules."""
    return {p: t for p, t in files.items() if re.fullmatch(r"(web|modules/[^/]+)/static/[^/]+\.js", p)
            and p.rsplit("/", 1)[-1] not in NOT_PAGE}


def shared_names(files):
    bad, where = [], {}
    for path, text in page_scripts(files).items():
        try:
            names = js_names(text)
        except (ValueError, IndexError) as e:
            bad.append(f"{path}: not read ({e or 'unexpected end'}): a syntax error, or a form js_tokens() of "
                       "tests/test_structure.py does not know.")
            continue
        for name in names:
            where.setdefault(name, []).append(path)
    bad += [f"{name}: declared at the top level more than once ({', '.join(paths)}). The page scripts share one scope: the "
            "page stops, or the last one silently wins. Rename one, or delete the copy left by a move."
            for name, paths in where.items() if len(paths) > 1]
    return bad


def script_tags(files):
    html = files.get("web/static/index.html", "")
    return [f"{path}: no <script src> in web/static/index.html. Add the tag before layout.js: desk_js() "
            "(tests/desk_src.py), read by the tests, only sees the scripts that have one."
            for path in files if re.fullmatch(r"web/static/[^/]+\.js", path) and path.rsplit("/", 1)[-1] not in NO_TAG
            and f'src="/{path.rsplit("/", 1)[-1]}"' not in html]


# ---------- kinds of window (docs/desk-layout.md, « Kinds of window ») ----------

KIND = re.compile(r"^WIN_KINDS\.(\w+) = ", re.M)
KIND_WRITTEN = re.compile(r"\bwins\[[^\]\n]+\] = \{[^\n]*?\btype: '([\w-]+)'")


def window_kinds(files):
    """Every `type` the core writes in the layout is declared once: WIN_KINDS, or CORE_TYPES of app.js (not in the table)."""
    where, bad = {}, []
    core = re.search(r"^const CORE_TYPES = new Set\(\[([^\]]*)\]\)", files.get("web/static/app.js", ""), re.M)
    for name in re.findall(r"'([\w-]+)'", core.group(1) if core else ""):
        where.setdefault(name, []).append("CORE_TYPES in web/static/app.js")
    pages = {p: t for p, t in page_scripts(files).items() if p.startswith("web/")}
    for path, text in pages.items():
        for name in KIND.findall(text):
            where.setdefault(name, []).append(f"WIN_KINDS in {path}")
    bad += [f"{name}: kind of window declared more than once ({', '.join(w)}). Keep one." for name, w in where.items() if len(w) > 1]
    bad += [f"{path}: writes a window of type '{name}' that nothing declares: it would be taken for the window of a module and "
            f"forgotten at the next load. Declare WIN_KINDS.{name} in this file (web/static/desk-ui.js says how)."
            for path, text in pages.items() for name in sorted(set(KIND_WRITTEN.findall(text))) if name not in where]
    return bad


# ---------- docs/architecture.md: "Where to change what" ----------

DOC = "docs/architecture.md"
HEADING = "## Where to change what"


def doc_table(root):
    """Every `file` cited exists and contains the `words` of the third column (searched in the files of the row)."""
    root = Path(root)
    section = read(root / DOC).partition(HEADING + "\n")[2].split("\n## ")[0]
    rows = [[c.strip() for c in s.strip("|").split("|")] for s in section.split("\n") if s.startswith("|")][2:]
    if not rows:
        return [f"{DOC}: section « {HEADING[3:]} » or its table not found."]
    bad = []
    for row in rows:
        cited, words = (re.findall(r"`([^`]+)`", c) for c in (row + ["", ""])[1:3])
        missing = [f for f in cited if not (root / f).is_file()]
        bad += [f"{DOC}, row « {row[0]} »: {f} does not exist. Name the file that holds this now." for f in missing]
        if not cited:
            bad.append(f"{DOC}, row « {row[0]} »: no `file` in the second column.")
        text = "\n".join(read(root / f) for f in cited if f not in missing)
        bad += [f"{DOC}, row « {row[0]} »: `{w}` is not in {', '.join(cited)}. Name the file it moved to, or another word."
                for w in words if not missing and w not in text]
    return bad


# ---------- tests ----------

FILES_NOW = code_files(ROOT)
TREES_NOW = {p: ast.parse(t, p) for p, t in FILES_NOW.items() if is_python(p, t)}


class Structure(unittest.TestCase):
    """The repository follows the rules."""

    def none(self, problems):
        self.assertFalse(problems, "\n\n" + "\n\n".join(problems))

    def test_files(self):
        self.none(file_sizes(FILES_NOW, FILES))

    def test_functions(self):
        self.none(function_sizes(TREES_NOW, FUNCTIONS))

    def test_imports(self):
        self.none(import_directions(TREES_NOW, IMPORT_EXCEPTIONS))

    def test_python_names(self):
        self.none(python_names(FILES_NOW))

    def test_core_parts(self):
        self.none(core_parts(FILES_NOW, TREES_NOW))
        self.assertIn("remote_cmd", PART_CALL.findall(FILES_NOW[CORE]))

    def test_page_names(self):
        self.none(shared_names(FILES_NOW))

    def test_script_tags(self):
        self.none(script_tags(FILES_NOW))

    def test_window_kinds(self):
        self.none(window_kinds(FILES_NOW))
        written = {n for p, t in page_scripts(FILES_NOW).items() for n in KIND_WRITTEN.findall(t)}
        self.assertLessEqual({"jr", "task", "report", "decide", "mbox", "note", "mindmap"}, written)  # the reading is not empty

    def test_doc_table(self):
        self.none(doc_table(ROOT))

    def test_everything_is_read(self):
        """An empty reading would make every rule pass."""
        for path in ("bin/maestro", "deploy.sh", "maestro/.claude/hooks/open-loops.sh", "web/static/app.css"):
            self.assertIn(path, FILES_NOW)
        self.assertIn("bin/maestro", TREES_NOW)
        self.assertFalse([p for p in FILES_NOW if p.startswith("tests/")])
        for path, text in page_scripts(FILES_NOW).items():
            # what starts at column 0 with a declaration is found by the reader of the whole script
            plain = re.findall(r"^(?:async )?(?:function\*?|class|const|let|var) ([\w$]+)", text, re.M)
            self.assertFalse(set(plain) - set(js_names(text)), path)


class Violations(unittest.TestCase):
    """Each rule fails when it is broken, and says what to do."""

    def one(self, problems, *words):
        self.assertEqual(len(problems), 1, problems)
        for w in words:
            self.assertIn(w, problems[0])

    def test_files(self):
        def f(n, table):
            return file_sizes({"a.py": "x\n" * n}, table)
        self.assertEqual(f(800, {}), [])
        self.one(f(801, {}), "801 lines", "Split it")
        self.assertEqual(f(1000, {"a.py": (1020, "why")}), [])
        self.one(f(1021, {"a.py": (1020, "why")}), "ceiling 1020", "raise the ceiling in FILES to 1042")
        self.one(f(1000, {"a.py": (1020, " ")}), "no reason")
        self.one(f(900, {"a.py": (1020, "why")}), "lower it to 918")
        self.one(f(700, {"a.py": (816, "why")}), "delete its row")
        self.one(file_sizes({}, {"a.py": (900, "why")}), "not in the repository")

    def test_files_on_disk(self):
        with tempfile.TemporaryDirectory() as d:
            for name, text in {"bin/tool": "#!/usr/bin/env python3\nx = 1\n", "LICENSE": "text\n", "a.py": "\ufeffx = 1\r\n",
                               "tests/test_a.py": "x = 1\n", ".claude/h.sh": "true\n", "notes.md": "x\n"}.items():
                (Path(d) / name).parent.mkdir(exist_ok=True)
                (Path(d) / name).write_bytes(text.encode("utf-8"))
            files = code_files(d)
        self.assertEqual(sorted(files), [".claude/h.sh", "a.py", "bin/tool"])
        self.assertEqual([p for p in files if is_python(p, files[p])], ["bin/tool", "a.py"][::-1])
        self.assertEqual(files["a.py"], "x = 1\n")

    def test_functions(self):
        def f(body, table):
            return function_sizes({"a.py": ast.parse("class C:\n  def m(self):\n" + body)}, table)
        long, tangled = "    x = 1\n" * 80, "    if x: pass\n" * 31
        self.assertEqual(f("    x = 1\n" * 79, {}), [])
        self.assertEqual(f("    if x: pass\n" * 30, {}), [])
        self.one(f(long, {}), "a.py::C.m: 81 lines", "Take steps out")
        self.one(f(tangled, {}), "31 branches")
        self.assertEqual(f(long, {"a.py::C.m": (83, 30)}), [])
        self.one(f(long, {"a.py::C.m": (80, 30)}), "raise the row to (83, 30)")
        self.one(f(tangled, {"a.py::C.m": (80, 30)}), "raise the row to (80, 32)")
        self.one(f("    pass\n", {"a.py::C.m": (83, 30)}), "move or delete its row")

    def test_imports(self):
        def f(path, code, exceptions=None):
            return import_directions({path: ast.parse(code)}, exceptions or {})
        for code in ("import core", "import json, core as c", "from core import launch", "def f():\n    import core",
                     "import server", "from . import core", "from dispatch.core import x", "from dispatch import core",
                     "importlib.import_module('core')", "_engine_module('core')", "_part('core')"):
            with self.subTest(code):
                self.one(f("dispatch/usage.py", code), "dispatch/usage.py:", "never imports", "IMPORT_EXCEPTIONS")
        self.one(f("web/tasks.py", "from app import state"), "imports app")
        self.assertEqual(f("dispatch/usage.py", "import json, settings, core_extra"), [])
        self.assertEqual(f("dispatch/server.py", "import core"), [])
        self.assertEqual(f("dispatch/a.py", "import core", {"dispatch/a.py": "own process"}), [])
        self.one(f("dispatch/a.py", "import core", {"dispatch/a.py": ""}), "with the reason")
        self.one(f("dispatch/a.py", "import json", {"dispatch/a.py": "own process"}), "delete its row")

    def test_python_names(self):
        self.one(python_names({"dispatch/a.py": "", "web/a.py": "", "web/b.py": ""}), "a.py: in dispatch/", "rename")
        self.assertEqual(python_names({"dispatch/a.py": "", "web/b.py": "", "modules/m/a.py": ""}), [])

    def test_core_parts(self):
        self.assertIn(PART_CALL.pattern, (ROOT / "bin/maestro").read_text(encoding="utf-8"))  # refresh_core()

        def f(call, part="", other=""):
            files = {CORE: f'SIBLING_DEPS = {{"i18n": ("settings",)}}\n{call}\n_part("b")\n', "dispatch/a.py": part,
                     "dispatch/b.py": other}
            return core_parts(files, {p: ast.parse(t) for p, t in files.items()})
        good = "import re, i18n\nimport settings\n"
        self.assertEqual(f('_part("a")', good, "import a\nfrom a import x\n"), [])
        self.assertEqual(f('a = _part("a")  # why', good), [])
        for call in ("_part('a')", 'if 1:\n    _part("a")'):
            self.one(f(call, good), "deploy.sh does not read", "start of a line")
        self.one(f('_part("gone")'), "dispatch/gone.py does not exist")
        for bad in ("from i18n import t", "import settings as st", "def f():\n    import i18n"):
            self.one(f('_part("a")', bad), "dispatch/a.py:", "at the top of the part")
        self.one(f('_part("a")', good, "def f():\n    import a"), "dispatch/b.py:2", "import the part a at the top")

    def test_page_names(self):
        def f(a, b, other="web/static/b.js"):
            return shared_names({"web/static/a.js": a, other: b})
        self.one(f("const x = 1;", "function x() {}"), "x: declared", "web/static/a.js, web/static/b.js", "Rename")
        self.one(f("const x = 1;", "let y, x;", "modules/m/static/b.js"), "modules/m/static/b.js")
        self.assertEqual(f("const x = 1;", "(() => { const x = 1; })();"), [])
        self.assertEqual(f("const x = 1;", "const x = 1;", "web/static/sw.js"), [])
        self.one(f("const x = 1;", "const y = `;"), "web/static/b.js: not read")

    def test_js_names(self):
        for code, names in {
            "const a = 1, b = f(c, d), e = { g, h: 1 };": "a b e",
            "let a, b;\nvar c": "a b c",
            "const { a, b: c, d = f(x, y), ...e } = o, [g, , [h] = []] = p;": "a c d e g h",
            "async function a() { let b; }\nfunction* c() {}\nclass D {}\nfunction e() {}": "a c D e",
            "const a = 1\nconst b = 2\nfunction c() {}": "a b c",
            "const a = x\n  ? function b() {}\n  : class c {};": "a",
            "const a = `\nconst b = 1;\n${f({ c: `let d;` })}\nlet e;`, g = 1;": "a g",
            "/*\nconst a = 1;\n*/\n// let b;\nconst c = '; let d = 1;';": "c",
            "const a = /[/'\"`{]/g, b = x / 2, c = (y) / 3 / z;": "a b c",
            "for (const a of b) { let c; }\nif (d) { const e = 1; }\nlet f;": "f",
            "a.const = 1; b(function c() {}, (d) => { let e; });": "",
        }.items():
            with self.subTest(code):
                self.assertEqual(js_names(code), names.split())

    def test_script_tags(self):
        html = '<script src="/a.js"></script>'
        self.assertEqual(script_tags({"web/static/index.html": html, "web/static/a.js": "", "web/static/app.js": ""}), [])
        self.one(script_tags({"web/static/index.html": html, "web/static/b.js": ""}), "web/static/b.js", "Add the tag")

    def test_window_kinds(self):
        def f(text, core="'gal'"):
            return window_kinds({"web/static/app.js": f"const CORE_TYPES = new Set([{core}]);\n", "web/static/win-a.js": text})
        self.assertEqual(f("WIN_KINDS.a = {\n};\nwins[A_ID] = { type: 'a', w };\nwins['g:' + id] = { min: 1, type: 'gal' };\n"), [])
        self.one(f("wins[id] = { type: 'a', w };\n"), "win-a.js", "type 'a'", "Declare WIN_KINDS.a")
        self.one(f("WIN_KINDS.a = {\n};\n", "'gal', 'a'"), "a: kind of window declared more than once", "CORE_TYPES", "win-a.js")

    def test_doc_table(self):
        def f(rows, heading=HEADING):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "docs").mkdir()
                (Path(d) / "a.py").write_text("def launch(): pass\n", encoding="utf-8")
                (Path(d) / DOC).write_text(f"# A\n\n{heading}\n\n| To change | Open | Look for |\n|---|---|---|\n{rows}\n"
                                           "## Next\n\n| x | `gone.py` | |\n", encoding="utf-8")
                return doc_table(d)
        self.assertEqual(f("| a | `a.py` | `def launch` |\n"), [])
        self.one(f("| a | `a.py`, `b.py` | `def launch` |\n"), "b.py does not exist")
        self.one(f("| a | `a.py` | `def stop` |\n"), "`def stop` is not in a.py")
        self.one(f("| a | somewhere | |\n"), "no `file`")
        self.one(f(""), "not found")
        self.one(f("| a | `a.py` | |\n", "## Other"), "not found")


class CheckMove(unittest.TestCase):
    A = "import os\n\n\ndef one(x):\n    a = x + 1\n    b = a * 2\n    return b\n\n\ndef two(x):\n    return x\n"
    ONE, TWO = A[12:A.index("def two")], A[A.index("def two"):]

    def moved(self, one):
        return check_move.compare({"core.py": self.A}, {"core.py": "import os\n\n\n" + self.TWO, "part.py": one})

    def test_faithful(self):
        self.assertEqual(self.moved(self.ONE), ([], [], []))
        self.assertEqual(self.moved(self.ONE.replace("\n", "\r\n")), ([], [], []))
        self.assertEqual(check_move.compare({"a": self.A}, {"a": "import os\n" + self.TWO + self.ONE}), ([], [], []))

    def test_line_changed(self):
        gone, new, _ = self.moved(self.ONE.replace("a * 2", "a * 3"))
        self.assertEqual((gone, new), ([("core.py", 6, "    b = a * 2")], [("part.py", 3, "    b = a * 3")]))

    def test_line_lost_added_indented(self):
        self.assertEqual(self.moved(self.ONE.replace("    b = a * 2\n", ""))[0], [("core.py", 6, "    b = a * 2")])
        self.assertEqual(self.moved(self.ONE + "x = 1\n")[1][0][2], "x = 1")
        gone, new, _ = self.moved(self.ONE.replace("    return b", "        return b"))
        self.assertEqual((len(gone), len(new)), (1, 1))

    def test_line_twice(self):
        """A line that has a copy elsewhere is still counted, and the right copy is named."""
        old = "def a():\n    x()\n    y()\n\n\ndef b():\n    z()\n    y()\n"
        self.assertEqual(check_move.compare({"a": old}, {"a": old[:-len("    y()\n")]})[0], [("a", 8, "    y()")])

    def test_order(self):
        gone, new, order = self.moved("def one(x):\n    b = a * 2\n    a = x + 1\n    return b\n")
        self.assertEqual((gone, new), ([], []))
        self.assertIn(("core.py", 5, "    a = x + 1", "    b = a * 2"), order)

    def test_command(self):
        """The whole script on a small repository: a new file not yet committed is read; exit codes 0, 1, 2."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)

            def git(*a):
                subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com",
                                "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)

            def run(*a):
                r = subprocess.run([sys.executable, str(root / "tests" / "check_move.py"), *a], capture_output=True)
                return r.returncode, r.stdout.decode("utf-8")
            for sub in ("tests", "dispatch", "web/static"):
                (root / sub).mkdir(parents=True)
            (root / "tests/check_move.py").write_bytes((HERE / "check_move.py").read_bytes())
            (root / "dispatch/core.py").write_text(self.A, encoding="utf-8")
            git("init", "-q")
            git("add", ".")
            git("commit", "-q", "-m", "base")
            (root / "dispatch/core.py").write_text("import os\n\n\n" + self.TWO, encoding="utf-8")
            (root / "dispatch/part.py").write_text(self.ONE, encoding="utf-8")
            self.assertEqual(run("HEAD")[0], 0)
            (root / "dispatch/part.py").write_text(self.ONE.replace("a * 2", "a * 3 # é"), encoding="utf-8")
            code, out = run("HEAD")
            self.assertEqual(code, 1)
            self.assertIn("GONE  dispatch/core.py:6:     b = a * 2", out)
            self.assertIn("NEW   dispatch/part.py:3:     b = a * 3 # é", out)
            git("add", ".")
            git("commit", "-q", "-m", "move")
            self.assertEqual(run("HEAD~1", "HEAD")[0], 1)
            self.assertEqual(run("HEAD", "HEAD")[0], 0)
            self.assertEqual(run("nowhere")[0], 2)
            self.assertEqual(run()[0], 2)


if __name__ == "__main__":
    unittest.main()
