"""Prompt templates: worker and meeting preambles, the Producer's CLAUDE.md.

Pure module (stdlib + settings, no fcntl): importable on any OS and testable on its own.

Worker and meeting texts live in `prompts/worker/<lang>.md`, one slot per `<!-- slot: name -->` line (the slot's
text runs to the next slot line; final newlines are dropped). The instance may override any slot in
`$MAESTRO_INSTANCE/prompts/worker/<lang>.md` (same format) and add fragments `$MAESTRO_INSTANCE/prompts/worker.d/*.md`,
appended to the first-launch worker preamble, before the task.

`{{name}}` in a slot = a value given by the caller, else another slot, else a persona setting (`user` =
`user_title`, `assistant` = `assistant_title`). `{name}` (single braces) is left for str.format by dispatch.

The Producer's prompt is `prompts/producer.md` (engine, generic) with sections (the text before the first `## `
line, then one section per `## ` line) replaced by the sections of `$MAESTRO_INSTANCE/producer.md` that have the
same heading; an instance section with a new heading is appended at the end.

`python3 prompts.py producer [-o FILE]` prints (or writes) the assembled Producer prompt;
`python3 prompts.py worker` prints the worker preamble.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings  # noqa: E402

SLOT = re.compile(r"^<!-- slot: ([\w-]+) -->$", re.M)
VAR = re.compile(r"\{\{(\w+)\}\}")
HEADING = re.compile(r"^## ", re.M)


def prompts_dir() -> Path:
    """Engine templates: $MAESTRO_PROMPTS, else `prompts/` next to this file (deployed), else the repo's."""
    env = os.environ.get("MAESTRO_PROMPTS")
    if env:
        return Path(env).expanduser()
    here = Path(__file__).resolve().parent
    return here / "prompts" if (here / "prompts").is_dir() else here.parent / "prompts"


def lang(cfg: dict | None = None) -> str:
    """Language of the worker and meeting prompts: `worker_lang`, else `lang`."""
    return settings.get("worker_lang", cfg) or settings.get("lang", cfg) or "en"


def persona(cfg: dict | None = None) -> dict:
    return {"user": settings.get("user_title", cfg), "assistant": settings.get("assistant_title", cfg)}


def parse_slots(text: str) -> dict:
    marks = list(SLOT.finditer(text))
    out = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[m.group(1)] = text[m.end() + 1:end].rstrip("\n")
    return out


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def slots(group: str = "worker", lg: str | None = None) -> dict:
    """Engine slots of `group` in language `lg` (falls back to English), overridden by the instance's."""
    lg = lg or lang()
    base = prompts_dir() / group
    engine = _read(base / f"{lg}.md") or _read(base / "en.md")
    out = parse_slots(engine)
    out.update(parse_slots(_read(settings.instance_dir() / "prompts" / group / f"{lg}.md")))
    return out


def fill(text: str, table: dict, vals: dict, pers: dict, depth: int = 0) -> str:
    if depth > 8:
        raise ValueError("prompt slots nested too deep (loop?)")

    def sub(m):
        k = m.group(1)
        if k in vals:
            return str(vals[k])
        if k in table:
            return fill(table[k], table, vals, pers, depth + 1)
        if k in pers:
            return str(pers[k])
        raise KeyError(f"prompt variable {{{{{k}}}}} unknown")
    return VAR.sub(sub, text)


def render(name: str, group: str = "worker", lg: str | None = None, cfg: dict | None = None, **vals) -> str:
    table = slots(group, lg)
    return fill(table[name], table, vals, persona(cfg))


def fragments() -> str:
    """Instance fragments `prompts/worker.d/*.md` (sorted by name), each preceded by a blank line; '' if none."""
    d = settings.instance_dir() / "prompts" / "worker.d"
    parts = [_read(p).strip("\n") for p in sorted(d.glob("*.md"))] if d.is_dir() else []
    return "".join("\n\n" + p for p in parts if p)


def sections(text: str) -> list[tuple[str, str]]:
    """[(key, text)], key '' for the text before the first `## ` line, else the heading line; lossless."""
    cuts = [m.start() for m in HEADING.finditer(text)]
    head = text[:cuts[0]] if cuts else text
    out = [("", head)] if head else []
    for a, b in zip(cuts, [*cuts[1:], len(text)]):
        part = text[a:b]
        out.append((part.split("\n", 1)[0], part))
    return out


def producer(cfg: dict | None = None) -> str:
    """Engine Producer prompt with the instance's sections ($MAESTRO_INSTANCE/producer.md) laid over it."""
    engine = sections(_read(prompts_dir() / "producer.md"))
    over = dict(sections(_read(settings.instance_dir() / "producer.md")))
    keys = {k for k, _ in engine}
    text = "".join(over.get(k, t) for k, t in engine)
    extra = [t for k, t in over.items() if k not in keys]
    if extra:
        if text and not text.endswith("\n"):
            text += "\n"
        text += "".join(extra)
    return fill(text, {}, {}, persona(cfg))


def main(argv: list[str]) -> int:
    if argv[:1] == ["producer"]:
        text = producer()
        if len(argv) == 3 and argv[1] in ("-o", "--out"):
            Path(argv[2]).write_text(text, encoding="utf-8", newline="\n")
            try:  # normal rendering of the installed prompt: no alert (any other file: ignored)
                import producer_watch
                producer_watch.accept([argv[2]])
            except Exception as e:  # noqa: BLE001
                print(f"producer_watch: reference not updated ({e})", file=sys.stderr)
        else:
            sys.stdout.write(text)
        return 0
    if argv[:1] == ["worker"]:
        sys.stdout.write(render("worker_brief") + fragments() + "\n\n" + render("task_label") + "\n")
        return 0
    print("usage: prompts.py producer [-o FILE] | worker", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
