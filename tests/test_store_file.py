"""Files of the small stores of the desk (web/store_file.py): answered.json, todo.json, postits.json, mindmaps.json, boxes.json.
What each does with a file absent, invalid or unreadable, a write cut short and several folders, and the bytes it writes: an older
version of the desk must be able to read them (rollback). Written against the stores as they were before they shared any code.
No server. Run: python3 tests/test_store_file.py"""
import contextlib
import inspect
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (texts of the errors)
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "web"), str(ROOT / "dispatch")]
import answered  # noqa: E402
import boxes  # noqa: E402
import mindmaps  # noqa: E402
import postits  # noqa: E402
import todo  # noqa: E402

SIG = "0123456789abcdef"
STEPS = ["un", "deux"]
NOTE = {"id": "n0000000a", "title": "é", "body": "x", "by": "director", "at": 1, "mt": 1, "mby": "director"}
MAP = {"id": "m0000000a", "rootId": "r", "nodes": {"r": {"id": "r", "parentId": None, "children": [], "text": "é", "at": 1, "mt": 1}},
       "by": "director", "mby": "director", "at": 1, "mt": 1, "pmt": 1, "pending": []}
BOX = {"id": "b1", "name": "é", "items": []}


class Killed(BaseException):
    """The desk dies here: no `except Exception` runs."""


def every(table):
    """The test, once per store of the table, each time in new folders; its arguments are columns of the table."""
    def wrap(test):
        wanted = list(inspect.signature(test).parameters)[1:]

        def run(self):
            for name, row in table.items():
                with self.subTest(name):
                    self.setUp()
                    row = {"name": name, **row}
                    test(self, *(row[k] for k in wanted))
        return run
    return wrap


class Files(unittest.TestCase):
    """Two folders, as ~/.dispatch/web and its fallback ~/.dispatch/files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="stores-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.err = io.StringIO()  # what the journal of the service receives
        quiet = contextlib.redirect_stderr(self.err)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def paths(self, name):
        return [self.tmp / "web" / name, self.tmp / "files" / name]

    def put(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else (data if isinstance(data, str) else json.dumps(data)).encode())

    def left(self):
        return sorted(p.relative_to(self.tmp).as_posix() for p in self.tmp.rglob("*") if p.is_file())

    def closed(self, folder):
        """A file where the folder should be: nothing can be read nor written there, whoever runs the test."""
        (self.tmp / folder).write_text("not a folder")

    def text(self, path):
        return path.read_bytes().decode("utf-8")


def answered_store(paths):
    return answered.Store(paths, clock=lambda: 2.0)


def todo_store(paths):
    return todo.Store(paths, clock=lambda: 2.0)


# One change of each store, and what its file holds afterwards
SMALL = {
    "answered.json": {
        "error": answered.AnsweredError, "store": answered_store, "change": lambda s: s.mark("l:new", SIG),
        "old": {"l:old": {"at": 1000.0, "sig": SIG}},
        "items": '{"l:old": {"at": 1000.0, "sig": "0123456789abcdef"}, "l:new": {"at": 2000.0, "sig": "0123456789abcdef"}}'},
    "todo.json": {
        "error": todo.TodoError, "store": todo_store, "change": lambda s: s.tick("new", 1, True, STEPS),
        "old": {"old": {"sig": SIG, "done": [0], "at": 1}},
        "items": '{"old": {"sig": "0123456789abcdef", "done": [0], "at": 1}, "new": {"sig": "%s", "done": [1], "at": 2000.0}}'
                 % todo.steps_sig(STEPS)},
}
VERSIONED = {
    "postits.json": {
        "error": postits.PostitError, "store": lambda p: postits.Store(p, clock=lambda: 5), "field": "notes", "entry": NOTE,
        "change": lambda s: s.change([{"op": "del", "id": NOTE["id"]}]),
        "text": "post-its non enregistrés ({}: {err}; {}: {err})"},
    "mindmaps.json": {
        "error": mindmaps.MindmapError, "store": lambda p: mindmaps.Store(p, clock=lambda: 5), "field": "maps", "entry": MAP,
        "change": lambda s: s.change([{"op": "del", "id": MAP["id"]}]),
        "text": "cartes mentales non enregistrées ({}: {err}; {}: {err})"},
    "boxes.json": {
        "error": boxes.BoxError, "store": boxes.Store, "field": "boxes", "entry": BOX,
        "change": lambda s: s.change([{"op": "new", "id": "b2", "name": "n"}]),
        "text": "boîtes non enregistrées ({} : {err} ; {} : {err})"},
}


class Small(Files):
    """answered.json and todo.json: the first file that can be read wins, nothing is set aside."""

    @every(SMALL)
    def test_absent(self, name, store):
        self.assertEqual(store(self.paths(name))._load(), {})
        self.assertEqual(self.left(), [], "reading creates nothing")

    @every(SMALL)
    def test_bytes_written_in_the_first_folder(self, name, store, change, old, items):
        web, files = self.paths(name)
        self.put(web, {"version": 1, "items": old})
        self.put(files, "kept as it is")
        change(store([web, files]))
        self.assertEqual(self.text(web), '{"version": 1, "items": %s}' % items)
        self.assertEqual((self.text(files), self.left()), ("kept as it is", [f"files/{name}", f"web/{name}"]))

    @every(SMALL)
    def test_first_valid_file_wins(self, name, store, old):
        web, files = self.paths(name)
        self.put(files, {"version": 1, "items": old})
        for bad in ("", "{cut", "[]", "3", "{}", '{"items": []}', b"\xff\xfe"):
            self.put(web, bad)
            self.assertEqual(store([web, files])._load(), old, bad)
        self.put(web, {"items": {}})
        self.assertEqual(store([web, files])._load(), {}, "valid and empty: it wins")
        self.assertEqual(self.left(), [f"files/{name}", f"web/{name}"], "nothing set aside")

    @every(SMALL)
    def test_invalid_entries_left_out(self, name, store, old):
        web = self.paths(name)[0]
        key = next(iter(old))
        self.put(web, {"items": {**old, "bad key !": old[key], key + "2": 3, key + "3": {**old[key], "sig": "?"},
                                 key + "4": {"sig": SIG}}})
        self.assertEqual(store([web])._load(), old)

    @every(SMALL)
    def test_fallback_folder(self, name, store, change):
        self.closed("web")
        change(store(self.paths(name)))
        self.assertEqual(self.left(), [f"files/{name}", "web"])
        self.assertEqual(len(store(self.paths(name))._load()), 1)

    @every(SMALL)
    def test_nowhere_to_write(self, name, error, store, change, old):
        web, files = self.paths(name)
        self.put(web, {"items": old})
        s = store([web, files])
        s._load()
        with mock.patch.object(Path, "write_text", side_effect=OSError(28, "No space left on device")), \
                self.assertRaises(error) as e:
            change(s)
        self.assertEqual((e.exception.code, str(e.exception)),
                         (503, f"{name}: {web}: [Errno 28] No space left on device; {files}: [Errno 28] No space left on device"))
        self.assertEqual(s._load(), old, "back to what the file holds")
        with self.assertRaises(error) as e:
            change(store([]))
        self.assertEqual(str(e.exception), f"{name}: ")

    @every(SMALL)
    def test_write_cut_short(self, name, store, change, old):
        check_cut(self, name, store, change, {"version": 1, "items": old}, lambda s, old=old: self.assertEqual(s._load(), old))


def check_cut(self, name, store, change, before, same):
    """Killed between the temporary file and the rename: the file of before is intact, and the next write goes through.
    Rename refused: no temporary file left, the other folder is used."""
    web, files = self.paths(name)
    tmp = f"web/{name}.{os.getpid()}.tmp"
    self.put(web, before)
    raw = web.read_bytes()
    with mock.patch.object(Path, "replace", side_effect=Killed), self.assertRaises(Killed):
        change(store([web, files]))
    self.assertEqual((web.read_bytes(), self.left()), (raw, [f"web/{name}", tmp]))
    same(store([web, files]))
    change(store([web, files]))
    self.assertEqual(self.left(), [f"web/{name}"])
    self.assertNotEqual(web.read_bytes(), raw)

    self.put(web, before)
    real = Path.replace

    def refused(path, target):
        if path.parent == web.parent:
            raise OSError(5, "Input/output error")
        return real(path, target)
    with mock.patch.object(Path, "replace", refused):
        change(store([web, files]))
    self.assertEqual((web.read_bytes(), self.left()), (raw, [f"files/{name}", f"web/{name}"]))


class Versioned(Files):
    """postits.json, mindmaps.json and boxes.json: the highest `rev` wins, an invalid file is set aside."""

    @staticmethod
    def file(field, entry, rev, at=None):
        return {"version": 1, "rev": rev, "at": at or 30, field: [entry], "dead": ["x", 3]}

    @every(VERSIONED)
    def test_absent(self, name, store, field):
        s = store(self.paths(name))
        self.assertEqual(s._load(), {"rev": 0, "at": None, field: [], "dead": []})
        self.assertEqual((self.left(), s.doubt), ([], None))

    @every(VERSIONED)
    def test_highest_rev_wins(self, name, store, field, entry):
        web, files = self.paths(name)
        self.put(web, self.file(field, entry, 3))
        for rev, won in ((2, 30), (3, 30), (4, 99)):  # the same rev: the first folder
            self.put(files, self.file(field, entry, rev, at=99))
            d = store([web, files])._load()
            self.assertEqual((d["at"], d["dead"], d[field]), (won, ["x"], [entry]))
        self.put(web, {field: [entry, 3, {"id": "?"}]})  # no rev, no dead
        self.assertEqual(store([web])._load(), {"rev": 0, "at": None, field: [entry], "dead": []})

    @every(VERSIONED)
    def test_bytes_written_in_the_first_folder(self, name, store, field, entry, change):
        gone = {"postits.json": '{"version":1,"rev":4,"at":5,"notes":[{"id":"n0000000a","title":"é","body":"x","by":"director",'
                                '"at":1,"mt":1,"mby":"director","gone":5}],"dead":["x"]}',
                "mindmaps.json": '{"version":1,"rev":4,"at":5,"maps":[{"id":"m0000000a","rootId":"r","nodes":{"r":{"id":"r",'
                                 '"parentId":null,"children":[],"text":"é","at":1,"mt":1}},"by":"director","mby":"director",'
                                 '"at":1,"mt":1,"pmt":1,"pending":[],"gone":5}],"dead":["x"]}'}
        web, files = self.paths(name)
        self.put(web, self.file(field, entry, 3))
        self.put(files, self.file(field, entry, 2))
        old = files.read_bytes()
        change(store([web, files]))
        if name in gone:
            self.assertEqual(self.text(web), gone[name])
        else:
            self.assertRegex(self.text(web), r'^\{"version":1,"rev":4,"at":"[^"]+","boxes":\[\{"id":"b1","name":"é","items":\[\]\},'
                                             r'\{"id":"b2","name":"n",[^ ]*\}\],"dead":\["x"\]\}$')
        self.assertEqual((files.read_bytes(), self.left()), (old, [f"files/{name}", f"web/{name}"]))

    @every(VERSIONED)
    def test_invalid_file_set_aside(self, name, store, field, entry, change):
        web, files = self.paths(name)
        self.put(files, self.file(field, entry, 3))
        for i, bad in enumerate(("", "{coupé", "[]", '{"%s": {}}' % field)):
            self.put(web, bad)
            with mock.patch("time.strftime", lambda f, *a, i=i: f"date{i}"):
                s = store([web, files])
                self.assertEqual(s._load()["rev"], 3)
            aside = web.with_name(f"{name}.illisible-date{i}")
            self.assertEqual(aside.read_bytes(), bad.encode())
            self.assertEqual(s.doubt, f"{web} invalide, copie gardée : {aside}")
            self.assertEqual(web.read_bytes(), bad.encode(), "the file itself waits for the next write")
        change(s)
        self.assertEqual(json.loads(self.text(web))["rev"], 4)

    @every(VERSIONED)
    def test_set_aside_impossible(self, name, store):
        web = self.paths(name)[0]
        self.put(web, "{")
        with mock.patch.object(Path, "write_bytes", side_effect=OSError(28, "No space left on device")):
            s = store([web])
            s._load()
        self.assertEqual(s.doubt, f"{web} invalide, copie gardée : impossible (No space left on device)")
        self.assertIn(s.doubt, self.err.getvalue())

    @every(VERSIONED)
    def test_not_set_aside_at_load_moved_at_the_write(self, name, store, field, entry):
        """No copy could be made: the file itself is renamed before the write that would replace it."""
        web = self.paths(name)[0]
        bad = json.dumps(self.file(field, entry, 3)).encode() + b"\xff"
        new = {"postits.json": {"op": "new", "title": "n"}, "mindmaps.json": {"op": "new", "title": "n"},
               "boxes.json": {"op": "new", "id": "b2", "name": "n"}}[name]
        for method in ("write_bytes", "read_bytes"):  # disk full; file that cannot be read
            self.put(web, bad)
            s = store([web])
            with mock.patch.object(Path, method, side_effect=OSError(5, "Input/output error")):
                s._load()
            self.assertEqual(self.left(), [f"web/{name}"])
            with mock.patch("time.strftime", lambda *a, m=method: m):
                s.change([new])
                s.change([{**new, "id": "b3"}])
            aside = web.with_name(f"{name}.illisible-{method}")
            self.assertEqual(aside.read_bytes(), bad)
            self.assertIn(str(aside), self.err.getvalue())
            self.assertEqual(json.loads(self.text(web))["rev"], 2)
            self.assertEqual(self.left(), [f"web/{name}", f"web/{aside.name}"])
            aside.unlink()

    @every(VERSIONED)
    def test_not_text(self, name, store, field, entry):
        """Bytes that are not UTF-8: set aside as they are and reported, never taken for an empty file then written over."""
        web, files = self.paths(name)
        bad = json.dumps(self.file(field, entry, 3)).encode() + b"\xff\xfe"
        self.put(web, bad)
        new = {"postits.json": {"op": "new", "title": "n"}, "mindmaps.json": {"op": "new", "title": "n"},
               "boxes.json": {"op": "new", "id": "b2", "name": "n"}}[name]
        with mock.patch("time.strftime", lambda *a: "date"):
            s = store([web, files])
            self.assertEqual((s.rev(), s.get()[field]), (0, []))
            s.change([new])
        aside = web.with_name(f"{name}.illisible-date")
        self.assertEqual(aside.read_bytes(), bad)
        self.assertEqual(s.doubt, f"{web} invalide, copie gardée : {aside}")
        self.assertEqual(self.err.getvalue().count(s.doubt), 1, "in the journal, once")
        self.assertEqual(len(json.loads(self.text(web))[field]), 1)
        self.put(web, bad)
        self.put(files, self.file(field, entry, 3))
        self.assertEqual(store([web, files])._load()["rev"], 3, "the other copy")

    @every(VERSIONED)
    def test_unreadable_file(self, name, store, field, entry):
        """A file that cannot be read (here a folder): the other copy is used, and it is reported."""
        web, files = self.paths(name)
        self.put(files, self.file(field, entry, 3))
        web.mkdir(parents=True)
        s = store([web, files])
        self.assertEqual(s._load()["rev"], 3)
        self.assertEqual(s.doubt, f"{web} illisible (Is a directory)")
        self.assertIn(s.doubt, self.err.getvalue())
        self.assertEqual(self.left(), [f"files/{name}"], "nothing set aside")

    @every(VERSIONED)
    def test_rev_that_is_not_a_number(self, name, store, field, entry, change):
        """Counts as 0: the content is shown and can be changed. The file is set aside: another copy may win over it."""
        web, files = self.paths(name)
        for i, rev in enumerate(("abc", [3], float("inf"), float("nan"))):
            self.put(web, self.file(field, entry, rev))
            raw = web.read_bytes()
            with mock.patch("time.strftime", lambda *a, i=i: f"date{i}"):
                s = store([web, files])
                s.get()
                self.assertEqual((s.rev(), s._load()[field]), (0, [entry]), rev)
                change(s)
            self.assertEqual(json.loads(self.text(web))["rev"], 1)
            aside = web.with_name(f"{name}.illisible-date{i}")
            self.assertEqual(aside.read_bytes(), raw)
            self.assertIn(str(aside), self.err.getvalue())
        self.put(web, self.file(field, entry, "abc"))
        raw = web.read_bytes()
        self.put(files, self.file(field, entry, 3))
        with mock.patch("time.strftime", lambda *a: "last"):
            change(store([web, files]))
        self.assertEqual(json.loads(self.text(web))["rev"], 4)
        self.assertEqual(web.with_name(f"{name}.illisible-last").read_bytes(), raw)

    @every(VERSIONED)
    def test_fallback_folder(self, name, store, field, entry, change):
        self.closed("web")
        web, files = self.paths(name)
        self.put(files, self.file(field, entry, 3))
        change(store([web, files]))
        self.assertEqual(json.loads(self.text(files))["rev"], 4)
        self.assertEqual(self.left(), [f"files/{name}", "web"])

    @every(VERSIONED)
    def test_nowhere_to_write(self, name, error, store, field, entry, change, text):
        web, files = self.paths(name)
        self.put(web, self.file(field, entry, 3))
        s = store([web, files])
        before = json.dumps(s._load())
        with mock.patch.object(Path, "write_text", side_effect=OSError(28, "No space left on device")), \
                self.assertRaises(error) as e:
            change(s)
        self.assertEqual((e.exception.code, str(e.exception)),
                         (503, text.format(web.parent, files.parent, err="No space left on device")))
        self.assertEqual(json.dumps(s._load()), before, "back to what the file holds")

    @every(VERSIONED)
    def test_write_cut_short(self, name, store, field, entry, change):
        check_cut(self, name, store, change, self.file(field, entry, 3),
                  lambda s, field=field, entry=entry: self.assertEqual((s._load()["rev"], s._load()[field]), (3, [entry])))


if __name__ == "__main__":
    unittest.main()
