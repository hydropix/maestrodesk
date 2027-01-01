"""Page of the desk served with its texts: index.html, i18n.js and manifest.webmanifest rendered in the `lang` language
(docs/i18n.md#desk). web/app.py imports every name of this file again."""
import json
import re
from pathlib import Path

import server as dispatch
import decision_card
import i18n

STATIC = Path(__file__).parent / "static"

# Texts of the page (docs/i18n.md#desk): index.html carries {{key}} placeholders rendered here in the
# `lang` language; /i18n.js = web/static/i18n.js with the texts of the page (PAGE_KEYS) put in place.
_PAGE_CACHE: dict = {}
_PLACEHOLDER = re.compile(r"\{\{([\w.]+)\}\}")
RENDERED = ("index.html", "i18n.js", "manifest.webmanifest")  # files of static/ that render_page fills
_I18N_SLOT = "/*I18N_DATA*/null"
PAGE_KEYS = ("ui.", "html.", "lang.")  # lang.*: sheet of the language


def page_texts(lang: str) -> dict:
    """Texts of the page in `lang`, a key missing there taken from the fallback languages (as i18n.t does); persona
    ({user}, {assistant}, {USER}, {ASSISTANT}: settings user_title / assistant_title) filled in, `{n}` left."""
    out = {}
    for lg in (*reversed(i18n.FALLBACK), lang):
        out.update({k: v for k, v in i18n.catalogue(lg).items() if k.startswith(PAGE_KEYS)})
    pers = i18n.persona()
    return {k: i18n.with_persona(v, pers) if "{" in v else v for k, v in out.items()}


def _page_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("\n", "&#10;")


def render_page(name: str) -> bytes:
    """index.html or the manifest with their placeholders filled, or i18n.js with its data; cached per language and file dates."""
    lang = i18n.lang()
    src = STATIC / name
    stamp = (lang, i18n.strict(), tuple(i18n.persona().values()), dispatch.settings.get("worker_lang"), src.stat().st_mtime,
             *(p.stat().st_mtime for p in sorted(i18n.catalogue_dir().glob("*.json"))))
    hit = _PAGE_CACHE.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    texts = page_texts(lang)
    text = src.read_text(encoding="utf-8")
    if name == "i18n.js":
        data = {"lang": lang, "locale": i18n.locale(lang), "strict": i18n.strict(), "texts": texts,
                "markers": i18n.page_markers(), "rec": decision_card.rec_sources()}
        text = text.replace(_I18N_SLOT, json.dumps(data, ensure_ascii=False), 1)
    else:
        escape = _page_escape if name.endswith(".html") else lambda s: json.dumps(s, ensure_ascii=False)[1:-1]

        def fill(m):
            k = m.group(1)
            if k == "lang":
                return escape(lang)
            if k not in texts and i18n.strict():
                raise KeyError(f"i18n: unknown key {k!r} in {name}")
            return escape(texts.get(k, k))
        text = _PLACEHOLDER.sub(fill, text)
    body = text.encode("utf-8")
    _PAGE_CACHE[name] = (stamp, body)
    return body
