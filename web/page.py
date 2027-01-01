"""Page of the desk served with its texts: index.html, i18n.js and manifest.webmanifest rendered in the `lang` language
(docs/i18n.md#desk). web/app.py imports every name of this file again."""
import json
import re
from pathlib import Path

import server as dispatch
import i18n

STATIC = Path(__file__).parent / "static"

# Texts of the page (docs/i18n.md#desk): index.html carries {{key}} placeholders rendered here in the
# `lang` language; /i18n.js = web/static/i18n.js with the ui.* / html.* texts (fr overlaid with `lang`) put in place.
_PAGE_CACHE: dict = {}
_PLACEHOLDER = re.compile(r"\{\{([\w.]+)\}\}")
RENDERED = ("index.html", "i18n.js", "manifest.webmanifest")  # files of static/ that render_page fills
_I18N_SLOT = "/*I18N_DATA*/null"
_LOCALES = {"fr": "fr-FR", "en": "en-GB"}


def page_texts(lang: str) -> dict:
    """ui.* and html.* texts in `lang`, a key missing there taken from fr (same fallback as i18n.t); persona
    ({user}, {assistant}, {USER}, {ASSISTANT}: settings user_title / assistant_title) filled in, `{n}` left."""
    out = {k: v for k, v in i18n.catalogue(i18n.FALLBACK).items() if k.startswith(("ui.", "html."))}
    if lang != i18n.FALLBACK:
        out.update({k: v for k, v in i18n.catalogue(lang).items() if k in out})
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
        data = {"lang": lang, "locale": _LOCALES.get(lang, lang), "strict": i18n.strict(), "texts": texts,
                "markers": i18n.page_markers()}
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
