"""Score reel hooks (the on-screen headline of the first 2 seconds) and pick the best of several.

Adapted from hookscore.py in github.com/Jakeschincariol/instagram-agent-skill (MIT, see bot/THIRD_PARTY.md),
retuned for our news hooks: 3-8 words of big on-screen text, ₹ / crore / lakh / specs count as concrete.
A question is used only when every option is one: 48 of the first 53 reels opened with a question and people left after
about 3 seconds, so hooks now state the fact (Sagar, 2026-12-27). Five checks, 0-100 each:
  LENGTH       3-8 words, under ~45 characters (two lines of big text)
  SPECIFICITY  numbers, ₹ amounts, dates, names
  STAKES       something at stake: cut, ban, leak, free, first, a price...
  FRONTLOAD    the interesting word is in the first 3-4 words; no "So", "Big news", "Today"
  NOT VAGUE    no empty hooks ("Big news!", "X moves closer", "You won't believe")
The author's own test: good at catching bad hooks, cannot tell which of two good hooks will travel.
So we use it only to choose among the writer's own options, and never block a draft on it.
"""
import re, statistics

WORD_RE = re.compile(r"[A-Za-z0-9₹$%'’.,-]+")
NUMBER_RE = re.compile(r"[₹$€]\s?\d|\d")
PROPER_RE = re.compile(r"^(?:[A-Za-z0-9]*[A-Z][A-Za-z0-9]*)(?:'s)?$")  # a token with a capital: Google, ISRO, iPhone, OpenAI
COMMON_CAPS = {"the", "a", "an", "is", "are", "your", "you", "why", "how", "what", "this", "these", "it", "its", "no",
               "now", "new", "big", "can", "will", "did", "does", "do", "who", "when", "only", "just", "but", "and"}
CONCRETE_WORDS = {"crore", "lakh", "rupees", "million", "billion", "percent", "gb", "tb", "mah", "mp", "hz",
                  "5g", "6g", "india", "indian", "indians", "today", "tomorrow", "monday", "tuesday", "wednesday",
                  "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april", "may",
                  "june", "july", "august", "september", "october", "november", "december", "half", "double", "twice"}
STAKES = {"cut", "cuts", "drop", "drops", "crash", "ban", "banned", "bans", "leak", "leaked", "leaks", "free",
          "first", "only", "never", "no", "not", "end", "ends", "dead", "killed", "kills", "replace", "replaces",
          "beats", "beat", "vs", "versus", "cheaper", "costlier", "hike", "fine", "fined", "lost", "loses",
          "fail", "failed", "hacked", "breach", "stolen", "warning", "risk", "secret", "finally", "record",
          "biggest", "fastest", "cheapest", "launch", "launched", "launches", "shut", "shuts", "delay",
          "delayed", "layoffs", "fired", "sued", "lawsuit", "illegal", "your", "you", "but", "now", "just",
          "bad", "worse", "worst", "wrong", "problem", "down", "outage", "scam", "fraud", "warns"}
WEAK_OPENERS = ("so ", "ok ", "okay ", "hey", "hi ", "hello", "today ", "basically", "big news", "breaking news",
                "in a ", "in this", "there is", "there are", "this is", "it is", "the latest", "an update", "news:")
VAGUE = re.compile(r"(?i)\b(?:big news|huge news|moves? closer|game.?changer|you won'?t believe|stop scrolling|"
                   r"watch till the end|here'?s why|everything you need|all you need to know|explained)\b")


def _words(text):
    return WORD_RE.findall(re.sub(r"(?<=\d),(?=\d)", "", text))


def _propers(text):
    return {t.strip(".,?!:;") for t in _words(text)
            if PROPER_RE.match(t.strip(".,?!:;")) and t.strip(".,?!:;").lower() not in COMMON_CAPS}


def _clamp(n):
    return max(0.0, min(100.0, n))


def check_length(text):
    n, chars = len(_words(text)), len(text.strip())
    score = 100.0 if 3 <= n <= 8 else (60.0 if n < 3 else _clamp(100 - (n - 8) * 15))
    if chars > 45:
        score -= min(40, (chars - 45) * 2)
    return _clamp(score)


def check_specificity(text):
    low = [w.lower().strip(".,'’") for w in _words(text)]
    hits = (1 if NUMBER_RE.search(text) else 0) + len(_propers(text)) + sum(w in CONCRETE_WORDS for w in low)
    if "₹" in text:
        hits += 1
    return 15.0 if hits == 0 else _clamp(45 + hits * 25)


def check_stakes(text):
    low = [w.lower().strip(".,'’") for w in _words(text)]
    n = len({w for w in low if w in STAKES}) + ("₹" in text)
    return {0: 25.0, 1: 70.0}.get(n, 100.0)


def check_frontload(text):
    w = _words(text)
    if not w:
        return 0.0
    low = text.strip().lower()
    penalty = 35 if low.startswith(WEAK_OPENERS) else 0
    names = _propers(text)
    pos = next((i for i, t in enumerate(w)
                if NUMBER_RE.search(t) or t.lower().strip(".,?!") in STAKES or t.strip(".,?!:;") in names), None)
    base = 30.0 if pos is None else (100.0 if pos <= 2 else 75.0 if pos <= 4 else 45.0)
    return _clamp(base - penalty)


def check_not_vague(text):
    return 20.0 if VAGUE.search(text) else 100.0


CHECKS = {"LENGTH": check_length, "SPECIFICITY": check_specificity, "STAKES": check_stakes,
          "FRONTLOAD": check_frontload, "NOT VAGUE": check_not_vague}


def score(hook):
    """(overall 0-100, {check: score}). The weakest check pulls the total down, as in the original."""
    parts = {k: f(hook) for k, f in CHECKS.items()}
    vals = list(parts.values())
    flags = 15 if re.search(r"(?:^|\s)#\w+|https?://", hook) else 0
    return round(_clamp(statistics.mean(vals) * 0.6 + min(vals) * 0.4 - flags), 1), parts


def pick(options):
    """Best hook among non-empty options: (hook, score, ranked list of (score, hook)).
    Statements come before questions. On a tie a ₹ price wins, then the earlier option, so the writer's own reel_hook (listed first) wins a tie."""
    seen, ranked = set(), []
    for i, h in enumerate(options):
        h = " ".join((h or "").split())
        if h and h.lower() not in seen:
            seen.add(h.lower())
            ranked.append((score(h)[0], -i, h))
    if not ranked:
        return "", 0.0, []
    ranked.sort(key=lambda r: ("?" not in r[2], r[0], "₹" in r[2], r[1]), reverse=True)
    best = ranked[0]
    return best[2], best[0], [(s, h) for s, _, h in ranked]


if __name__ == "__main__":
    import sys
    for line in (sys.argv[1:] or sys.stdin.read().splitlines()):
        s, parts = score(line)
        print(f"{s:5.1f}  {line}   " + " ".join(f"{k[:4]}={v:.0f}" for k, v in parts.items()))
