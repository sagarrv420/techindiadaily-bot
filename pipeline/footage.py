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

RATE_SCHEMA = {"type": "object", "properties": {"pictures": {"type": "array", "items": {"type": "object", "properties": {
    "picture": {"type": "integer"},
    "shows": {"type": "string", "description": "what is really in the picture, a few words"},
    "subject": {"type": "integer", "description": "0-3: how clearly it shows the story's subject"},
    "lines": {"type": "array", "items": {"type": "integer"}, "description": "lines whose own words this picture illustrates"}},
    "required": ["picture", "shows", "subject", "lines"]}}}, "required": ["pictures"]}

RULES = """You check stock pictures for a short tech-news video. Viewers scroll away when a picture has nothing to do with the story.
Rate EVERY picture. First say what is really in it, then:
subject (0-3) = how clearly it shows the story's subject (a phone in a phone story, someone paying in a payments story, a gavel or
court in a court story): 3 = the subject is large, sharp and obvious; 2 = clearly there, but shared with a person or scene;
1 = small, blurred or only loosely related; 0 = unrelated.
lines = the lines whose own words the picture illustrates directly. Usually none.
Always give subject 0 and no lines to a picture that shows food, drinks, clothes, crafts or scenery that isn't the story; a brand
other than the story's (a visible Samsung in an iPhone story; an unbranded device is fine); a green screen or green background;
foreign banknotes in a story about Indian money; readable signs or screens in a script not used in India (Russian, Chinese, Arabic); an empty placeholder screen; anyone in underwear,
lingerie, swimwear or other revealing clothes, or a glamour or beauty portrait; YouTube like or subscribe buttons; an obviously old device in a story about a new one; or a factory
or office where the story's product can't be seen."""


# Specific searches often have no match on a free library, so the pool also gets a few broad ones for the story's subject.
BROAD = [(r"phone|iphone|galaxy|pixel|oneplus|redmi|oppo|vivo|iqoo|realme|motorola|lava|nothing", ["smartphone", "smartphone screen hand"]),
         (r"upi|payment|rbi|paytm|phonepe", ["digital payment", "qr code smartphone", "indian rupee", "contactless payment"]), (r"bank|fraud|scam", ["cyber crime", "bank atm"]),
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
    return free_llm.gemini(prompt, schema=RATE_SCHEMA, temperature=0.1, images=images)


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


def assign(ratings, count):
    """{line: picture}: the clearest subject opens the reel, then each line gets a picture of its own words, then any
    remaining clear picture of the subject. The rest stay without one."""
    left = {r["picture"]: r for r in ratings if r["subject"] >= 2 or r["lines"]}
    picks = {}

    def give(line, fits):
        best = max((n for n in left if fits(left[n])), key=lambda n: (left[n]["subject"], -n), default=None)
        if best is not None:
            picks[line] = best
            del left[best]

    give(0, lambda r: r["subject"] >= 2)
    for i in range(count):
        if i not in picks:
            give(i, lambda r: i in r["lines"])
    for i in range(count):
        if i not in picks:
            give(i, lambda r: r["subject"] >= 2)
    # Gemini is stricter on some days (one phone reel got a single clear picture, 27 Dec), and a reel of one repeated graphic
    # is dull: pictures with the subject small in them fill in until half the lines have footage.
    left = {r["picture"]: r for r in ratings if r["subject"] == 1 and r["picture"] not in picks.values()}
    for i in sorted(range(count), key=lambda i: (i % 2, i)):
        if picks and i not in picks and len(picks) < (count + 1) // 2:
            give(i, lambda r: True)
    return picks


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
                print(f"  thumbnail skipped ({c['id']}): {type(e).__name__}")
        if not shown:
            raise RuntimeError("no thumbnails")
        lines = "\n".join(f"{i}. {s['line']}" for i, s in enumerate(scenes))
        prompt = (f"{RULES}\n\nStory: {story}\n\nLines:\n{lines}\n\n{len(shown)} pictures follow, numbered 0 to {len(shown) - 1} "
                  "in order.")
        ratings = {r["picture"]: r for r in json.loads(ask(prompt, images))["pictures"] if 0 <= r["picture"] < len(shown)}
        for n, r in sorted(ratings.items()):
            print(f"  picture {n}: {r['shows'][:50]} | subject {r['subject']} | lines {r['lines']}")
        picks = {i: shown[n] for i, n in assign(list(ratings.values()), len(scenes)).items()}
        for i, c in sorted(picks.items()):
            print(f"  line {i}: {c['id']}")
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


def graphic(scene, path, n=0, bold=False):
    """Navy brand background with the logo's pixel blocks; the line's key number sits between headline and captions, or high up
    with brighter blocks for the bold look, whose headline covers the lower half."""
    im = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(im, "RGBA")
    size, gap = 84, 12
    for row in range(H // (size + gap) + 1):
        for col in range(W // (size + gap) + 1):
            k = (row * 7 + col * 13 + n * 5) % 23
            x, y = col * (size + gap) + 6, row * (size + gap)
            colour = {0: SAFFRON, 7: WHITE, 14: GREEN}.get(k)
            d.rounded_rectangle((x, y, x + size, y + size), 10, fill=(*colour, 150 if bold else 34) if colour else (255, 255, 255, 7))
    if not bold and PHONE.search(" ".join(str(scene.get(k) or "") for k in ("line", "fact", "detail", "search"))):
        for x0, y0, x1, y1, width, colour in ((330, 800, 750, 1640, 10, (255, 255, 255, 120)), (352, 822, 728, 1618, 3, (*SAFFRON, 110))):
            d.rounded_rectangle((x0, y0, x1, y1), 64, outline=colour, width=width)
        d.rounded_rectangle((480, 850, 600, 882), 16, fill=(255, 255, 255, 120))
    text = figure(scene) if not (scene.get("card") or "").strip() else ""
    if text:
        pt, y = (330, 520) if bold else (230, 1010)
        if bold:
            d.rectangle((0, y - 230, W, y + 230), fill=(*NAVY, 235))
        while pt > 90 and ImageFont.truetype(FONT, pt).getlength(text) > W - 160:
            pt -= 10
        d.text((W // 2, y), text, font=ImageFont.truetype(FONT, pt), fill=SAFFRON, anchor="mm")
    im.save(path, quality=95)
