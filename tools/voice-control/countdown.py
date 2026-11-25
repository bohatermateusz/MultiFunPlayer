"""A countdown said by voice (user, 2026-11-25): "odlicz 45 minut" starts it, "ile zostało" tells the time left,
"anuluj odliczanie" stops it; when it runs out she says "Już możesz wąchać, skarbie."

The words are read here, not by the matcher: the matcher's normalize() turns the digits 1-8 into words and has no
numbers above eight, and a duration can be said in many ways ("45 minut", "czterdzieści pięć minut", "godzinę i
kwadrans", "pół godziny", "1,5 godziny")."""
import re
import unicodedata

DONE_LINE = {"pl": "Już możesz wąchać, skarbie.", "en": "You may sniff now, sweetheart."}
# when it runs out she says it twice, REMINDER_GAP seconds apart
DONE_LINES = {"pl": ["Skarbie, odliczanie się skończyło. Już możesz wąchać, skarbie.",
                     "Przypominam, skarbie: czas minął. Już możesz wąchać, skarbie."],
              "en": ["Sweetheart, the countdown is over. You may sniff now, sweetheart.",
                     "A reminder, sweetheart: time is up. You may sniff now, sweetheart."]}
REMINDER_GAP = 300.0      # 5 minutes after the first one (user, 2026-11-25)
QUIET_SECONDS = 10.0      # after a countdown line no narration / nudge / scene line for this long


def _plain(text):
    text = (text or "").lower().replace("ł", "l")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = re.sub(r"(\d)[,.](\d)", r"\1.\2", text)              # "1,5 godziny"
    text = re.sub(r"(\d)-?(minut|min|godzin|sekund)", r"\1 \2", text)   # "45-minutowe", "45min"
    text = re.sub(r"\.(?!\d)", " ", text)                        # a full stop, not a decimal point
    return " ".join(re.sub(r"[^a-z0-9.]+", " ", text).split())


# a trigger word must be there: "45 minut" alone is talk, not an order
START = re.compile(r"\b(odlicz\w*|licznik\w*|minutnik\w*|timer\w*|stoper\w*|zegar\w*|nastaw\w*|count\s*down|countdown)\b")
STOP = re.compile(r"\b(anuluj\w*|zatrzymaj\w*|stop|wylacz\w*|skasuj\w*|przerwij\w*|koniec|cancel|stop)\b")
QUERY = re.compile(r"\bile\b.*\b(zostal\w*|jeszcze|minut\w*|czasu)\b|\bhow (much|long)\b")

UNITS = (
    (re.compile(r"^(godzin|godzina|godziny|godzine|godz|h|hours?)$"), 3600),
    (re.compile(r"^(minut|minuta|minuty|minute|minutowe|minutowy|minutowa|min|minutes?|mins?)$"), 60),
    (re.compile(r"^(sekund|sekunda|sekundy|sekunde|sek|s|seconds?|secs?)$"), 1),
)

ONES = {"zero": 0, "jeden": 1, "jedna": 1, "jedno": 1, "dwa": 2, "dwie": 2, "trzy": 3,
        "cztery": 4, "piec": 5, "szesc": 6, "siedem": 7, "osiem": 8, "dziewiec": 9,
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
TEENS = {"dziesiec": 10, "jedenascie": 11, "dwanascie": 12, "trzynascie": 13, "czternascie": 14, "pietnascie": 15,
         "szesnascie": 16, "siedemnascie": 17, "osiemnascie": 18, "dziewietnascie": 19,
         "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
TENS = {"dwadziescia": 20, "trzydziesci": 30, "czterdziesci": 40, "piecdziesiat": 50, "szescdziesiat": 60,
        "siedemdziesiat": 70, "osiemdziesiat": 80, "dziewiecdziesiat": 90}
HUNDREDS = {"sto": 100, "dwiescie": 200}
HALF = {"pol": 0.5, "polowe": 0.5, "half": 0.5, "poltorej": 1.5, "poltora": 1.5}


def _number(tokens, i):
    """-> (value, next index) for a number that starts at tokens[i], or (None, i)"""
    t = tokens[i]
    if re.fullmatch(r"\d+(\.\d+)?", t):
        return float(t), i + 1
    if t in HALF:
        return HALF[t], i + 1
    value, j = 0, i
    if j < len(tokens) and tokens[j] in HUNDREDS:
        value += HUNDREDS[tokens[j]]; j += 1
    if j < len(tokens) and tokens[j] in TENS:
        value += TENS[tokens[j]]; j += 1
        if j < len(tokens) and tokens[j] in ONES:
            value += ONES[tokens[j]]; j += 1
    elif j < len(tokens) and tokens[j] in TEENS:
        value += TEENS[tokens[j]]; j += 1
    elif j < len(tokens) and tokens[j] in ONES:
        value += ONES[tokens[j]]; j += 1
    return (float(value), j) if j > i else (None, i)


def _unit(token):
    for pattern, seconds in UNITS:
        if pattern.match(token):
            return seconds
    return None


def duration(text):
    """the time said in the text, in seconds, or None: "45 minut", "godzinę i kwadrans", "pół godziny", "1.5 h"..."""
    tokens = _plain(text).split()
    total, found, i = 0.0, False, 0
    while i < len(tokens):
        t = tokens[i]
        if t in ("kwadrans", "kwadransa"):
            total += 15 * 60; found = True; i += 1; continue
        if t in ("pol", "poltorej", "poltora") and i + 1 < len(tokens) and tokens[i + 1] == "do":
            i += 1; continue
        value, j = _number(tokens, i)
        if value is not None and j < len(tokens) and _unit(tokens[j]):
            total += value * _unit(tokens[j]); found = True; i = j + 1; continue
        unit = _unit(t) if t not in ("s",) else None
        if unit and t in ("godzina", "godzine", "minuta", "minute", "hour", "minute"):
            total += unit; found = True                 # "godzinę" = one hour, "minutę" = one minute
            i += 1; continue
        i += 1
    return int(round(total)) if found and total > 0 else None


def parse(text):
    """-> ("start", seconds) | ("stop", None) | ("query", None) | None"""
    plain = _plain(text)
    if not plain:
        return None
    countdown_word = START.search(plain) or re.search(r"\bodliczani\w*\b", plain)
    if countdown_word and STOP.search(plain):
        return ("stop", None)
    if START.search(plain):
        seconds = duration(plain)
        if seconds:
            return ("start", seconds)
    if QUERY.search(plain):
        return ("query", None)
    return None


def her_words(text):
    """her own countdown lines ("Odliczam 45 minut, skarbie.", "Odliczanie zatrzymane") heard back by the microphone"""
    return bool(re.search(r"\bodliczam\b|\bodliczanie (zatrzymane|ruszylo|sie skonczylo)\b|\bcounting down\b|"
                          r"\bcountdown (stopped|has started|is over)\b", _plain(text)))


def spoken(seconds, language="pl"):
    """how she says a span of time: "45 minut", "godzinę i 5 minut", "2 minuty", "30 sekund" """
    seconds = max(0, int(round(seconds)))
    if language == "en":
        h, m = divmod((seconds + 59) // 60 if seconds >= 60 else 0, 60)
        if seconds < 60:
            return f"{seconds} seconds"
        parts = ([f"{h} hour" + ("s" if h > 1 else "")] if h else []) + ([f"{m} minute" + ("s" if m > 1 else "")] if m else [])
        return " and ".join(parts)
    if seconds < 60 or (seconds < 120 and seconds % 60):
        return f"{seconds} " + _pl(seconds, "sekundę", "sekundy", "sekund")
    minutes = (seconds + 59) // 60 if seconds % 60 > 30 else seconds // 60
    h, m = divmod(minutes, 60)
    parts = []
    if h:
        parts.append("godzinę" if h == 1 else f"{h} " + _pl(h, "godzinę", "godziny", "godzin"))
    if m:
        parts.append("minutę" if m == 1 and not h else f"{m} " + _pl(m, "minutę", "minuty", "minut"))
    return " i ".join(parts)


def _pl(n, one, few, many):
    if n == 1:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many
