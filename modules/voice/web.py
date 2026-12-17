"""Voice module, desk side: POST /api/m/voice/dictate (PCM -> text through maestro-voice, voice.py), correction
list in /api/memory (`dictee`) and its deletion, dictation fixes appended for the Producer to dictated messages.
The dictation interface stays in web/static/app.js, shown only while this module is on (docs/modules.md#shipped-modules)."""
import sys

import dictee
import voice
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402


def dictate(handler):
    """POST /api/m/voice/dictate, body = PCM s16le mono 16 kHz -> recognised text, and the message ready to send
    (prefixed: Maestro knows it may contain mishearings)."""
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= voice.MAX_AUDIO:
            raise voice.VoiceError(400, i18n.t("m_voice.enregistrement_vide_ou_trop_long"))
        res = voice.dictate(handler.rfile.read(length))
    except ValueError:
        return handler._json(400, {"error": i18n.t("srv.longueur_invalide")})
    except voice.VoiceError as e:
        return handler._json(e.code, {"error": str(e)})
    try:
        dictee.count(res.get("applied"))
    except OSError as e:  # counter only: the dictation still goes through
        print(i18n.t("m_voice.dictee_statistiques_non_ecrites", e), file=sys.stderr, flush=True)
    text = " ".join((res.get("text") or "").split())
    if not text or text == voice.UNHEARD:
        return handler._json(422, {"error": i18n.t("m_voice.rien_entendu")})
    fixes = [{"de": f["de"], "vers": f["vers"]} for f in res.get("fixes") or []
             if isinstance(f, dict) and isinstance(f.get("de"), str) and isinstance(f.get("vers"), str)]
    handler._json(200, {"text": text, "message": voice.PREFIX + text, "duration": res.get("duration"),
                        "seconds": res.get("seconds"), "fixes": fixes[:dictee.FIX_MAX * 5]})


def delete(data, handler):
    """POST /api/m/voice/dictee/delete {i, vers, de}: one entry removed by the Director (backup .bak beside the file)."""
    de = data.get("de")
    dictee.delete(data.get("i"), str(data.get("vers", "")), [str(x) for x in de] if isinstance(de, list) else [])
    return {"ok": True, "dictee": dictee.public()}


def note(text, data, handler):
    """Dictated message: replacements of the list still visible, for Maestro (hidden from the Director); the
    Director's retouches of the dictated text feed the learnt corrections (dictee.learn)."""
    if not text.startswith(voice.PREFIXES):
        return ""
    try:
        sent = next(text[len(p):] for p in voice.PREFIXES if text.startswith(p))
        dictee.learn(sent, data.get("fixes"))
    except Exception as e:  # learning never blocks a message
        print(f"dictation: retouches not learnt ({e!r})", file=sys.stderr, flush=True)
    return dictee.note(text, data.get("fixes"))


def add(data, handler):
    """POST /api/m/voice/dictee/add {de, vers}: the Director corrects an entry of the list to check."""
    dictee.add(data.get("de", ""), data.get("vers", ""))
    return {"ok": True, "dictee": dictee.public()}


def ignore(data, handler):
    """POST /api/m/voice/dictee/ignore {de}: the Director ignores an entry of the list to check (refusals)."""
    dictee.ignore(data.get("de", ""))
    return {"ok": True, "dictee": dictee.public()}


def learn(data, handler):
    """POST /api/m/voice/dictee/learn {text, fixes}: a dictated message sent elsewhere than to the Producer (meeting
    window): same learning and journal as /api/send (dictee.learn). -> {"ok", "n": pairs found}."""
    text, fixes = data.get("text"), data.get("fixes")
    if not isinstance(text, str) or not 0 < len(text) <= 20000 or not isinstance(fixes, list):
        raise ValueError(i18n.t("srv.longueur_invalide"))
    sent = next((text[len(p):] for p in voice.PREFIXES if text.startswith(p)), text)
    return {"ok": True, "n": len(dictee.learn(sent, fixes[:dictee.FIX_MAX * 5 + 20]))}


def register(api):
    api.state("voice", voice.enabled)
    api.extend("memory", "dictee", dictee.public)
    api.route("POST", "/api/m/voice/dictate", dictate, raw=True)
    api.route("POST", "/api/m/voice/dictee/delete", delete)
    api.route("POST", "/api/m/voice/dictee/learn", learn)
    api.route("POST", "/api/m/voice/dictee/add", add)
    api.route("POST", "/api/m/voice/dictee/ignore", ignore)
    api.on_send(note, order=10)  # before the place mention (app.unpaste strips from the end)
