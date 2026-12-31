"""Language of the voice (module speak, README.md#language-of-the-voice): the same answer for the desk, the service and install.sh.

1. the setting `speak_lang` when it is set;
2. otherwise the language of the desk (`lang`), unless its voice is not installed while another one is: that one;
3. a language without a voice sheet (`voice_<lang>.txt`): English.

    python3 voice_lang.py            prints the language (install.sh)
    python3 voice_lang.py --check    one line on the program and the voice installed; exit 1 when it cannot start (maestro doctor)
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_DISPATCH = os.environ.get("DISPATCH_CODE") or str(HERE.parent.parent / "dispatch")
if _DISPATCH not in sys.path:
    sys.path.insert(0, _DISPATCH)
import settings  # noqa: E402


def home():
    """Folder of the program, the models and the voices."""
    return Path(os.environ.get("SPEAK_HOME") or Path.home() / ".local/share/maestro-speak")


def sheets():
    return sorted(p.stem[len("voice_"):] for p in HERE.glob("voice_*.txt"))


def sheet(lang):
    """{"model": folder, "revision": …, "default": voice, "voices": [names]} of voice_<lang>.txt."""
    out = {"voices": []}
    for row in (HERE / f"voice_{lang}.txt").read_text(encoding="utf-8").splitlines():
        word, _, rest = row.partition(" ")
        if word == "voice":
            out["voices"].append(rest.split()[-1])
        elif word in ("model", "revision", "default"):
            out[word] = rest.strip()
    return out


def installed():
    """Languages whose model is in place (config.yaml is the last file install.sh writes)."""
    def there(lang):
        try:
            return (home() / sheet(lang)["model"] / "config.yaml").is_file()
        except OSError:  # folder of somebody else: unknown, not an error
            return False
    return [x for x in sheets() if there(x)]


def language():
    own = str(settings.get("speak_lang") or "").strip().lower()
    if own:
        return own
    want, have = str(settings.get("lang") or "").strip().lower(), installed()
    if have and want not in have:
        return have[0]
    return want if want in sheets() else "en"


def missing(lang):
    """True when voices are installed, but not this one: it would be read by the voice of another language."""
    have = installed()
    return bool(have) and lang not in have


def start():
    """(configuration, voice) for the engine, relative to home()."""
    s = sheet(language())
    return f"{s['model']}/config.yaml", f"{s['model']}/{os.environ.get('SPEAK_VOICE') or s['default']}.safetensors"


def main(args):
    if args != ["--check"]:
        print(language())
        return 0
    lang = language()
    try:
        files = start()
    except OSError:
        print(f"no voice for speak_lang = {lang} (one of: {', '.join(sheets())})")
        return 1
    gone = [f for f in ("pocket-tts", *files) if not (home() / f).is_file()]
    print(f"{lang}: {files[1]}" + (f"; missing: {', '.join(gone)}: sh ~/modules/speak/install.sh" if gone else ""))
    return 1 if gone else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
