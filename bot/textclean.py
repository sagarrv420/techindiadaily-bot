"""Strip "AI-written" tells from drafts before they reach Telegram: captions, the reel's voiceover lines
and on-screen text. Runs automatically in draft.save(); never raises (any error returns the text unchanged).

Adapted from the humanizer in github.com/Jakeschincariol/instagram-agent-skill (MIT, see bot/THIRD_PARTY.md);
the word list is its slop.json, with entries that are normal words in tech news switched off (SKIP below).

Three passes, as in the original:
  1. invisible characters (zero-width spaces, soft hyphens, odd spaces...). Emoji joiners are kept.
  2. typography: em dash -> comma, en dash -> hyphen, curly quotes -> straight, ellipsis -> "...".
  3. stock words and phrases ("delve", "game-changer", "in today's fast-paced world") -> plain words.
     Only for captions and voiceover; on-screen text gets passes 1-2 only.
Captions and on-screen text also get their numbers in digits (bot/digits.py); the voiceover keeps them in words.
URLs, #hashtags and @handles are never touched.
"""
import json, os, re, unicodedata

LEX_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slop.json")

# Normal words in tech news, or lines our own format asks for: never rewrite these.
SKIP = {
    "hack",            # a hack = a breach, not a "trick"
    "ecosystem",       # "Apple's ecosystem"
    "landscape",       # landscape mode
    "unlock",          # unlocking a phone
    "empower",         # "empowers users to" -> "lets users to" breaks
    "skyrocket",       # "prices skyrocket" -> "prices raise" breaks
    "arsenal", "beacon", "journey", "showcase", "harness", "iconic", "stunning", "curate", "curated",
    "realm",           # also too close to brand names
    # the caption must end with a question to the viewer, and the reel with a follow line
    "what are your thoughts?", "drop a comment below", "let me know in the comments",
    "follow for more", "hit follow for more",
}
# Typography we use on purpose: "LEAKED · AI" tags, "• " fact bullets on slides, arrows.
KEEP_CHARS = {"·", "•", "→", "′"}
# Never delete these: they hold emoji together (👨‍💻, ❤️).
KEEP_INVISIBLE = {0x200D, 0xFE0F}

PROTECT_RE = re.compile(r"https?://\S+|www\.\S+|\S+@\S+\.\S+|(?<!\w)[#@][\w.]+")
_lex = None


def lexicon():
    global _lex
    if _lex is None:
        raw = json.load(open(LEX_PATH, encoding="utf-8"))
        entries = [e for e in raw["phrases"] + raw["words"] if e["find"].lower() not in SKIP]
        entries.sort(key=lambda e: len(e["find"]), reverse=True)  # longest first so phrases win
        pats = [(re.compile(r"(?<![\w#@])" + re.escape(e["find"]).replace(r"\ ", r"\s+") + r"(?!\w)", re.I),
                 e["replace"], e["find"]) for e in entries]
        _lex = {"invisible": raw["invisible"], "typographic": [t for t in raw["typographic"] if t["from"] not in KEEP_CHARS],
                "phrases": pats}
    return _lex


def _protect(text):
    found = []

    def stash(m):
        found.append(m.group(0))
        return f"\x00{len(found) - 1}\x00"
    return PROTECT_RE.sub(stash, text), found


def _restore(text, found):
    return re.sub(r"\x00(\d+)\x00", lambda m: found[int(m.group(1))], text)


def _cp(spec):
    if "-" in spec:
        a, b = spec.split("-")
        return int(a[2:], 16), int(b[2:], 16)
    return int(spec[2:], 16)


def _invisible(text, lex, changes):
    for e in lex["invisible"]:
        cp = _cp(e["cp"])
        if isinstance(cp, tuple):
            pat = "[" + re.escape(chr(cp[0])) + "-" + re.escape(chr(cp[1])) + "]"
        elif cp in KEEP_INVISIBLE:
            continue
        else:
            pat = re.escape(chr(cp))
        text, n = re.subn(pat, "" if e["action"] == "delete" else " ", text)
        if n:
            changes.append(f"{n}x {e['name'].lower()}")
    stray = [c for c in text if unicodedata.category(c) == "Cf" and ord(c) not in KEEP_INVISIBLE and c != "\x00"]
    if stray:
        changes.append(f"{len(stray)}x invisible character")
        text = "".join(c for c in text if c not in stray)
    return text


def _typography(text, lex, changes):
    for e in lex["typographic"]:
        ch = e["from"]
        n = text.count(ch)
        if not n:
            continue
        changes.append(f"{n}x {e['name'].lower()}")
        if ch == "—":
            text = re.sub(r"\s*—\s*", ", ", text)
        elif ch == "–":
            text = re.sub(r"(?<=\d)\s*–\s*(?=\d)", "-", text)   # 5–10 -> 5-10
            text = re.sub(r"\s+–\s+", ", ", text)              # used as an em dash
            text = text.replace("–", "-")
        else:
            text = text.replace(ch, e["to"])
    text = re.sub(r",\s*([,.;:!?])", r"\1", text)   # a comma before other punctuation
    text = re.sub(r",[ \t]*\n", "\n", text)
    text = re.sub(r"^[ \t]*,[ \t]*", "", text, flags=re.M)
    return text


def _case(src, repl):
    if not repl:
        return repl
    if src.isupper() and len(src) > 1:
        return repl.upper()
    return repl[0].upper() + repl[1:] if src[0].isupper() else repl


def _words(text, lex, changes):
    deleted = False
    for pat, repl, find in lex["phrases"]:
        text, n = pat.subn(lambda m: _case(m.group(0), repl), text)
        if n:
            changes.append(f"'{find}' -> '{repl or '(removed)'}'")
            deleted = deleted or not repl
    # tidy what deletions leave behind
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"(?m)^[ \t]*(?:[,.;:]+[ \t]*)+", "", text)
    text = re.sub(r"([.!?])[ \t]+[,;:][ \t]*", r"\1 ", text)   # "here. , iPhone" after a deletion
    text = re.sub(r"[ \t]+([,.;:!?])", r"\1", text)
    text = re.sub(r",\s*([,.;:!?])", r"\1", text)
    text = text.replace("...", "\x01")
    text = re.sub(r"\.\s*\.+", ".", text)
    text = text.replace("\x01", "...")
    if deleted:  # "Notably, the chip..." lost its first word: capitalise the new sentence start (not "iPhone")
        text = re.sub(r"(^|[.!?][ \t]+|\n)([a-z])(?=[a-z\s,'])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text


def clean(text, kind="caption", changes=None):
    """kind: caption | speech (voiceover line) | screen (on-screen text: no word swaps)."""
    if not isinstance(text, str) or not text.strip():
        return text
    changes = [] if changes is None else changes
    try:
        lex = lexicon()
        out, found = _protect(text)
        out = _invisible(out, lex, changes)
        out = _typography(out, lex, changes)
        if kind != "screen":
            out = _words(out, lex, changes)
        if kind != "speech":  # digits for the eye, words for the voice (2026-12-29)
            import digits
            shown = digits.on_screen(out)
            if shown != out:
                changes.append("numbers in words -> digits")
                out = shown
        out = _restore(out, found)
        out = "\n".join(l.rstrip() for l in out.split("\n")).strip()
        return out or text
    except Exception as e:  # never block a draft over cleanup
        print(f"textclean skipped: {e}")
        return text


SCREEN_KEYS = ("tag", "big", "mid", "small", "foot", "kicker", "fact", "detail", "card")


def clean_post(post):
    """Clean a written post in place (caption, slides, reel lines and on-screen text). Returns the change list."""
    changes = []
    try:
        if post.get("caption"):
            post["caption"] = clean(post["caption"], "caption", changes)
        slides = post.get("slides") or ([post["slide"]] if post.get("slide") else [])
        for s in slides:
            for k in SCREEN_KEYS:
                if s.get(k):
                    s[k] = clean(s[k], "screen", changes)
        for s in post.get("scenes") or []:
            if s.get("line"):
                s["line"] = clean(s["line"], "speech", changes)
            for k in SCREEN_KEYS:
                if s.get(k):
                    s[k] = clean(s[k], "screen", changes)
        for k in ("reel_hook", "yt_title", "next_up"):
            if post.get(k):
                post[k] = clean(post[k], "screen", changes)
        if post.get("hook_options"):
            post["hook_options"] = [clean(h, "screen", changes) for h in post["hook_options"]]
    except Exception as e:
        print(f"textclean skipped: {e}")
    if changes:
        print("textclean:", "; ".join(changes[:20]))
    return changes
