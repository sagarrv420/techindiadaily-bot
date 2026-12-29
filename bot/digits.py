"""Numbers as a viewer should READ them: "three point six three crore rupees" -> "₹3.63 crore", "January seventh" -> "January 7".

The voice needs numbers in words, and that wording kept ending up in headlines, captions and the words under the headline
("THREE POINT SIX THREE CRORE RUPEES STOLEN", 28 Dec 2026; audit for Sagar, 2026-12-29). The spoken line itself never changes.
A number that can't be read with certainty stays as it was written.
"""
import re

from factcheck import _BIG, _SPOKEN, _TENS, _UNITS, _WORD, spoken_number

_SIGN = {"rupees": "₹", "euro": "€", "euros": "€", "dollar": "$", "dollars": "$"}  # not pounds: they are also a weight
_FIGURE = r"\d[\d,]*(?:\.\d+)?(?:\s+(?:thousand|lakh|crore|million|billion))?"
_ORD = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
                                   "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split(), 1)}
_ORD.update({f"twenty {w}": 20 + n for w, n in list(_ORD.items())[:9]}, thirtieth=30, **{"thirty first": 31})
_ORDS = "|".join(sorted((w.replace(" ", r"[\s-]+") for w in _ORD), key=len, reverse=True))
_MONTH = "January|February|March|April|May|June|July|August|September|October|November|December"
_FIND = re.compile(
    rf"\b(?P<month>{_MONTH})\s+(?P<day>(?i:{_ORDS}))\b"
    rf"|\b(?P<day2>(?i:{_ORDS}))\s+(?:of\s+)?(?P<month2>{_MONTH})\b"
    rf"|\b(?i:twenty[\s-]+twenty)[\s-]+(?P<year>(?i:{'|'.join(list(_UNITS)[1:10])}))\b"
    rf"|(?<![\w₹$€.,-])(?P<num>{_SPOKEN.pattern}|(?i:{_WORD})\b|{_FIGURE})\s+(?P<unit>(?i:rupees|euros?|dollars?|percent|per\s+cent))\b(?!-)"
    rf"|(?P<plain>{_SPOKEN.pattern})", re.I)


def _indian(n):
    """134999 -> 1,34,999"""
    s = str(n)
    return s if len(s) < 4 else re.sub(r"(?<=\d)(?=(?:\d\d)+$)", ",", s[:-3]) + "," + s[-3:]


def _shown(m):
    g = m.groupdict()
    day = g["day"] or g["day2"]
    if day:
        n = _ORD[" ".join(re.split(r"[\s-]+", day.lower()))]
        # months match any case, but "may first" in a sentence is not a date
        month = g["month"] or g["month2"]
        return m.group(0) if month[0].islower() else f"{month} {n}" if g["month"] else f"{n} {month}"
    if g["year"]:
        return f"202{_UNITS[g['year'].lower()]}"
    if g["plain"]:
        return spoken_number(g["plain"]) or m.group(0)
    num, unit = g["num"], g["unit"].lower()
    if not num[0].isdigit():
        if num.lower() in _BIG or num.lower() in ("hundred", "point"):
            return m.group(0)  # "crore rupees" alone is no figure
        num = spoken_number(num)
    if not num:
        return m.group(0)
    if unit.startswith("per"):
        return num + "%"
    if unit == "rupees" and re.fullmatch(r"[\d,]+", num):
        num = _indian(int(num.replace(",", "")))
    return _SIGN[unit] + num


def parts(text):
    """[(as shown, as written)]; joined, the first halves are the text for the screen."""
    out, at = [], 0
    for m in _FIND.finditer(text or ""):
        shown = _shown(m)
        if shown != m.group(0):
            out += [(text[at:m.start()],) * 2, (shown, m.group(0))]
            at = m.end()
    return [p for p in out + [((text or "")[at:],) * 2] if p[1]]


def on_screen(text):
    return "".join(p[0] for p in parts(text))


def timed_words(text):
    """[(word as shown, letters the voice needs for it)], so a caption that shows "₹3.63 crore" stays up while
    "three point six three crore rupees" is being said."""
    out, glued = [], False
    for shown, said in parts(text):
        words = shown.split()
        for i, w in enumerate(words):
            size = len(w) if shown == said else len(said) / len(words)
            if i == 0 and glued and not shown[0].isspace():  # the comma right after a number
                out[-1] = (out[-1][0] + w, out[-1][1] + size)
            else:
                out.append((w, size))
        glued = bool(words) and not shown[-1].isspace() or (not words and glued and not shown)
    return out
