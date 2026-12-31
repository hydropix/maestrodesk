"""English: numbers, times, dates, percentages and units in full letters (module speak). `normalise` leaves no digit."""
import re
import unicodedata

UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
MONTHS = "January February March April May June July August September October November December".split()
MONTH = "|".join(MONTHS)
MON = {m[:3]: m for m in MONTHS} | {"Sept": "September"}

# symbol: (singular, plural)
UNIT = {
    "%": ("percent", "percent"), "‰": ("per thousand", "per thousand"),
    "kB": ("kilobyte", "kilobytes"), "KB": ("kilobyte", "kilobytes"), "ko": ("kilobyte", "kilobytes"), "Ko": ("kilobyte", "kilobytes"),
    "MB": ("megabyte", "megabytes"), "Mo": ("megabyte", "megabytes"), "GB": ("gigabyte", "gigabytes"), "Go": ("gigabyte", "gigabytes"),
    "TB": ("terabyte", "terabytes"), "To": ("terabyte", "terabytes"),
    "KiB": ("kibibyte", "kibibytes"), "MiB": ("mebibyte", "mebibytes"), "GiB": ("gibibyte", "gibibytes"),
    "kb": ("kilobit", "kilobits"), "Mb": ("megabit", "megabits"), "Gb": ("gigabit", "gigabits"),
    "Mbps": ("megabit per second", "megabits per second"), "Gbps": ("gigabit per second", "gigabits per second"),
    "µs": ("microsecond", "microseconds"), "ms": ("millisecond", "milliseconds"), "s": ("second", "seconds"), "sec": ("second", "seconds"),
    "min": ("minute", "minutes"), "mins": ("minute", "minutes"), "h": ("hour", "hours"), "hr": ("hour", "hours"), "hrs": ("hour", "hours"),
    "d": ("day", "days"),
    "km": ("kilometer", "kilometers"), "m": ("meter", "meters"), "cm": ("centimeter", "centimeters"), "mm": ("millimeter", "millimeters"),
    "µm": ("micrometer", "micrometers"), "nm": ("nanometer", "nanometers"), "ft": ("foot", "feet"), "mph": ("mile per hour", "miles per hour"),
    "m²": ("square meter", "square meters"), "km²": ("square kilometer", "square kilometers"), "m³": ("cubic meter", "cubic meters"),
    "kg": ("kilo", "kilos"), "g": ("gram", "grams"), "mg": ("milligram", "milligrams"), "lb": ("pound", "pounds"), "lbs": ("pound", "pounds"),
    "L": ("liter", "liters"), "l": ("liter", "liters"), "ml": ("milliliter", "milliliters"),
    "W": ("watt", "watts"), "kW": ("kilowatt", "kilowatts"), "kWh": ("kilowatt hour", "kilowatt hours"), "Wh": ("watt hour", "watt hours"),
    "V": ("volt", "volts"), "mA": ("milliamp", "milliamps"), "mAh": ("milliamp hour", "milliamp hours"), "dB": ("decibel", "decibels"),
    "Hz": ("hertz", "hertz"), "kHz": ("kilohertz", "kilohertz"), "MHz": ("megahertz", "megahertz"), "GHz": ("gigahertz", "gigahertz"),
    "°C": ("degree", "degrees"), "°F": ("degree Fahrenheit", "degrees Fahrenheit"), "°": ("degree", "degrees"),
    "€": ("euro", "euros"), "EUR": ("euro", "euros"), "$": ("dollar", "dollars"), "USD": ("dollar", "dollars"),
    "£": ("pound", "pounds"), "GBP": ("pound", "pounds"),
    "k": ("thousand", "thousand"), "K": ("thousand", "thousand"), "M": ("million", "million"), "B": ("billion", "billion"), "bn": ("billion", "billion"),
    "px": ("pixel", "pixels"), "Mpx": ("megapixel", "megapixels"), "MP": ("megapixel", "megapixels"), "pt": ("point", "points"), "pts": ("point", "points"),
    "fps": ("frame per second", "frames per second"), "tok": ("token", "tokens"),
}
PER = {"s": "second", "sec": "second", "min": "minute", "h": "hour", "hr": "hour", "d": "day", "day": "day", "week": "week", "month": "month",
       "year": "year", "kg": "kilo", "m²": "square meter", "MB": "megabyte", "GB": "gigabyte", "tok": "token", "km": "kilometer"}
CURRENCY = {"$": "dollar", "€": "euro", "£": "pound"}
SCALE = {"k": "thousand", "K": "thousand", "M": "million", "m": "million", "B": "billion", "bn": "billion"}
_alt = "|".join(re.escape(u) for u in sorted(UNIT, key=len, reverse=True))
_per = "|".join(re.escape(u) for u in sorted(PER, key=len, reverse=True))
WITH_UNIT = re.compile(rf"(?<![\w.,])(\d+)(?:\.(\d+))? ?({_alt})(?: ?/ ?({_per}))?(?!\w)")
FRACTIONS = {("1", "2"): "one half", ("1", "3"): "one third", ("2", "3"): "two thirds", ("1", "4"): "one quarter", ("3", "4"): "three quarters"}


def below_1000(n):
    h, r = divmod(n, 100)
    out = [UNITS[h] + " hundred"] if h else []
    if r >= 20:
        out.append(TENS[r // 10] + (f"-{UNITS[r % 10]}" if r % 10 else ""))
    elif r or not h:
        out.append(UNITS[r])
    return " ".join(out)


def cardinal(n):
    if n < 1000:
        return below_1000(n)
    out = []
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        q, n = divmod(n, size)
        if q:
            out.append(f"{below_1000(q)} {name}")
    if n:
        out.append(below_1000(n))
    return " ".join(out)


def digits(s):
    return " ".join(UNITS[int(c)] for c in s)


def integer(s):
    """Digits as written -> words; one by one for a code (leading zero, more than 11 digits)."""
    return digits(s) if (len(s) > 1 and s[0] == "0") or len(s) > 11 else cardinal(int(s))


def number(whole, part):
    return integer(whole) + (f" point {digits(part)}" if part else "")


def ordinal(n):
    head, sep, last = re.fullmatch(r"(?:(.*)([ -]))?(\w+)", cardinal(n)).groups()
    last = ORDINALS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return f"{head}{sep}{last}" if head else last


def year(n):
    """2026 -> twenty twenty-six, 1905 -> nineteen oh five, 2005 -> two thousand five."""
    a, b = divmod(n, 100)
    if not 1100 <= n <= 2099 or 2000 <= n < 2010:
        return cardinal(n)
    return f"{cardinal(a)} " + ("hundred" if b == 0 else f"oh {UNITS[b]}" if b < 10 else cardinal(b))


def _date(d, m, y=None):
    if not (1 <= d <= 31 and 1 <= m <= 12):
        return None
    return f"{MONTHS[m - 1]} {ordinal(d)}" + (f", {year(y)}" if y else "")


def dates(t):
    def iso(m):
        return (_date(int(m[3]), int(m[2]), int(m[1])) or m[0]) + (" at " if m[4] else "")
    t = re.sub(r"(?<![\d-])(\d{4})-(\d\d)-(\d\d)(?![\d-])(?:([T ])(?=\d\d:\d\d))?", iso, t)

    def full(m):  # day first, as the desk writes them; month first when only that is a date
        a, b, y = int(m[1]), int(m[2]), int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return _date(a, b, y) or _date(b, a, y) or m[0]
    t = re.sub(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4}|\d\d)(?![\d/])", full, t)

    def short(m):  # 30/12 is a date, 10/12 a score unless a word says otherwise
        a, b = int(m[2]), int(m[3])
        if not (m[1] or "0" in (m[2][0], m[3][0]) or a > b):
            return m[0]
        w = _date(a, b) or _date(b, a)
        return (m[1] or "") + w if w else m[0]
    t = re.sub(r"(\b(?:on|since|until|till|before|after|by|from|(?:mon|tues|wednes|thurs|fri|satur|sun)day,?) )?"
               r"(?<![\d/,.])(\d\d)/(\d\d)(?![\d/]|[.,]\d)", short, t, flags=re.I)

    def named(m):  # December 31, 2026 / Dec 31st
        d = int(m[2])
        return f"{MON.get(m[1], m[1])} {ordinal(d)}" + (f", {year(int(m[3]))}" if m[3] else "") if 1 <= d <= 31 else m[0]
    mon = rf"({MONTH}|{'|'.join(sorted(MON, key=len, reverse=True))})\.?"
    t = re.sub(rf"\b{mon} (\d{{1,2}})(?:st|nd|rd|th)?(?:,? (\d{{4}}))?(?![\w:]|[.,/]\d)", named, t)

    def day_first(m):  # 31 December 2026
        d = int(m[1])
        return f"{ordinal(d)} of {MON.get(m[2], m[2])}" + (f", {year(int(m[3]))}" if m[3] else "") if 1 <= d <= 31 else m[0]
    return re.sub(rf"(?<![\w.,/:])(\d{{1,2}})(?:st|nd|rd|th)? {mon}(?:,? (\d{{4}}))?(?!\w|[.,/:]\d)", day_first, t)


def times(t):
    def clock(m):
        h, mn, half = int(m[1]), int(m[2] or 0), (m[4] or "").lower()
        if half and h > 12:
            half = ""
        said = f" {'PM' if h >= 12 else 'AM'}" if not half else f" {half[0].upper()}M"
        if h % 24 in (0, 12) and not mn and not m[3] and not half:
            return "midnight" if h % 24 == 0 else "noon"
        mins = "" if not mn else f" oh {UNITS[mn]}" if mn < 10 else f" {cardinal(mn)}"
        secs = f" and {cardinal(int(m[3]))} second{'s' if int(m[3]) != 1 else ''}" if m[3] and int(m[3]) else ""
        return cardinal(h % 12 or 12) + mins + said + secs
    t = re.sub(r"(?<![\d:.,])([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?(?: ?([ap])(?:\.m\b(?:\.(?=,|\s+(?-i:[a-z])))?|m\b))?(?![\d:])", clock, t, flags=re.I)
    t = re.sub(r"(?<![\w:.,-])(1[0-2]|[1-9])()() ?([ap])(?:\.m\b(?:\.(?=,|\s+(?-i:[a-z])))?|m\b)", clock, t, flags=re.I)
    return re.sub(r"(?<![\w.,])(\d{1,2}) ?h ?([0-5]\d)(?: ?min\b)?(?!\w|[.,]\d| ?(?:%|[KMGT]B\b|m?s\b))",  # 1h30: a duration
                  lambda m: f"{integer(m[1])} hour{'s' if int(m[1]) != 1 else ''}" + (f" {cardinal(int(m[2]))}" if int(m[2]) else ""), t)


def units(t):
    def money(m):
        n, cents = int(m[2]), m[3]
        many = "s" if n != 1 or cents or m[4] else ""
        if m[4]:
            return f"{number(m[2], cents)} {SCALE[m[4]]} {CURRENCY[m[1]]}s"
        if cents and len(cents) == 2 and n:
            return f"{integer(m[2])} {CURRENCY[m[1]]}{'s' if n != 1 else ''}" + (f" {cardinal(int(cents))}" if int(cents) else "")
        return f"{number(m[2], cents)} {CURRENCY[m[1]]}{many}"
    t = re.sub(r"([$€£]) ?(\d+)(?:\.(\d+))?(?: ?(bn|[kKMmB])\b)?(?![\d.,]*\w)", money, t)
    t = re.sub(r"(?<![\w.,])(\d+)(?:\.(\d+))? ?(bn|[kKMB])?([€£])(?!\w)", lambda m: money((m[0], m[4], m[1], m[2], m[3])), t)

    def unit(m):
        one, many = UNIT[m[3]]
        return f"{number(m[1], m[2])} {one if m[1] == '1' and not m[2] else many}{' per ' + PER[m[4]] if m[4] else ''}"
    return WITH_UNIT.sub(unit, t)


def numbers(t):
    t = re.sub(r"(?<!\w)[vV](?=\d)", "version ", t)
    t = re.sub(r"\b(?:[Nn]o\.|[Nn][°º]) ?(?=\d)|#(?=\d)", "number ", t)
    t = re.sub(r"(?<!\w)[x×](?=\d)", "times ", t)
    t = re.sub(r"(?<=\d) ?[x×] ?(?=\d)", " by ", t)
    t = re.sub(r"(?<=\d) ?[x×](?!\w)", " times", t)
    t = re.sub(r"(?<![\w.,])(\d{1,6})(?:st|nd|rd|th)(?!\w)", lambda m: ordinal(int(m[1])), t)
    t = re.sub(r"(?<=[^\W\d_])-?(?=\d)", " ", t)  # Q4, GPT-4
    t = re.sub(r"(?<=\d)-?(?=[^\W\d_])", " ", t)
    t = re.sub(r"(?<!\d)\d+(?:\.\d+){2,}(?!\d)", lambda m: " point ".join(map(integer, m[0].split("."))), t)
    t = re.sub(r"(?<!\d)(\d+)\.(\d+)(?!\d)", lambda m: number(m[1], m[2]), t)
    t = re.sub(r"(?<![\d.,])(?<!by )(?:19\d\d|20[1-9]\d)(?![\d,]\d| by )", lambda m: f" {year(int(m[0]))} ", t)  # in 2026
    t = re.sub(r"\d+", lambda m: f" {integer(m[0])} ", t)
    return "".join(f" {UNITS[int(unicodedata.digit(c, 0))]} " if c.isnumeric() and not c.isalpha() else c for c in t)


SIGNS = ((r"[≈~]\s*(?=[\d$€£-])", "about "), (r"(?:≤|<=)\s*(?=[\d$€£])", "at most "), (r"(?:≥|>=)\s*(?=[\d$€£])", "at least "),
         (r"<\s*(?=[\d$€£])", "less than "), (r">\s*(?=[\d$€£])", "more than "), (r"\s*±\s*", " plus or minus "), (r"\s&\s", " and "),
         (r"\s=\s", " equals "), (r"\s\+\s", " plus "))
SHORT = ((r"\betc\.(?=\s+[A-Z]|\s*$)", "et cetera."), (r"\betc\b\.?", "et cetera"), (r"\be\.g\.,?", "for example"), (r"\bi\.e\.,?", "that is"),
         (r"\bvs\b\.?", "versus"), (r"\bapprox\.", "about"), (r"(?<!\w)w/o(?!\w)", "without"), (r"(?<!\w)w/(?=\s)", "with"))


def normalise(t):
    """English text without digits nor symbols."""
    t = re.sub(r"[\u00a0\u202f\u2009]", " ", t).replace("μ", "µ").replace("’", "'")
    for pat, said in SHORT:
        t = re.sub(pat, said, t)
    t = re.sub(r"(?<![\d.,/:-])[1-9]\d{0,2}(?:,\d{3})+(?![\d/:]|,\d)", lambda m: m[0].replace(",", ""), t)  # 12,500
    t = re.sub(r"(?<![\w.,])(1[1-9][2-9]0|20[2-9]0)s(?!\w)", lambda m: re.sub(r"y$", "ies", year(int(m[1]))), t)  # the 1990s
    t = times(dates(t))
    t = re.sub(r"([$€£])(\d+(?:\.\d+)?) ?[-–] ?\1?(\d+(?:\.\d+)?)(?![\w-]|[.,]\d)",  # $5-10
               lambda m: f"{m[2]} to {m[3]} {CURRENCY[m[1]]}s", t)
    # ranges: 5-10, 5 – 10 (before the units: 5-10 min)
    t = re.sub(r"(?<![\w.,/-])([$€£]?\d+(?:\.\d+)?)(?:-| ?[–—] ?)([$€£]?\d+(?:\.\d+)?)(?![\d-])(?![A-Za-z]*-\w)", r"\1 to \2", t)
    for pat, said in SIGNS:
        t = re.sub(pat, said, t)
    t = re.sub(r"(?<![\w.,/])24/7(?![\w/])", "twenty-four seven", t)
    t = re.sub(r"(?<![\w.,/])(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)(?![\w/]|[.,]\d)",  # 3/4; 21.5/24 GB
               lambda m: not re.match(rf" ?(?:{_alt})(?!\w)", t[m.end():m.end() + 8]) and FRACTIONS.get((m[1], m[2])) or f"{m[1]} out of {m[2]}", t)
    t = re.sub(r"(?<![\w)])[-−] ?(?=[\d$€£])", " minus ", t)
    t = re.sub(r"(?<![\w)])\+ ?(?=[\d$€£])", " plus ", t)
    t = re.sub(r"(?<=\d)-(?=(?:minute|hour|day|week|month|year|second|page|line|step|point|bit|core)s?\b)", " ", t)  # a 5-minute test
    t = numbers(units(t))
    t = re.sub(r"\s?%", " percent", t)
    t = re.sub(r"(?<=\w)\.(?=[a-z][a-z0-9]{0,5}\b)", " dot ", t)  # app.js, example.com
    t = re.sub(r"\s[–—-]\s", ", ", t)
    t = re.sub(r"(?<=\w)/(?=\w)", ", ", t)
    t = "".join(c if c.isalpha() or unicodedata.category(c) == "Mn" or c in " .,;:!?…'-«»\"()“”" else " " for c in t)
    return re.sub(r"\s+", " ", re.sub(r" +(?=[,.…)])", "", t)).strip()
