"""Decision cards of the desk (docs/decision-card.md): brings to dispatch/decision_card.py the options of the questions still
waiting, the files of the reports and what is known of them on this host. Nothing is copied from a PC here (/api/state is
read every few seconds): the size of a picture is known once it has been shown, i.e. copied in the cache."""
import logging

import decision_card
import filepaths
import files
import open_loops

log = logging.getLogger("maestro.cards")
HEAD = 256 * 1024  # bytes read for the size of a picture (JPEG: metadata first)
MEMO_MAX = 1000


class Cards:
    def __init__(self, dispatch, cache):
        self.dispatch, self.cache = dispatch, cache
        self.reports, self.sizes = {}, {}

    def annotate(self, loops, tasks):
        """`card` on every open decision and every question still waiting. Never raises: a card that cannot be read is None,
        the desk shows the decision as before. `question` and `options` are not touched (answered marks: dsig)."""
        raw, cfg = {}, None
        for row in [t for t in tasks if t.get("state") == "needs_input" and not t.get("answered")] + [x for x in loops if not x.get("kind")]:
            try:
                cfg = cfg or self.dispatch.load_config()
                if "state" in row:
                    row["card"] = self.of_task(row, cfg)
                else:
                    if any(o.get("has_image") for o in row.get("options") or []) and not raw:
                        raw = {str(i.get("id")): i for i in open_loops.load_items(open_loops.PATH) or []}
                    row["card"] = self.of_loop(row, raw.get(str(row.get("id"))) or {}, cfg)
            except Exception:  # noqa: BLE001 - a card is a help, never a condition to answer
                log.exception("decision card of %s", row.get("id"))
                row["card"] = None
        return loops, tasks

    def of_task(self, row, cfg):
        opts, ref = decision_card.options_of_text(row.get("question"))
        return decision_card.build(opts, self.lines(row["id"], cfg)[1], ref=ref)

    def of_loop(self, row, item, cfg):
        question, found = self.lines(row["task_id"], cfg) if row.get("task_id") else ("", [])
        if row.get("options"):
            opts, ref = decision_card.options_of_registry(row["options"]), None
        else:
            opts, ref = decision_card.options_of_text(row.get("question"))
        own = []
        for i, o in enumerate(open_loops.options_of(item, raw=True) or []):
            if o.get("image") and i < len(opts):
                own.append({"ref": {"loop": row["id"], "i": i}, "role": "option", "letters": opts[i]["key"], "own": True,
                            **self.picture(o["image"], row.get("task_id"), cfg)})
        return decision_card.build(opts, own + found, recommended=row.get("recommended"),
                                   ref=ref or decision_card.rec_key(row.get("recommendation")), question=question, linked=True)

    def report(self, task_id):
        """(meta, question, files served, lines) of a task's report, read again when its files change."""
        d = self.dispatch.task_dir(task_id)
        sig = tuple((st.st_mtime_ns, st.st_size) for st in ((d / n).stat() for n in ("meta.json", "out.json")))
        hit = self.reports.get(task_id)
        if not hit or hit[0] != sig:
            meta, out = self.dispatch.read_meta(d), self.dispatch.read_output(d)
            text = (out or {}).get("result") or ""
            if len(self.reports) >= MEMO_MAX:
                self.reports.clear()
            hit = self.reports[task_id] = (sig, (meta, self.dispatch.question_of(text), files.task_extract(out, meta), filepaths.lines(text)))
        return hit[1]

    def lines(self, task_id, cfg):
        """(question of the report, its FILE: lines for decision_card.build); task gone: ("", [])."""
        try:
            meta, question, served, lines = self.report(task_id)
        except (OSError, ValueError, KeyError):
            return "", []
        fc = meta.get("file_check")
        fc = fc if isinstance(fc, dict) else {}
        fixed, bad = fc.get("fixed") or {}, {b[0] for b in fc.get("bad") or []}
        by = {e["path"].lower(): e for e in served}
        res = []
        for x in lines:
            path = files.clean_path(fixed.get(x.raw) or x.raw)
            e = by.get((path or "").lower())
            name = e["name"] if e else filepaths.strip(x.raw).replace("\\", "/").rsplit("/", 1)[-1][:120]
            f = {"id": (path or x.raw).lower(), "ref": {"task": task_id, "n": e["n"] if e else None}, "role": x.role, "letters": x.letters,
                 "caption": x.caption, "name": name, "ext": e["ext"] if e else name.rpartition(".")[2].lower()}
            f.update(self.known(task_id, e, meta, cfg) if e and x.raw not in bad else {"missing": True})
            res.append(f)
        return question, res

    def picture(self, path, task_id, cfg):
        """Picture written by the Producer in the registry (same places as /api/loop/image)."""
        rel = path if path.startswith("h:") else files.home_rel(path, self.cache.root)
        f = {"id": rel or (files.clean_path(path) or path).lower(), "ext": path.rpartition(".")[2].lower()}
        if rel:
            try:
                return {**f, **self.size(files.home_local(rel, self.cache.root)[0])}
            except files.FileError:
                return {**f, "missing": True}
        try:
            meta, _, served, _ = self.report(task_id or "")
        except (OSError, ValueError, KeyError):
            return {**f, "missing": True}
        e = next((e for e in served if e["path"].lower() == f["id"]), None)
        return {**f, **(self.known(task_id, e, meta, cfg) if e else {"missing": True})}

    def known(self, task_id, entry, meta, cfg):
        """{missing} or {w, h} of a served file, without asking its PC; {} = nothing known."""
        machine = (cfg.get("machines") or {}).get(meta.get("machine")) or {}
        path = self.cache.dest(task_id, entry["n"], entry)
        if not path.is_file():
            if machine.get("transport") == "local":
                try:
                    path = files.local_file(entry["path"], path, meta.get("machine") or "")
                except files.FileError as e:
                    return {"missing": True} if e.code in (400, 403, 404) else {}
            else:
                fail = self.cache.fails.get((task_id, entry["n"]))
                return {"missing": True} if fail and getattr(fail[1], "code", 0) == 404 else {}
        if entry["ext"] in files.VIDEOS:  # its thumbnail has its proportions
            path = files.thumb_path(self.cache.root, task_id, entry["n"])
        return self.size(path)

    def size(self, path):
        try:
            st = path.stat()
            key, sig = str(path), (st.st_mtime_ns, st.st_size)
            if self.sizes.get(key, (None,))[0] != sig:
                with path.open("rb") as f:
                    got = decision_card.picture_size(f.read(HEAD))
                if len(self.sizes) >= MEMO_MAX:
                    self.sizes.clear()
                self.sizes[key] = (sig, got)
            wh = self.sizes[key][1]
        except OSError:
            return {}
        return {"w": wh[0], "h": wh[1]} if wh else {}
