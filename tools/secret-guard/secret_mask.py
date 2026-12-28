"""Secret masking for text of unknown origin: JSON, .env files, YAML / compose, XML, logs.

Pure functions, no I/O, no site-specific data. Python 3.8+, standard library only.

    from secret_mask import mask
    print(mask(raw_text))

A value is hidden when the NAME of its field says so (password, x_token, apiKey...) or when
its SHAPE does (known token formats, long random strings, generated passwords, keys, hashes). A value
hidden once because of its name is hidden everywhere else in the same text. When in doubt, it is hidden.

Not recognisable: a secret of less than 16 characters under a harmless name, one made of plain words or of
lowercase letters and digits below 24, a UUID, a 24-digit lowercase hex string (same shape as a database
object id), encoded or compressed data. Measured rates: README.md.
"""
import json
import math
import re
import urllib.parse

M = "***MASKED***"

# --- Field names ---------------------------------------------------------------------
# Fragments: matched anywhere in the name (English and French).
FRAGMENTS = (r"passw|passwd|passphrase|passcode|pwd|secret|token|credential|api_?key|private|"
        r"cookie|bearer|jwt|authori[sz]ation|oauth|motdepasse|mdp|jeton|webhook|"
        r"signature|encrypt|cipher|community|mnemonic|dsn|connection_?string|keyfile|htpasswd")
# Whole words (after splitting camelCase / _ / - / .).
WORDS = {"pass", "key", "keys", "auth", "sid", "psk", "pin", "otp", "totp", "salt", "seed", "pat",
        "pw", "hash", "session", "sessions", "cle", "cles", "passe", "nonce", "creds", "cred",
        "pgpass", "netrc", "shadow", "recovery", "certificate"}
RE_FRAGMENT = re.compile(FRAGMENTS, re.I)
# Identifiers that are not secret (image digests, container ids): hexadecimal value kept as is.
SAFE_FIELDS = {"id", "image", "imageid", "networkid", "endpointid", "sandboxid", "containerid", "layers",
        "digest", "repodigests", "parent", "hostname"}
PAIR_NAMES = ("name", "key", "k", "field", "param", "parameter", "variable", "var", "env", "title", "label", "id")
PAIR_VALUES = ("value", "val", "v", "content", "data", "default", "values", "text",
                 "current", "old", "new", "current_value")
# A sensitive word followed by one of these describes the secret, it is not the secret
# (session_count: 3, token_type: bearer): numbers and plain words stay readable.
METRICS = {"count", "timeout", "ttl", "length", "size", "interval", "lifetime", "enabled", "mode", "type",
           "expires", "expiry", "max", "min", "limit", "bits"}
NEUTRAL = {"none", "null", "true", "false", "yes", "no", "on", "off", "enabled", "disabled"}
# Next to one of these, a field named "key" is a credential, not the name of a section.
IDENTITY = {"name", "ssid", "user", "username", "login", "account", "label", "title", "host", "hostname", "url"}


RE_VARIABLE = re.compile(r"[A-Za-z_]{1,40}\d{0,3}(?:[.\-/: ][A-Za-z_]{1,40}\d{0,3}){0,8}")


def split_words(name):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"([A-Z])([A-Z][a-z])", r"\1_\2", name)
    return [m for m in re.split(r"[^A-Za-zÀ-ÿ]+", name.lower().replace("é", "e")) if m]


def sensitive(name):
    if not isinstance(name, str):
        return False
    if RE_FRAGMENT.search(name.replace("-", "_")):
        return True
    parts = split_words(name)
    return any(m in WORDS or (len(m) > 4 and m.endswith(("pass", "key", "keys")) and m != "monkey")
               for m in parts)


def plain_words(v):
    """Short lowercase identifier made of pronounceable words: "mgmt", "auto_speedtest"."""
    return len(v) <= 40 and bool(re.fullmatch(r"[a-z]{2,16}(?:_[a-z]{1,16}){0,6}", v)) and not any(
        len(w) > 6 and re.search(r"[bcdfghjklmnpqrstvwxz]{5}", w) for w in v.split("_"))


def harmless(name, v):
    """The name is sensitive, but this value obviously is not a secret."""
    if isinstance(v, str) and v.lower() in NEUTRAL:
        return True
    if (split_words(name) or [""])[-1] not in METRICS:
        return False
    return bool(re.fullmatch(r"\d{1,12}", str(v))) or (isinstance(v, str) and plain_words(v))


# --- Value shapes --------------------------------------------------------------------
RE_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]+-----.*?(?:-----END [A-Z0-9 ]+-----|\Z)", re.S)
SHAPES = [
    # credentials in a URL (greedy: a password may contain @ or /)
    (re.compile(r"(://[^\s:/@\"'<>]{0,19}):[^\s\"'<>]+@"), r"\1:" + M + "@"),
    (re.compile(r"://[^\s:/@\"'<>]{20,}:[^\s\"'<>]*@"), "://" + M + "@"),
    (re.compile(r"://[^\s:/@\"'<>]{16,}@"), "://" + M + "@"),
    (re.compile(r"(hooks\.slack\.com/(?:services|workflows)/|discord(?:app)?\.com/api/webhooks/)[^\s\"']+", re.I),
     r"\1" + M),
    (re.compile(r"\b(Bearer|Basic|Digest|Negotiate)\s+[A-Za-z0-9+/=_.~\-]{6,}", re.I), r"\1 " + M),
    # known tokens
    (re.compile(r"\bya29\.[\w.\-]+|\b1//0[\w\-]{10,}|\bGOCSPX-[\w\-]+|\bAIza[\w\-]{20,}|\b4/0A[\w\-]{10,}"), M),
    (re.compile(r"\bgh[a-z]_[A-Za-z0-9]{16,}|\bgithub_pat_\w+|\bglpat-[\w\-]+|\bnpm_[A-Za-z0-9]{20,}|\bdckr_pat_[\w\-]+"), M),
    (re.compile(r"\bxox[a-z]-[\w\-]+|\bxapp-[\w\-]+|\b(?:sk|pk|rk)[-_][\w\-]{16,}|\bxkeysib-[\w\-]+|\bxsmtpsib-[\w\-]+"), M),
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{12,}|\bK00\d[A-Za-z0-9+/]{20,}|\btskey-[\w\-]+|\bhvs\.[\w\-]+"), M),
    (re.compile(r"\beyJ[\w\-+/=.]{10,}"), M),                               # JWT, tunnel token
    (re.compile(r"\botpauth://[^\s\"'<>]+"), M),
    (re.compile(r"\b(?:[0-9A-Fa-f]{2}:){15,}[0-9A-Fa-f]{2}\b"), M),          # key or fingerprint
    (re.compile(r"\b(?:bot)?\d{8,10}:[A-Za-z0-9_\-]{30,}"), M),             # Telegram
    (re.compile(r"\$(?:argon2\w*|2[abxy]?|[156y]|apr1|pbkdf2[\w\-]*|scrypt)\$[^\s\"':]+"), M),
    (re.compile(r"\{(?:SSHA|SHA|SSHA512|BLF-CRYPT)\}\S+"), M),
    # command line options without a telling name
    (re.compile(r"((?:mysql|mariadb|mysqldump|mariadb-dump|mysqladmin)\b[^\n|;]*?\s-p)[^\s\"']+"), r"\1" + M),
    (re.compile(r"((?:sshpass\s+-p|redis-cli\b[^\n|;]*?\s-a)\s*)(?:\"[^\"]*\"|'[^']*'|\S+)"), r"\1" + M),
    (re.compile(r"(\s(?:-u|--user|--proxy-user)[\s=]+[\"']?[^\s:\"']+):[^\s]+"), r"\1:" + M),
    (re.compile(r"(\bIDENTIFIED\s+BY\s+|\bPASSWORD\s+)(?:'[^']*'|\"[^\"]*\")", re.I), r"\1" + M),
]
RE_BASE64 = re.compile(r"(?<![\w+/\-.:])[A-Za-z0-9+/]{32,}={0,2}(?![\w+/\-.])")
RE_BLOB = re.compile(r"(?<![\w+\-])(?<!sha256:)(?<!sha512:)[A-Za-z0-9_+\-]{16,}={0,2}")
RE_BASE32 = re.compile(r"(?<![\w+/\-.:])(?=(?:[A-Z]*[2-7]){2})(?=[2-7]*[A-Z])[A-Z2-7]{16,31}(?![\w+/\-.])")
RE_LOWER = re.compile(r"(?<![\w+/\-.:])(?=(?:[a-z]*\d){4})(?=[a-f0-9]*[g-z])[a-z0-9]{24,31}(?![\w+/\-.])")
RE_DATE = re.compile(r"20\d\d-?[01]\d-?[0-3]\d")
RE_HEXA = re.compile(r"(?<![A-Za-z0-9])(?<!sha256:)(?<!sha512:)[a-z0-9]{32,}(?![A-Za-z0-9])|"
                     r"(?<![A-Za-z0-9])(?<!SHA256:)[A-Z0-9]{32,}(?![A-Za-z0-9])")


def entropy(s):
    return -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s))


def switches(s):
    """Share of neighbours of a different kind (lower, upper, digit, other): about 0.6 when
    random, below 0.3 for names and paths."""
    kinds = ["l" if c.islower() else "u" if c.isupper() else "d" if c.isdigit() else "o" for c in s.rstrip("=")]
    return sum(a != b for a, b in zip(kinds, kinds[1:])) / max(1, len(kinds) - 1)


RE_PIECE = re.compile(r"[A-Z]?[a-z]*\d*|[A-Z]+\d*|\d+[a-zA-Z]{0,2}")


def plain_pieces(v):
    """Version, dated name, identifier: words and numbers joined by separators."""
    return all(RE_PIECE.fullmatch(p) for p in re.split(r"[._\-:/@+,=]", v))


def _blob(m):
    s = m.group(0)
    if not (re.search(r"[a-z]", s) and re.search(r"[A-Z]", s)):
        return s
    if RE_DATE.search(s) and plain_pieces(s):       # Report_2026-01-02_Final
        return s
    rate = switches(s)
    if not re.search(r"\d", s):
        random = len(s) >= 24 and rate >= 0.5
    elif len(s) < 24:
        random = rate >= 0.45
    else:                                           # a dated file name is not a token
        random = entropy(s) > 3.5 and not (RE_DATE.search(s) and rate < 0.3)
    return M if random else s


# Generated password, only as a WHOLE value (JSON string, or what follows "name:" / "name=" on a line): in the
# middle of a sentence or of a command, code and paths have the same look.
RE_VALUE = re.compile(r"((?:^|[\s\"',{\[])[\w.\-]{1,60}[\"']?\s*[:=]\s*)([\"']?)([^\s\"']{16,128})(\2[\s,;}\]]*)$")
RE_NOT_PASSWORD = re.compile(r"^(?:[~.]?/|\.\.|[A-Za-z]:[\\/]|\\\\)|//|/.*/|^[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+$|^\$?[({].*[)}]$")


def generated(v):
    """Letters of both cases, punctuation, and the kinds of characters mixed as only a generator does."""
    if not (16 <= len(v) <= 128 and re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"[^\w]|_", v)):
        return False
    if re.search(r"\s", v) or M in v or RE_NOT_PASSWORD.search(v) or plain_pieces(v):
        return False
    return switches(v) >= 0.5 and entropy(v) > 3.3


def _base64(m):
    s = m.group(0)
    mixed = all(re.search(c, s) for c in (r"\d", r"[a-z]", r"[A-Z]"))
    return M if mixed and switches(s) >= 0.4 else s


def _lower(m):
    return M if switches(m.group(0)) >= 0.3 else m.group(0)


def _hexa(m):
    s = m.group(0)
    return M if re.search(r"\d", s) and re.search(r"[A-Za-z]", s) else s


def mask_shapes(s):
    s = RE_PEM.sub(M, s)
    for pattern, repl in SHAPES:
        s = pattern.sub(repl, s)
    s = RE_BLOB.sub(_blob, RE_BASE64.sub(_base64, s))
    return RE_HEXA.sub(_hexa, RE_LOWER.sub(_lower, RE_BASE32.sub(M, s)))


# --- Masking -------------------------------------------------------------------------
RE_NAME = re.compile(r"[A-Za-zÀ-ÿ_][\wÀ-ÿ.\-]*")
RE_SEP = re.compile(r"(?:\\*[\"'])?\]?(?:\s[\w '’()/]{0,40}?)?\s*(?:=>|:=|=|\||:(?!//))\s*")
RE_OPTION = re.compile(r"(?<![\w-])(--?[A-Za-z][\w\-]*)([\"']?,?\s+)(\"[^\"]*\"|'[^']*'|[^\s\"',\]]+)")
RE_NEXT_WORD = re.compile(r"\b(password|passwd|passphrase|mot de passe)(\s+)(?![=:])(\S+)", re.I)
RE_WORD_VALUE = re.compile(r"(?<![\w.\-])([A-Za-z_][\w.\-]*)(\s+)(?=\S*\d)(?=\S*[A-Za-z])([^\s|]{6,})")
RE_XML = re.compile(r"<([A-Za-z][\w:.\-]*)((?:\s[^<>]*)?)>([^<]+)</")
RE_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
RE_OPENS = re.compile(r"[|>][+\-]?|[\[{(]|\\?")          # empty value: the rest is below
RE_CLIENT = re.compile(r"(?:^|[/\s])(?:redis-cli|sshpass|mysql\w*|mariadb[\w\-]*)(?:\s|$)")


class Masker:
    """extra_names: compiled regex of further sensitive field names.
    record_fields: fields proving that an object is a settings section, whose "key" is its name.
    section_names: known names of sections, readable under a field named "key" even where nothing else of the
    object is visible (cut JSON, one line kept by grep), where "mgmt" and a password look the same."""

    def __init__(self, extra_names=None, record_fields=(), section_names=()):
        self.extra_names, self.record_fields = extra_names, {f.lower() for f in record_fields}
        self.section_names = frozenset(section_names)
        self.seen = set()       # values hidden because of their name: erased everywhere else
        self.open_quote = None  # quote still open at the end of the last mask_lines()

    def sensitive(self, name):
        return sensitive(name) or bool(self.extra_names and isinstance(name, str) and self.extra_names.search(name))

    def names_section(self, o, k, v):
        """{"key": "mgmt", ...}: "key" holds the name of the section, not a key."""
        if k.lower() not in ("key", "k") or not isinstance(v, str):
            return False
        if self.known_section(k, v):
            return True
        fields = {x.lower() for x in o}
        if fields & set(PAIR_VALUES):               # {"key": "DB_HOST", "value": ...}
            return bool(RE_VARIABLE.fullmatch(v))
        return plain_words(v) and (bool(fields & self.record_fields) or not fields & IDENTITY)

    def known_section(self, k, v):
        return k.lower() == "key" and v in self.section_names

    def remember(self, v):
        v = v.strip().rstrip(",").strip("\"' ")
        if len(v) >= 8 and M not in v and not re.fullmatch(r"[a-z]+|[\d.:\- ]+", v):
            self.seen.add(v)

    # -- JSON structures
    def mask_all(self, o):
        """Under a sensitive field: every value is hidden."""
        if isinstance(o, dict):
            return {(k if re.fullmatch(r"[A-Za-z_ .\-]{1,40}", k) else M + str(i)): self.mask_all(v)
                    for i, (k, v) in enumerate(o.items())}
        if isinstance(o, list):
            return [self.mask_all(v) for v in o]
        if o is None or isinstance(o, bool) or o == "":
            return o
        self.remember(str(o))
        return M

    def mask_object(self, o, field=""):
        if isinstance(o, dict):
            pair = any(self.sensitive(v) and len(v) < 80 for k, v in o.items()
                        if k.lower() in PAIR_NAMES and isinstance(v, str))
            r = {}
            for k, v in o.items():
                hide = self.sensitive(k) and not self.names_section(o, k, v) and not harmless(k, v)
                if hide or (pair and k.lower() in PAIR_VALUES):
                    r[mask_shapes(k)] = self.mask_all(v)
                else:
                    r[mask_shapes(k)] = self.mask_object(v, k)
            return r
        if isinstance(o, list):
            r, pending = [], False
            if len(o) == 2 and all(isinstance(v, str) for v in o) and self.sensitive(o[0]) and re.fullmatch(r"[\w.\- ]{1,60}", o[0]):
                return [o[0], self.mask_all(o[1])]          # ["X-Api-Key", "value"]
            client = any(isinstance(v, str) and RE_CLIENT.search(v) for v in o)
            for v in o:
                if pending and isinstance(v, str) and not v.startswith("--"):
                    r.append(self.mask_all(v))
                    pending = False
                    continue
                if client and isinstance(v, str) and re.match(r"-[pa].", v):
                    r.append(v[:2] + M)
                    continue
                pending = isinstance(v, str) and bool(re.fullmatch(r"--?[A-Za-z][\w\-]*", v)) and (
                    self.sensitive(v) or (client and v in ("-a", "-p")))
                r.append(self.mask_object(v, field))
            return r
        if isinstance(o, str):
            if field.lower() in SAFE_FIELDS and re.fullmatch(r"(?:[\w./:\-]+@)?(?:sha256:)?[0-9a-f]{12,64}", o):
                return o
            return M if generated(o) else self.mask_text(o)
        return o

    # -- text
    def embedded_json(self, s):
        """Whole JSON, or JSON blocks starting in column 0. None if there is none."""
        dec, start = json.JSONDecoder(), re.compile(r"\A\s*(?=[\[{])|^(?=[\[{])", re.M)
        one_line = "\n" not in s.strip()
        out, buffer, pos, found = "", "", 0, False
        while m := start.search(s, pos):
            buffer += s[pos:m.end()]
            nl = s.find("\n", m.end())
            pos = len(s) if nl < 0 else nl + 1
            try:
                o, end = dec.raw_decode(s, m.end())
            except (ValueError, RecursionError):
                end = None
            if end and re.match(r"[ \t]*(?:\r?\n|$)", s[end:end + 200]):
                before = self.mask_lines(buffer)
                if not self.open_quote:              # else: inside a value already hidden
                    out += before + json.dumps(self.mask_object(o), ensure_ascii=False, indent=None if one_line else 2)
                    buffer, pos, found = "", end, True
                    continue
            buffer += s[m.end():pos]
            if pos >= len(s):
                break
        return out + self.mask_lines(buffer + s[pos:]) if found else None

    def mask_text(self, s):
        if not s:
            return s
        if "{" in s or "[" in s:
            r = self.embedded_json(s)
            if r is not None:
                return r
        return self.mask_lines(s)

    def mask_lines(self, s):
        # PEM first: the block may span several lines
        s = RE_PEM.sub(M, s)
        out, indent_open, open_quote, pair = [], None, None, None
        is_list = False                           # a list at the same indent belongs to the field
        for line in s.split("\n"):
            bare = line.strip()
            indent = len(line) - len(line.lstrip())
            col = len(re.match(r"\s*(?:- )*", line).group(0))
            if open_quote:                       # quoted value over several lines
                self.remember(line)
                out.append(M)
                if re.search(r"(?<!\\)" + open_quote, line):
                    open_quote = None
                continue
            if indent_open is not None and bare:      # block nested under a sensitive field
                if indent > indent_open or (is_list and indent == indent_open and re.match(r"-(?: |$)|[\]})]", bare)):
                    if not re.fullmatch(r"[\]}),;]+", bare):
                        self.remember(re.sub(r"^(?:- )?(?:[\w.\-]+:\s)?", "", bare))
                        line = line[:indent] + M
                    out.append(line)
                    continue
                indent_open = None
            # YAML : "- name: DB_PASSWORD" then "value: x"
            m = re.match(r"(\s*(?:- )?[\"']?)([\w\-]+)([\"']?\s*:\s*)(.+)$", line)
            if m:
                if pair is not None and (col < pair or line.lstrip().startswith("- ")):
                    pair = None
                v = m.group(4).strip("\"', ")
                # "key: My-Secret!1" is a key that contains the word, not the name of a variable
                if m.group(2).lower() in PAIR_NAMES and self.sensitive(v) and (
                        m.group(2).lower() not in ("key", "k") or RE_VARIABLE.fullmatch(v)):
                    pair = col
                    out.append(mask_shapes(line))
                    continue
                if pair == col and m.group(2).lower() in PAIR_VALUES:
                    self.remember(m.group(4))
                    out.append(m.group(1) + m.group(2) + m.group(3) + M)
                    indent_open, is_list = col, False
                    continue
            line, opens, open_quote = self.line(line)
            if opens:
                indent_open, is_list = (indent if opens == "list" else col), opens == "list"
            out.append(line)
        self.open_quote = open_quote
        return "\n".join(out)

    def _xml(self, m):
        if not self.sensitive(m.group(1)):
            return m.group(0)
        self.remember(m.group(3))
        return f"<{m.group(1)}{m.group(2)}>{M}</"

    def _option(self, m):
        if not self.sensitive(m.group(1)):
            return m.group(0)
        self.remember(m.group(3))
        return m.group(1) + m.group(2) + M

    def line(self, s):
        """-> (masked line, block to hide below, quote left open)"""
        s = RE_XML.sub(self._xml, s)
        r, pos = "", 0
        while True:
            for m in RE_NAME.finditer(s, pos):
                sep = RE_SEP.match(s, m.end()) if self.sensitive(m.group(0)) else None
                if sep:
                    break
            else:
                return r + self.mask_rest(s[pos:]), None, None
            r += self.mask_rest(s[pos:sep.end()])
            v = s[sep.end():]
            before = s[m.start() - 1:m.start()]
            whole = re.fullmatch(r"([\"']?)([\w.\-]+)\1[\s,]*", v)
            if whole and (harmless(m.group(0), whole.group(2)) or self.known_section(m.group(0), whole.group(2))):
                return r + v, None, None
            if not v.strip() or RE_OPENS.fullmatch(v.strip()):
                return r + v, "list", None
            if before in ("?", "&"):                                   # URL parameter
                end = re.match(r"[^&\s\"']*", v).end()
            elif before == '"' and '"' in sep.group(0) and (j := re.match(r'"(?:[^"\\]|\\.)*"|null\b|true\b|false\b', v)):
                end = j.end()                                         # inline "key": "value"
                if v[:end] in ("null", "true", "false", '""') or harmless(m.group(0), v[1:end - 1]) \
                        or self.known_section(m.group(0), v[1:end - 1]):
                    r, pos = r + v[:end], sep.end() + end
                    continue
            else:
                end = len(v)
                q = v[0]
                self.remember(v)
                still_open = q if q in "\"'" and not re.search(r"(?<!\\)" + q, v[1:]) else None
                cr = "\r" if v.endswith("\r") else ""
                return r + M + cr, "rest", still_open
            self.remember(v[:end])
            r, pos = r + M, sep.end() + end

    def mask_rest(self, s):
        s = RE_VALUE.sub(lambda m: m.group(1) + m.group(2) + M + m.group(4) if generated(m.group(3)) else m.group(0), s)
        s = RE_OPTION.sub(self._option, s)
        s = RE_NEXT_WORD.sub(lambda m: m.group(1) + m.group(2) + M, s)
        s = RE_WORD_VALUE.sub(self._option, s)          # "requirepass x1y2z3"
        return mask_shapes(s)

    def __call__(self, s):
        s = RE_ANSI.sub("", s).replace("\0", "\n")
        s = self.mask_text(s)
        for v in sorted(self.seen, key=len, reverse=True):
            for form in {v, json.dumps(v)[1:-1], json.dumps(v, ensure_ascii=False)[1:-1],
                          urllib.parse.quote(v, safe=""), urllib.parse.quote_plus(v)}:
                s = s.replace(form, M)
        return s


def mask(s, **options):
    return Masker(**options)(s)


def decode(b):
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    if len(b) > 3 and b[1::2].count(0) > len(b) // 4:                 # UTF-16LE without BOM (PowerShell)
        return b.decode("utf-16-le", "replace")
    return b.decode("utf-8-sig", "replace")


