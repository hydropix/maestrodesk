"""Desk dictation: browser PCM → local Parakeet (voice/stt.py, maestro-voice service) →
text, already run through the corrections list kept by Maestro (voice/corrections.py). The page
sends it to Maestro prefixed with « [voice] », and Maestro fixes the remaining mistakes from the
context (maestro/CLAUDE.md).

Standard library only (runs in maestro-web). Setting:
  MAESTRO_STT_URL  service address (http://127.0.0.1:8741, set by maestro-web.service);
                   absent = dictation disabled, the mic reopens the conversation on claude.ai
"""
import json
import os
import urllib.error
import urllib.request
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

STT_URL = os.environ.get("MAESTRO_STT_URL", "").rstrip("/")
RATE = 16000
MAX_AUDIO = 200 * RATE * 2  # 16-bit mono PCM: 200 s (the browser cuts off at 3 min)
PREFIX = "[voice] "  # start of every dictated message (Maestro corrects from context)
PREFIXES = (PREFIX, "[dictated] ", "[dictée] ")  # recognized forms: the old one is still read in the history
UNHEARD = "[…]"       # voice heard but no word recognized (voice/stt.py)


class VoiceError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def enabled():
    return bool(STT_URL)


def dictate(pcm):
    """s16le mono 16 kHz PCM →{text, duration, seconds, recovered, unheard, corrected}."""
    if not enabled():
        raise VoiceError(404, i18n.t("m_voice.dictee_non_configuree"))
    if not 0 < len(pcm) <= MAX_AUDIO or len(pcm) % 2:
        raise VoiceError(400, i18n.t("m_voice.enregistrement_vide_trop_long_ou_mal"))
    req = urllib.request.Request(STT_URL + "/transcribe", data=pcm, method="POST",
                                 headers={"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise VoiceError(502, i18n.t("m_voice.reconnaissance_vocale_erreur", e.code))
    except (OSError, ValueError) as e:
        raise VoiceError(503, i18n.t("m_voice.reconnaissance_vocale_indisponible", e))
