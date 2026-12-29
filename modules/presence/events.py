"""Presence module, maestro-events side: conditions `director at <place>` / `director on phone|pc|<machine>`
(aliases `directeur`, the `user_title` setting and `user_aliases`), optional freshness (default 30 min), read from `where` of /api/presence."""
import re
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

# accepted synonyms -> value of /api/presence `where`
LIEUX = {"maison": "maison", "home": "maison", "studio": "studio", "exterieur": "exterieur", "extérieur": "exterieur",
         "dehors": "exterieur", "out": "exterieur"}
APPAREILS = {"phone": "telephone", "telephone": "telephone", "téléphone": "telephone", "pc": "pc"}
LIEU_TXT = {"maison": lambda: i18n.t("m_presence.a_la_maison"), "studio": lambda: i18n.t("m_presence.au_studio"),
            "exterieur": lambda: i18n.t("m_presence.a_l_exterieur")}
WORDS = ("director", "directeur")  # always accepted; user_title and user_aliases are added at registration


def atom_re(words):
    alt = "|".join(re.escape(w) for w in dict.fromkeys(w.lower() for w in words if w))
    return re.compile(r"(?:" + alt + r")\s+(at|on)\s+(\S+)(?:\s+(\d+(?:\.\d+)?\s*(?:s|m|min|h|d|j)))?", re.I)


ATOM = atom_re(WORDS)


def check(m, text):
    if m.group(1).lower() == "at" and m.group(2).lower() not in LIEUX:
        raise ValueError(i18n.t("m_presence.lieu_inconnu_dans_maison_studio_exterieu", repr(text)))


def register(api):
    ev = api.events

    def evaluate(a, w):
        """Place / device / machine the Director last used the desk from (docs/modules.md#shipped-modules).
        Unknown, or no activity within the duration (default 30 min) -> false; desk unreachable or
        address not configured -> unknown."""
        what, val = a[0].lower(), a[1].lower()
        fresh = ev.duration(a[2] or ev.SEEN)
        p = w.presence()
        if not p:
            return None, (i18n.t("m_presence.bureau_injoignable_lieu_du_director_inco") if ev.BUREAU
                          else i18n.t("m_presence.bureau_non_configure_lieu"))
        where = p.get("where")
        if not isinstance(where, dict) or where.get("age") is None:
            return False, i18n.t("m_presence.lieu_du_director_inconnu_aucune_activite")
        age = float(where["age"])
        seen = i18n.t("m_presence.il_y_a_min", where.get('lieu') or '?', where.get('machine') or where.get('appareil') or '?', round(age / 60))
        if age > fresh:
            return False, i18n.t("m_presence.le_director_pas_vu_au_bureau", round(age / 60))
        if what == "at":
            want = LIEUX[val]
            v = where.get("lieu") == want
            return v, i18n.t("m_presence.le_director_vu", '' if v else i18n.t("m_presence.pas"), LIEU_TXT[want](), seen)
        if val in APPAREILS:
            v = where.get("appareil") == APPAREILS[val]
            return v, i18n.t("m_presence.le_director_sur_vu", '' if v else i18n.t("m_presence.pas"), i18n.t("m_presence.telephone") if APPAREILS[val] == 'telephone' else 'PC', seen)
        v = str(where.get("machine") or "").lower() == val
        return v, i18n.t("m_presence.le_director_sur_vu", '' if v else i18n.t("m_presence.pas"), a[1], seen)

    st = ev.core.settings
    aliases = [a for a in st.get("user_aliases") if isinstance(a, str)]
    api.atom(atom_re([*WORDS, st.get("user_title"), *aliases]), "director", evaluate, check)
