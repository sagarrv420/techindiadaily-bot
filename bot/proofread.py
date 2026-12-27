#!/usr/bin/env python3
"""Spelling and grammar check of every written post before it is rendered (Sagar, 2026-12-09: "there will be spelling
mistakes, correct it regularly"). One extra Gemini call per post reads the caption, slide text, reel hook and reel lines
and returns only the pieces that need a fix. A fix is kept only if it leaves the numbers, ₹ amounts, hashtags, emojis,
@handles, links and line breaks exactly as they were, so the checker can never change a fact. Also puts a caption that
came back as one long line back onto separate lines. Never blocks a draft.

Test: python bot/proofread.py "Samsung lanched the Galaxy S28 in Inida at ₹79,999"
"""
import json, re, sys

SLIDE_KEYS = ("tag", "big", "mid", "small", "foot")
SCENE_KEYS = ("line", "kicker", "fact", "detail", "card")

SYSTEM = """You are the proofreader for an Indian-English tech news Instagram page. You get numbered pieces of text from one post.
Fix ONLY: spelling mistakes, typos, wrong or missing letters, doubled words, wrong grammar (verb agreement, articles, tense),
missing spaces after punctuation, and the official spelling and capitals of brands and products (iPhone, OnePlus, YouTube,
WhatsApp, ChatGPT, iQOO, Snapdragon, MediaTek, Flipkart, Wi-Fi, UPI, ISRO, AI).
The page's own name "Techiee India Daily" (double e) and handle @techindiadaily are spelled correctly: never change them.
Never change facts, numbers, prices, ₹ amounts, dates, names of people, places or products, emojis, hashtags, @handles, links,
line breaks, ALL-CAPS labels, or the style and wording. Indian number formats (₹1,34,999, 1.35L, crore, lakh) are correct.
Return only the pieces you changed, each with its number and the whole corrected text. If nothing needs fixing, return an empty list."""

SCHEMA = {"type": "object", "properties": {"fixes": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "integer"}, "text": {"type": "string"}, "why": {"type": "string", "description": "the words fixed, e.g. 'lanched -> launched'"}},
    "required": ["id", "text", "why"]}}}, "required": ["fixes"]}

# Our own name is spelled "Techiee" on purpose; the first live test "fixed" it to "Techie" (2026-12-09).
_KEEP = re.compile(r"[₹$€]?\d[\d,.]*|#\w+|@\w+|https?://\S+|[\U0001F000-\U0001FAFF☀-➿]|Techiee", re.I)


def _keep(t):
    return sorted(_KEEP.findall(t or ""))


def safe_fix(old, new):
    """A fix may change letters and punctuation only: same numbers, hashtags, handles, links, emojis and line breaks,
    and about the same length."""
    if not new or not new.strip() or new == old:
        return False
    if _keep(old) != _keep(new) or old.count("\n") != new.count("\n"):
        return False
    return abs(len(new) - len(old)) <= max(6, len(old) // 5)


def _pieces(post):
    """[(getter path, text)] for every piece of text a viewer reads or hears."""
    out = []
    if post.get("caption"):
        out.append((("caption",), post["caption"]))
    for k in ("reel_hook", "yt_title", "next_up"):
        if post.get(k):
            out.append(((k,), post[k]))
    for i, h in enumerate(post.get("hook_options") or []):
        if isinstance(h, str) and h:
            out.append((("hook_options", i), h))
    slides = post.get("slides") or []
    for i, s in enumerate(slides):
        for k in SLIDE_KEYS:
            if s.get(k):
                out.append((("slides", i, k), s[k]))
    if post.get("slide"):
        for k in SLIDE_KEYS:
            if post["slide"].get(k):
                out.append((("slide", k), post["slide"][k]))
    for i, s in enumerate(post.get("scenes") or []):
        for k in SCENE_KEYS:
            if s.get(k):
                out.append((("scenes", i, k), s[k]))
    return out


def _set(post, path, value):
    obj = post
    for p in path[:-1]:
        obj = obj[p]
    obj[path[-1]] = value


def caption_lines(cap):
    """The writer sometimes returns the whole caption on one line (2026-12-09 YouTube deepfake post). Put the Source,
    "Send this", Follow and hashtag parts back on lines of their own."""
    if not cap or "\n" in cap.strip():
        return cap
    for marker in (r"Source:", r"Send this", r"Follow @", r"(?<!\S)#\w"):
        cap = re.sub(r"\s+(" + marker + ")", r"\n\1", cap, count=1)
    # the question to the reader sits between the Source line and "Send this"
    cap = re.sub(r"(Source:[^\n]*?)\s+((?:Would|Will|Do|Does|Is|Are|What|Which|How|Should|Can|Could|Have|Did|Who|Why|When)\b[^\n?]*\?)",
                 r"\1\n\2", cap, count=1)
    return cap


def check(post, ask=None):
    """Fix spelling/grammar in place. Returns the list of fixes made ("why" strings). `ask` is the LLM call (for tests)."""
    made = []
    try:
        if post.get("caption"):
            post["caption"] = caption_lines(post["caption"])
        pieces = _pieces(post)
        if not pieces:
            return made
        if ask is None:
            import free_llm
            ask = lambda prompt: free_llm.gemini(prompt, system=SYSTEM, schema=SCHEMA, temperature=0)
        prompt = "\n\n".join(f"[{n}]\n{t}" for n, (_, t) in enumerate(pieces))
        fixes = json.loads(ask(prompt)).get("fixes") or []
        for f in fixes:
            n = f.get("id")
            if not isinstance(n, int) or not 0 <= n < len(pieces):
                continue
            path, old = pieces[n]
            new = (f.get("text") or "").strip("\n") if "\n" not in old.strip("\n") else f.get("text") or ""
            if safe_fix(old, new):
                _set(post, path, new)
                made.append(f.get("why") or f"{old[:30]} -> {new[:30]}")
            else:
                print(f"proofread: fix refused for {'/'.join(map(str, path))}: {f.get('why')}")
    except Exception as e:  # never block a draft over proofreading
        print(f"proofread skipped: {e}")
    if made:
        print("proofread:", "; ".join(made[:20]))
    return made


if __name__ == "__main__":
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    p = {"caption": " ".join(sys.argv[1:]) or "Samsung lanched the Galaxy S28 in Inida at ₹79,999 📱"}
    print(check(p), p)
