#!/usr/bin/env python3
"""The reel's cover: the still picture Instagram shows in the profile grid and on the Reels tab.

Until 29 Dec 2026 no cover was sent, so Instagram showed the reel's first frame, whose headline is the spoken hook
("THREE POINT SIX THREE CRORE RUPEES STOLEN", or a launch date without the phone's name). Sagar asked for covers designed
with the Social Canvas skill (29 Dec 2026). The skill can't run on GitHub Actions, so its design is drawn here:
the story's picture on top, a solid navy panel with the logo's pixel blocks as its edge, and the written headline
(spec.json, slide 1: names the product, numbers in digits) in the reel's own letters, last line in saffron.

Everything stays inside 1080x1440 in the middle (y 240-1680), which is all the profile grid shows, and the words stay
out of the top 15% and bottom 20%.

make(DIR, picture) writes DIR/cover.jpg and DIR/cover.txt (the words on it, for the fact check before publishing).
"""
import base64, datetime, io, itertools, json, os, re

from PIL import Image, ImageDraw, ImageFont, ImageOps

import footage

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "..", "brand", "fonts")
ICON = os.path.join(HERE, "..", "brand", "profile.png")
W, H = 1080, 1920
NAVY, SAFFRON, WHITE, GREEN, RED = (11, 17, 32), (255, 153, 51), (255, 255, 255), (46, 184, 32), (220, 38, 38)
CELL, SAFE_BOTTOM = 60, 1536       # CELL: size of one pixel block; below SAFE_BOTTOM Instagram puts its own text
PANEL = 960                        # the solid panel starts here, the pixel edge stands on it
PICTURE_H = 1180                   # the picture's middle sits in the part of it that the grid shows
LEFT, ROOM = 66, W - 2 * 66
BIGGEST, SMALLEST, MOST, HEAD_H = 230, 90, 4, 450
SKYLINE = (1, 2, 1, 0, 1, 0, 0, 1, 0, 0, 1, 0, 1, 2, 1, 2, 3, 2)  # blocks standing on the panel, per column
COLOURS = {(1, 2): SAFFRON, (4, 1): WHITE, (10, 1): GREEN, (13, 2): WHITE, (16, 3): SAFFRON, (17, 1): GREEN}


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def caps(f):
    box = f.getbbox("H")
    return box[3] - box[1]


def wrap(words, f, room):
    lines = [[]]
    for w in words:
        if lines[-1] and f.getlength(" ".join(lines[-1] + [w])) > room:
            lines.append([])
        lines[-1].append(w)
    return lines


def splits(words, n):
    """Every way to put the words on n lines; fit takes the most even one, so no short word stands alone."""
    return ([words[i:j] for i, j in zip((0, *cuts), (*cuts, len(words)))] for cuts in itertools.combinations(range(1, len(words)), n - 1))


def words_of(text):
    """Upper-case words. A short number stays with the name before it ("RAZR FLEX 27", "IPHONE 20") and with its unit."""
    text = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F]", "", text).rstrip(" .")
    text = re.sub(r"\b([A-Z][A-Za-z]+|[a-z][A-Z][a-z]+) (\(?\d{1,3}[A-Za-z]{0,2}\)?)(?=\s|$)", "\\1\u00a0\\2", text)
    text = re.sub(r"(\d) (crore|lakh|million|billion|mAh)\b", "\\1\u00a0\\2", text, flags=re.I)
    return [w.upper() for w in re.split(r"[ \t\n]+", text) if w] or [""]


def fit(text, room_h=HEAD_H):
    """(lines, size): the biggest letters at which the headline fills the panel without splitting a word."""
    words = words_of(text)
    for size in range(BIGGEST, SMALLEST - 1, -4):
        f = font("Anton-Regular.ttf", size)
        lines = wrap(words, f, ROOM - 44)  # 44: the box around the last line
        step = caps(f) + gap(f)
        if len(lines) <= MOST and len(lines) * step <= room_h and all(f.getlength(" ".join(x)) <= ROOM - 44 for x in lines):
            break
    lines = min((x for x in splits(words, len(lines)) if all(f.getlength(" ".join(y)) <= ROOM - 44 for y in x)),
                key=lambda x: sum((ROOM - f.getlength(" ".join(y))) ** 2 for y in x), default=lines)
    return [" ".join(x) for x in lines], size


def gap(f):
    return round(caps(f) * 0.30) + 8


def headline(d):
    """The written headline of slide 1, checked by factcheck when the post was made; else the reel's hook."""
    try:
        big = json.load(open(os.path.join(d, "spec.json"), encoding="utf-8"))["slides"][0].get("big") or ""
    except (OSError, ValueError, KeyError, IndexError):
        big = ""
    if not big.strip() and os.path.exists(os.path.join(d, "hook.txt")):
        big = open(os.path.join(d, "hook.txt"), encoding="utf-8").read()
    return " ".join(big.split())


def crop(im):
    """The picture as the cover uses it: full width, its middle in the part above the panel."""
    return ImageOps.fit(im.convert("RGB"), (W, PICTURE_H), Image.LANCZOS)


# The footage rules judge a picture against each spoken line and gave 0-1 to every clear phone in a phone story, so four
# test covers in a row showed only the logo (29 Dec 2026). A cover needs a clear picture of the right kind of thing.
RULES = """You choose the cover picture of a short tech-news video. It is seen small, next to a headline that tells the story.
Rate EVERY picture. First say what is really in it, then subject (0-3):
3 = a sharp, well lit picture whose main thing is what the story is about: for a phone story any modern phone without another
brand's name, for a payments story someone paying or money, for a court story a gavel, for an AI or software story a computer or screen.
2 = the same thing is clearly recognisable, but shares the picture with a person or a scene.
1 = it is small, cut off, at the edge or only loosely related, or a person's face or body is the main thing.
0 = unrelated, blurred, very dark or not recognisable at a small size; another brand's name or logo than the story's (also another
bank's); a green screen; a cracked, broken or obviously old device unless the story is about that; foreign banknotes in a story about
Indian money; signs in a script not used in India; anyone in underwear, lingerie, swimwear or other revealing clothes, or a
glamour or beauty portrait.
It doesn't have to show the exact new product: stock pictures never do. lines = always empty."""


def best(stills, story, ask=None):
    """The still that shows the story's subject best, or None (then the logo is shown). A clip that works in motion can be
    a blur as a still (iPhone test reel, 29 Dec 2026: a finger over a soft screen), so Gemini rates the stills as the cover
    would show them (RULES). An unsuitable or unchecked picture never becomes a cover: a
    second test gave a portrait in lingerie for a phone story."""
    if not stills:
        return None
    try:
        images = []
        for path in stills:
            im = crop(Image.open(path)).crop((0, 240, W, PANEL - 60))  # what the profile grid shows of it
            im.thumbnail((480, 480))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=80)
            images.append(base64.b64encode(buf.getvalue()).decode())
        prompt = (f"{RULES}\n\n"
                  f"Story: {story}\n\nLines:\n0. {story}\n\n{len(images)} pictures follow, numbered 0 to {len(images) - 1} in order.")
        rated = [r for r in json.loads((ask or footage._gemini)(prompt, images))["pictures"] if 0 <= r["picture"] < len(stills)]
        for r in rated:
            print(f"  still {r['picture']}: {r['shows'][:50]} | subject {r['subject']}")
        top = max(rated, key=lambda r: (r["subject"], -r["picture"]))
        return stills[top["picture"]] if top["subject"] >= 2 else None
    except Exception as e:
        print(f"  cover stills not checked, using the logo: {str(e)[:160]}")
        return None


def draw(text, picture=None, source="", leak=False, today=None):
    im = Image.new("RGB", (W, H), NAVY)
    dr = ImageDraw.Draw(im)
    cell = CELL

    def block(col, row, colour):  # row 1 stands on the panel
        x, y = col * cell, PANEL - row * cell
        dr.rounded_rectangle((x + 3, y + 3, x + cell - 4, y + cell - 4), 9, fill=colour)

    if picture is not None:
        im.paste(crop(picture), (0, 0))
        dr.rectangle((0, PANEL, W, H), fill=NAVY)
        for col, high in enumerate(SKYLINE):
            if high:
                dr.rectangle((col * cell, PANEL - high * cell, (col + 1) * cell - 1, PANEL), fill=NAVY)
        for (col, row), colour in COLOURS.items():
            block(col, row, colour)
        icon = Image.open(ICON).convert("RGB").resize((150, 150), Image.LANCZOS)
        mask = Image.new("L", (600, 600), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 599, 599), 120, fill=255)
        im.paste(icon, (LEFT, 300), mask.resize((150, 150), Image.LANCZOS))
    else:  # no picture that fits the story: the logo itself, built big from its blocks
        icon = Image.open(ICON).convert("RGB")
        im.paste(icon.resize((900, 900), Image.LANCZOS), ((W - 900) // 2, 170))

    lines, size = fit(text, HEAD_H - 70 if leak else HEAD_H)
    f = font("Anton-Regular.ttf", size)
    ch, step = caps(f), caps(f) + gap(f)
    top = f.getbbox("H")[1]
    y = PANEL + 62
    if leak:
        lf = font("Montserrat-Black.ttf", 36)
        label = "LEAKED · NOT CONFIRMED"
        dr.rectangle((LEFT, PANEL + 28, LEFT + lf.getlength(label) + 44, PANEL + 92), fill=RED)
        dr.text((LEFT + 22, PANEL + 60), label, font=lf, fill=WHITE, anchor="lm")
        y += 72
    y += max(0, (SAFE_BOTTOM - 70 - y - len(lines) * step) // 2)
    for i, line in enumerate(lines):
        last = i == len(lines) - 1
        if last:
            pad = round(gap(f) * 0.55)
            dr.rectangle((LEFT, y - pad, LEFT + f.getlength(line) + 44, y + ch + pad), fill=SAFFRON)
        dr.text((LEFT + (22 if last else 0), y - top), line, font=f, fill=NAVY if last else WHITE)
        y += step
    today = today or (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)).date()
    small = " · ".join(x for x in (source, f"{today.day} {today:%b %Y}") if x)
    dr.text((LEFT, SAFE_BOTTOM), small, font=font("Montserrat-ExtraBold.ttf", 32), fill=(200, 206, 218), anchor="ls")
    return im


def make(d, picture=None, source="", leak=False):
    """Write the cover of the reel in folder `d`. picture = path of a still, or None."""
    text = headline(d)
    if not text:
        return None
    out = os.path.join(d, "cover.jpg")
    draw(text, Image.open(picture) if picture else None, source, leak).save(out, "JPEG", quality=92)
    open(os.path.join(d, "cover.txt"), "w", encoding="utf-8").write(text + "\n")
    return out
