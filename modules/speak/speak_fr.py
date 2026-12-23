"""French: numbers, times, dates, percentages and units in full letters (module speak). `normalise` leaves no digit."""
import re
import unicodedata

UNITS = ("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize "
         "dix-sept dix-huit dix-neuf").split()
TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}
MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
MONTH = "|".join(MONTHS)
# Words that make a final "un" feminine (une tâche, vingt et une images)
FEMININE = re.compile(r" (?:fois|heures?|minutes?|secondes?|semaines?|journées?|années?|images?|pages?|lignes?|tâches?|machines?|"
                      r"branches?|commandes?|fenêtres?|cartes?|listes?|phrases?|voix|clés?|copies?|personnes?|parties?|étapes?|"
                      r"captures?|erreurs?|seules?|autres? (?:tâche|page|fois)|[a-zà-ÿ]+(?:tion|sion|ette|ence|ance|ture|ité|ée)s?)\b")

# symbol: (singular, plural, feminine)
UNIT = {
    "%": ("pour cent", "pour cent", 0), "‰": ("pour mille", "pour mille", 0),
    "o": ("octet", "octets", 0), "ko": ("kilo-octet", "kilo-octets", 0), "Ko": ("kilo-octet", "kilo-octets", 0),
    "kB": ("kilo-octet", "kilo-octets", 0), "KB": ("kilo-octet", "kilo-octets", 0),
    "Mo": ("mégaoctet", "mégaoctets", 0), "MB": ("mégaoctet", "mégaoctets", 0),
    "Go": ("gigaoctet", "gigaoctets", 0), "GB": ("gigaoctet", "gigaoctets", 0),
    "To": ("téraoctet", "téraoctets", 0), "TB": ("téraoctet", "téraoctets", 0),
    "Kio": ("kibioctet", "kibioctets", 0), "Mio": ("mébioctet", "mébioctets", 0), "Gio": ("gibioctet", "gibioctets", 0),
    "KiB": ("kibioctet", "kibioctets", 0), "MiB": ("mébioctet", "mébioctets", 0), "GiB": ("gibioctet", "gibioctets", 0),
    "kb": ("kilobit", "kilobits", 0), "Mb": ("mégabit", "mégabits", 0), "Gb": ("gigabit", "gigabits", 0),
    "Mbps": ("mégabit par seconde", "mégabits par seconde", 0), "Gbps": ("gigabit par seconde", "gigabits par seconde", 0),
    "µs": ("microseconde", "microsecondes", 1), "ms": ("milliseconde", "millisecondes", 1),
    "s": ("seconde", "secondes", 1), "sec": ("seconde", "secondes", 1), "min": ("minute", "minutes", 1),
    "mn": ("minute", "minutes", 1), "h": ("heure", "heures", 1), "j": ("jour", "jours", 0),
    "km": ("kilomètre", "kilomètres", 0), "m": ("mètre", "mètres", 0), "cm": ("centimètre", "centimètres", 0),
    "mm": ("millimètre", "millimètres", 0), "µm": ("micromètre", "micromètres", 0), "nm": ("nanomètre", "nanomètres", 0),
    "m²": ("mètre carré", "mètres carrés", 0), "km²": ("kilomètre carré", "kilomètres carrés", 0),
    "m³": ("mètre cube", "mètres cubes", 0), "km/h": ("kilomètre-heure", "kilomètres-heure", 0),
    "kg": ("kilo", "kilos", 0), "g": ("gramme", "grammes", 0), "mg": ("milligramme", "milligrammes", 0),
    "t": ("tonne", "tonnes", 1), "L": ("litre", "litres", 0), "l": ("litre", "litres", 0), "ml": ("millilitre", "millilitres", 0),
    "W": ("watt", "watts", 0), "kW": ("kilowatt", "kilowatts", 0), "kWh": ("kilowattheure", "kilowattheures", 0),
    "Wh": ("wattheure", "wattheures", 0), "V": ("volt", "volts", 0), "mA": ("milliampère", "milliampères", 0),
    "mAh": ("milliampère-heure", "milliampères-heure", 0), "dB": ("décibel", "décibels", 0),
    "Hz": ("hertz", "hertz", 0), "kHz": ("kilohertz", "kilohertz", 0), "MHz": ("mégahertz", "mégahertz", 0),
    "GHz": ("gigahertz", "gigahertz", 0),
    "°C": ("degré", "degrés", 0), "°F": ("degré Fahrenheit", "degrés Fahrenheit", 0), "°": ("degré", "degrés", 0),
    "€": ("euro", "euros", 0), "EUR": ("euro", "euros", 0), "$": ("dollar", "dollars", 0), "USD": ("dollar", "dollars", 0),
    "£": ("livre", "livres", 1), "k€": ("mille euros", "mille euros", 0), "M€": ("million d'euros", "millions d'euros", 0),
    "k$": ("mille dollars", "mille dollars", 0), "M$": ("million de dollars", "millions de dollars", 0),
    "k": ("mille", "mille", 0), "K": ("mille", "mille", 0), "M": ("million", "millions", 0), "Md": ("milliard", "milliards", 0),
    "px": ("pixel", "pixels", 0), "Mpx": ("mégapixel", "mégapixels", 0), "pt": ("point", "points", 0), "pts": ("point", "points", 0),
    "fps": ("image par seconde", "images par seconde", 1), "ips": ("image par seconde", "images par seconde", 1),
    "tok": ("token", "tokens", 0),
}
PER = {"s": "seconde", "sec": "seconde", "min": "minute", "mn": "minute", "h": "heure", "j": "jour", "jour": "jour",
       "semaine": "semaine", "sem": "semaine", "mois": "mois", "an": "an", "kg": "kilo", "m²": "mètre carré", "Mo": "mégaoctet",
       "Go": "gigaoctet", "tok": "token", "km": "kilomètre"}
_alt = "|".join(re.escape(u) for u in sorted(UNIT, key=len, reverse=True))
_per = "|".join(re.escape(u) for u in sorted(PER, key=len, reverse=True))
WITH_UNIT = re.compile(rf"(?<![\w.,])(\d+)(?:[.,](\d+))? ?({_alt})(?: ?/ ?({_per}))?(?!\w)")
FRACTIONS = {("1", "2"): "un demi", ("1", "3"): "un tiers", ("2", "3"): "deux tiers", ("1", "4"): "un quart", ("3", "4"): "trois quarts"}


def below_100(n, fem=False):
    one = "une" if fem else "un"
    if n < 20:
        return one if n == 1 else UNITS[n]
    ten, u = divmod(n, 10)
    if ten in (7, 9):
        ten, u = ten - 1, u + 10
    if ten == 8:
        return "quatre-vingts" if u == 0 else "quatre-vingt-" + (one if u == 1 else UNITS[u])
    if u == 0:
        return TENS[ten]
    if u in (1, 11):
        return f"{TENS[ten]} et {one if u == 1 else 'onze'}"
    return f"{TENS[ten]}-{UNITS[u]}"


def below_1000(n, fem=False, invariable=False):
    """invariable: before `mille`, quatre-vingt and cent take no s."""
    h, r = divmod(n, 100)
    out = []
    if h:
        out.append("cent" if h == 1 else UNITS[h] + (" cents" if r == 0 and not invariable else " cent"))
    if r or not h:
        t = below_100(r, fem)
        out.append("quatre-vingt" if invariable and r == 80 else t)
    return " ".join(out)


def cardinal(n, fem=False):
    if n < 1000:
        return below_1000(n, fem)
    out = []
    for size, name in ((10 ** 9, "milliard"), (10 ** 6, "million")):
        q, n = divmod(n, size)
        if q:
            out.append(f"{below_1000(q)} {name}{'s' if q > 1 else ''}")
    q, n = divmod(n, 1000)
    if q:
        out.append("mille" if q == 1 else below_1000(q, invariable=True) + " mille")
    if n:
        out.append(below_1000(n, fem))
    return " ".join(out)


def digits(s):
    return " ".join(UNITS[int(c)] for c in s)


def integer(s, fem=False):
    """Digits as written -> words; one by one for a code (leading zero, more than 12 digits)."""
    return digits(s) if (len(s) > 1 and s[0] == "0") or len(s) > 12 else cardinal(int(s), fem)


def fraction(s):
    """Decimals: 16 -> seize, 05 -> zéro cinq, 1415 -> digit by digit."""
    zeros = len(s) - len(s.lstrip("0"))
    rest = s[zeros:]
    if not rest:
        return digits(s)
    return " ".join([*["zéro"] * zeros, cardinal(int(rest)) if len(rest) <= 3 else digits(rest)])


def ordinal(n, fem=False):
    if n == 1:
        return "première" if fem else "premier"
    w = cardinal(n)
    if w.endswith("cinq"):
        return w + "uième"
    if w.endswith("neuf"):
        return w[:-1] + "vième"
    if w.endswith(("vingts", "cents", "millions", "milliards")):
        w = w[:-1]
    return (w[:-1] if w.endswith("e") else w) + "ième"


def _date(d, m, y=None):
    if not (1 <= d <= 31 and 1 <= m <= 12):
        return None
    return " ".join(x for x in ("premier" if d == 1 else cardinal(d), MONTHS[m - 1], y and cardinal(y)) if x)


def _hour(h, m=0, s=None):
    out = [cardinal(h, True), "heure" if h < 2 else "heures"]
    if m or s:
        out.append(cardinal(m, True) if s is None else f"{cardinal(m, True)} minute{'s' if m > 1 else ''}")
    if s:
        out.append(f"{cardinal(s, True)} seconde{'s' if s > 1 else ''}")
    return " ".join(out)


def dates(t):
    def iso(m):
        return (_date(int(m[3]), int(m[2]), int(m[1])) or m[0]) + (" à " if m[4] else "")
    t = re.sub(r"(?<![\d-])(\d{4})-(\d\d)-(\d\d)(?![\d-])(?:([T ])(?=\d\d:\d\d))?", iso, t)

    def full(m):
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return _date(int(m[1]), int(m[2]), y) or m[0]
    t = re.sub(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4}|\d\d)(?![\d/])", full, t)

    def short(m):  # 30/12 is a date, 10/12 a score unless a word says otherwise
        d, mo = int(m[2]), int(m[3])
        if not (m[1] or "0" in (m[2][0], m[3][0]) or d > mo):
            return m[0]
        w = _date(d, mo)
        return (m[1] or "") + w if w else m[0]
    t = re.sub(r"(\b(?:le|du|au|dès|depuis|avant|après|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche) )?"
               r"(?<![\d/,.])(\d\d)/(\d\d)(?![\d/]|[.,]\d)", short, t, flags=re.I)
    return re.sub(rf"(?<![\d.,])1 (?=(?:{MONTH})\b)", "premier ", t)


def times(t):
    t = re.sub(r"(?<![\d:.,])([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?(?![\d:])",
               lambda m: _hour(int(m[1]), int(m[2]), m[3] and int(m[3])), t)
    return re.sub(r"(?<![\w.,])([01]?\d|2[0-4]) ?[hH] ?([0-5]\d)(?: ?(?:min|mn)\b)?(?!\w|[.,]\d| ?(?:%|[KMGT]o\b|m?s\b))",
                  lambda m: _hour(int(m[1]), int(m[2])), t)


def units(t):
    def money(m):
        return f"{integer(m[1])} {'euro' if int(m[1]) < 2 else 'euros'} {cardinal(int(m[2]))}" if int(m[1]) and int(m[2]) else m[0]
    t = re.sub(r"([€$£]) ?(\d+(?:[.,]\d+)?)(?![\d.,]*\w)", r"\2 \1", t)
    t = re.sub(r"(?<![\w.,])(\d+)[.,](\d\d) ?€(?![\w/])", money, t)

    def unit(m):
        one, many, fem = UNIT[m[3]]
        n = int(m[1])
        said = integer(m[1], bool(fem) and not m[2]) + (f" virgule {fraction(m[2])}" if m[2] else "")
        if m[3] in ("k", "K", "k€", "k$") and said == "un":
            said = ""
        elif m[3] in ("k", "K", "k€", "k$") and not m[2] and n < 1000:
            said = below_1000(n, invariable=True)
        return f"{said} {many if n >= 2 else one}{' par ' + PER[m[4]] if m[4] else ''}".strip()
    return WITH_UNIT.sub(unit, t)


def numbers(t):
    t = re.sub(r"(?<!\w)[vV](?=\d)", "version ", t)
    t = re.sub(r"(?:n[°ºo]|N[°º]) ?(?=\d)|#(?=\d)", "numéro ", t)
    t = re.sub(r"(?<!\w)[x×](?=\d)", "fois ", t)
    t = re.sub(r"(?<=\d) ?[x×] ?(?=\d)", " par ", t)
    t = re.sub(r"(?<=\d) ?[x×](?!\w)", " fois", t)
    t = re.sub(r"(?<!\w)1(ers?|ères?|res?)(?!\w)", lambda m: ordinal(1, "r" in m[1] and m[1][0] != "e") + ("s" if m[1][-1] == "s" else ""), t)
    t = re.sub(r"(?<![\w.,])(\d{1,6})(?:èmes?|emes?|es?|nde?s?)(?!\w)",
               lambda m: ordinal(int(m[1]), False) if int(m[1]) else m[0], t)
    t = re.sub(r"(?<!\w)0\d(?:[ .]\d\d){4}(?!\w)", lambda m: ", ".join(integer(p) for p in re.split("[ .]", m[0])), t)  # phone
    t = re.sub(r"(?<=[^\W\d_])-?(?=\d)", " ", t)  # Q4, GPT-4
    t = re.sub(r"(?<=\d)-?(?=[^\W\d_])", " ", t)
    t = re.sub(r"(?<!\d)\d+(?:\.\d+)+(?!\d)", lambda m: " point ".join([integer(m[0].split(".")[0]), *map(fraction, m[0].split(".")[1:])]), t)
    t = re.sub(r"(?<!\d)(\d+),(\d+)(?!\d)", lambda m: f"{integer(m[1])} virgule {fraction(m[2])}", t)
    t = re.sub(r"\d+", lambda m: f" {integer(m[0], bool(FEMININE.match(m.string, m.end())))} ", t)
    return "".join(f" {UNITS[int(unicodedata.digit(c, 0))]} " if c.isnumeric() and not c.isalpha() else c for c in t)


SIGNS = ((r"[≈~]\s*(?=[\d-])", "environ "), (r"(?:≤|<=)\s*(?=\d)", "au plus "), (r"(?:≥|>=)\s*(?=\d)", "au moins "),
         (r"<\s*(?=\d)", "moins de "), (r">\s*(?=\d)", "plus de "), (r"\s*±\s*", " plus ou moins "), (r"\s&\s", " et "),
         (r"\s=\s", " égale "), (r"\s\+\s", " plus "))
SHORT = ((r"\betc\.(?=\s+[A-ZÀ-Ý]|\s*$)", "et cetera."), (r"\betc\b\.?", "et cetera"), (r"\b(?:p\.|par) ex\.", "par exemple"),
         (r"\bex\.(?= )", "exemple"), (r"\bc\.-à-d\.", "c'est-à-dire"), (r"\benv\.(?= )", "environ"))


def normalise(t):
    """French text without digits nor symbols."""
    t = re.sub(r"[\u00a0\u202f\u2009]", " ", t).replace("μ", "µ").replace("’", "'")
    for pat, said in SHORT:
        t = re.sub(pat, said, t)
    t = re.sub(r"(?<![\d.,/:-])[1-9]\d{0,2}(?: \d{3})+(?![\d/:])", lambda m: m[0].replace(" ", ""), t)  # 12 500
    t = times(dates(t))
    # ranges: 5-10, 5 – 10 (before the units: 5-10 min)
    t = re.sub(r"(?<![\w.,/-])(\d+(?:[.,]\d+)?)(?:-| ?[–—] ?)(\d+(?:[.,]\d+)?)(?![\d-])(?![A-Za-z]*-\w)", r"\1 à \2", t)
    for pat, said in SIGNS:
        t = re.sub(pat, said, t)
    t = re.sub(r"(?<![\w.,/])(\d+(?:[.,]\d+)?)/(\d+(?:[.,]\d+)?)(?![\w/]|[.,]\d)",  # 3/4; 21,5/24 Go
               lambda m: not re.match(rf" ?(?:{_alt})(?!\w)", t[m.end():m.end() + 8]) and FRACTIONS.get((m[1], m[2])) or f"{m[1]} sur {m[2]}", t)
    t = re.sub(r"(?<![\w)])[-−] ?(?=\d)", " moins ", t)
    t = re.sub(r"(?<![\w)])\+ ?(?=\d)", " plus ", t)
    t = numbers(units(t))
    t = re.sub(r"\s?%", " pour cent", t)
    t = re.sub(r"(?<=\w)\.(?=[a-z][a-z0-9]{0,5}\b)", " point ", t)  # app.js, example.com
    t = re.sub(r"\s[–—-]\s", ", ", t)
    t = re.sub(r"(?<=\w)/(?=\w)", ", ", t)
    t = "".join(c if c.isalpha() or unicodedata.category(c) == "Mn" or c in " .,;:!?…'-«»\"()" else " " for c in t)
    return re.sub(r"\s+", " ", re.sub(r" +(?=[,.…)])", "", t)).strip()
