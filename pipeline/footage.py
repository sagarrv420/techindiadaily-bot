"""Footage that shows what the reel is talking about, or a plain branded graphic.

Pixabay matches tags loosely: on 27 Dec 2026 "smart glasses on wooden table" (a Meta glasses story) returned milk being
poured, because the clip's tags had "glass" and "wood". Tags can't tell, so Gemini now looks at the thumbnails of all
candidates and picks one per line, or none. A line with no match gets a branded graphic (Sagar approved, 2026-12-27).
"""
import base64, io, json, os, re, sys, urllib.request

from PIL import Image, ImageDraw, ImageFont

import stock

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "..", "brand", "fonts", "Montserrat-Black.ttf")
W, H = 1080, 1920
MAX_THUMBS = 40
NAVY, SAFFRON, WHITE, GREEN = (11, 17, 32), (255, 153, 51), (255, 255, 255), (46, 184, 32)

PICK_SCHEMA = {"type": "object", "properties": {"picks": {"type": "array", "items": {"type": "object", "properties": {
    "line": {"type": "integer"}, "picture": {"type": "integer", "description": "picture number, or -1 for none"},
    "shows": {"type": "string", "description": "what the chosen picture shows, a few words"}},
    "required": ["line", "picture", "shows"]}}}, "required": ["picks"]}

RULES = """You choose the pictures for a short tech-news video. Each spoken line needs one picture that a viewer would
instantly connect with THIS story. Be strict: a wrong picture makes people scroll away, and lines without a picture get a
clean graphic instead, so answering -1 is fine.
Reject a picture (-1) when it:
- shows something unrelated to the line and the story (food, drinks, clothes, scenery, crafts, random portraits), even if one word matches
- shows a different brand or product than the story's (a visible Samsung in an iPhone story); a generic unbranded device is fine
- shows a green screen or green background, a blank placeholder screen, another app's buttons (YouTube like or subscribe), or an obviously old device in a story about a new one
- is mainly about people, with the subject small or hard to see; a factory or office only fits if the story's product is visible in it
- has its subject cut off or too blurred to recognise
A picture that clearly shows the story's subject (a modern phone in a phone story, someone paying in a payments story) fits ANY
line of that story, so use as many of these as you can and keep -1 for when no such picture is left.
Use each picture for at most one line; prefer different-looking pictures. The first line matters most: give it the picture where the story's subject is largest and clearest (the device itself,
close up, for a device story)."""


# Specific searches often have no match on a free library, so the pool also gets a few broad ones for the story's subject.
BROAD = [(r"phone|iphone|galaxy|pixel|oneplus|redmi|oppo|vivo|iqoo|realme|motorola|lava|nothing", ["smartphone", "smartphone screen hand"]),
         (r"upi|payment|rbi|paytm|phonepe", ["mobile payment", "india shop"]), (r"bank|fraud|scam", ["cyber crime", "bank atm"]),
         (r"hack|ransomware|breach|security flaw|malware", ["hacker laptop", "cyber security"]),
         (r"glasses", ["smart glasses", "virtual reality glasses"]), (r"court|ban(s|ned)?|lawsuit|fine", ["judge gavel"]),
         (r"drone", ["drone"]), (r"rocket|isro|satellite|starlink|space", ["rocket launch", "satellite"]),
         (r"car|ev|tesla|cybercab", ["electric car", "self driving car"]), (r"whatsapp|instagram|messag\w+", ["chat smartphone", "social media"]),
         (r"chips?|nvidia|snapdragon|processor", ["microchip", "circuit board"]), (r"watch", ["smartwatch"]),
         (r"earbuds|buds|headphones?", ["wireless earbuds"]), (r"laptop|macbook|windows", ["laptop"]),
         (r"ai|openai|chatgpt|gemini|claude", ["artificial intelligence", "robot"])]


def broad(story, most=4):
    out = []
    for words, queries in BROAD:
        if re.search(rf"\b({words})\b", story, re.I):
            out += [q for q in queries if q not in out]
    return out[:most]


def _thumb(url):
    """The thumbnail as the reel will show it: a tall slice from the middle, so a subject at the edge doesn't count."""
    req = urllib.request.Request(url, headers={"User-Agent": stock.UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        im = Image.open(io.BytesIO(r.read())).convert("RGB")
    w = min(im.width, round(im.height * W / H))
    im = im.crop(((im.width - w) // 2, 0, (im.width - w) // 2 + w, im.height))
    im.thumbnail((360, 640))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


def _gemini(prompt, images):
    sys.path.append(os.path.join(HERE, "..", "bot"))
    import free_llm
    return free_llm.gemini(prompt, schema=PICK_SCHEMA, temperature=0.1, images=images)


def pool(scenes, used, story=""):
    """Candidates for all lines together: a clip found for one line may fit another line better."""
    out, seen, queries = [], set(), []
    for s in scenes:
        q = re.sub(r"\bsatellite dish\b", "satellite antenna", s.get("search", ""), flags=re.I)
        if q and q not in queries:
            queries.append(q)
    queries = broad(story) + [q for q in queries if q not in broad(story)]  # broad ones first: they match most often
    each = max(3, MAX_THUMBS // max(1, len(queries)))
    for q in queries:
        found = [c for c in stock.options(q, used) if c["id"] not in seen][:each]
        seen.update(c["id"] for c in found)
        out += found
    return out[:MAX_THUMBS]


def choose(scenes, story, used=(), ask=_gemini, thumb=_thumb):
    """{scene index: candidate}. Lines without a fitting picture are left out. If Gemini can't look, only candidates whose
    tags carry every word of the search are used."""
    cands = pool(scenes, set(used), story)
    if not cands:
        return {}
    try:
        shown, images = [], []
        for c in cands:
            try:
                images.append(thumb(c["thumb"]))
                shown.append(c)
            except Exception as e:
                print(f"  thumbnail skipped ({c['id']}): {e}")
        if not shown:
            raise RuntimeError("no thumbnails")
        lines = "\n".join(f"{i}. {s['line']}" for i, s in enumerate(scenes))
        prompt = (f"{RULES}\n\nStory: {story}\n\nLines:\n{lines}\n\n{len(shown)} pictures follow, numbered 0 to {len(shown) - 1} "
                  "in order. Return one pick for every line.")
        picks, taken = {}, set()
        for p in json.loads(ask(prompt, images))["picks"]:
            i, n = p["line"], p["picture"]
            if 0 <= i < len(scenes) and i not in picks and 0 <= n < len(shown) and n not in taken:
                picks[i] = shown[n]
                taken.add(n)
                print(f"  line {i}: {shown[n]['id']} ({p.get('shows', '')[:60]})")
        return picks
    except Exception as e:
        print(f"  picture check unavailable, using exact tag matches only: {str(e)[:200]}")
    picks, taken = {}, set()
    for i, s in enumerate(scenes):
        c = next((c for c in cands if c["id"] not in taken and stock.exact(s.get("search", ""), c["tags"])), None)
        if c:
            picks[i] = c
            taken.add(c["id"])
    return picks


FIGURE = re.compile(r"(₹\s?[\d,.]+(?:\s?(?:lakh|crore|cr|k)\b)?|\$\s?[\d,.]+(?:\s?(?:million|billion|m|bn)\b)?|€\s?[\d,.]+"
                    r"|\b\d[\d,.]*\s?(?:mAh|MP|GB|TB|Hz|nm|W|%|days|hours|inches|inch|million|billion|crore|lakh)(?!\w)"
                    r"|\b\d[\d,.]*%)", re.I)


def figure(scene):
    """The number worth showing big: a price, spec or share from the line's own on-screen text."""
    for k in ("detail", "fact", "card"):
        m = FIGURE.search(scene.get(k) or "")
        if m:
            return m.group(1).strip().rstrip(".,")
    return ""


PHONE = re.compile(r"phone|galaxy|pixel|oneplus|redmi|oppo|vivo|iqoo|realme|razr|screen|display", re.I)


def graphic(scene, path, n=0):
    """Navy brand background with the logo's pixel blocks; the line's key number sits between headline and captions."""
    im = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(im, "RGBA")
    size, gap = 84, 12
    for row in range(H // (size + gap) + 1):
        for col in range(W // (size + gap) + 1):
            k = (row * 7 + col * 13 + n * 5) % 23
            x, y = col * (size + gap) + 6, row * (size + gap)
            colour = {0: SAFFRON, 7: WHITE, 14: GREEN}.get(k)
            d.rounded_rectangle((x, y, x + size, y + size), 10, fill=(*colour, 34) if colour else (255, 255, 255, 7))
    if PHONE.search(" ".join(str(scene.get(k) or "") for k in ("line", "fact", "detail", "search"))):
        for x0, y0, x1, y1, width, colour in ((330, 800, 750, 1640, 10, (255, 255, 255, 120)), (352, 822, 728, 1618, 3, (*SAFFRON, 110))):
            d.rounded_rectangle((x0, y0, x1, y1), 64, outline=colour, width=width)
        d.rounded_rectangle((480, 850, 600, 882), 16, fill=(255, 255, 255, 120))
    text = figure(scene) if not (scene.get("card") or "").strip() else ""
    if text:
        pt = 230
        while pt > 90 and ImageFont.truetype(FONT, pt).getlength(text) > W - 160:
            pt -= 10
        d.text((W // 2, 1010), text, font=ImageFont.truetype(FONT, pt), fill=SAFFRON, anchor="mm")
    im.save(path, quality=95)
