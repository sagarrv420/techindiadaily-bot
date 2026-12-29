#!/usr/bin/env python3
"""Explainer-style news Reel (about 27-35 s) from DRAFT_DIR/scenes.json, in the look Sagar picked (Dec 2026):
calm story narration in chapters, one topic-matched picture or stock clip per line, a chapter label pill + big
left-aligned headline (key word in saffron), quote-style fact cards with the source named, "TECHIEE INDIA DAILY /
INDIA TECH IN 30 SECONDS" series line, word-by-word captions, a saffron voice waveform and the same end card.

scenes.json: [{"line", "kicker", "fact", "detail", "card", "card_source", "prompt", "search"}, ...]
  kicker = chapter label (consecutive scenes with the same kicker form one chapter), fact = chapter headline,
  detail = small extra line under the headline, card (+ card_source) = optional fact card shown instead of the headline.
hook.txt (optional) = headline of the first chapter. next.txt (optional) = end-card teaser ("India price reveal: 10 Dec").
Writes DRAFT_DIR/reel.mp4.

Usage: python3 make_story.py DRAFT_DIR
"""
import datetime, glob, json, os, random, re, sys, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("REEL_RATE", "+10%")  # calmer storytelling pace than the 30 s shorts
import make_short as ms  # tts (+ silence trim), duration, sh, ai_image, upscale, chunks, ass_time, ass_esc
from PIL import ImageFont

import cover
import footage
import stock

FPS, W, H = 30, 1080, 1920
ACC = "&H003399FF"      # brand saffron #FF9933 (ASS colours are BGR)
GREY = "&H00D2D2D2"
PANEL = "&H00150B05"    # dark navy panel behind labels and cards
FONTS = os.path.join(HERE, "..", "brand", "fonts")
ENDCARD = os.path.join(HERE, "..", "brand", "endcard.png")
LOGO = os.path.join(HERE, "..", "brand", "watermark.png")
# The look: "classic" = label, headline and fact cards at the top, waveform (4 Dec 2026); "bold" = full-screen picture with a
# short headline low on the screen, its last line in a saffron box, and captions under it (Sagar picked it from three samples, 27 Dec 2026).
TEMPLATE = os.environ.get("REEL_TEMPLATE", "bold")
SERIES = os.environ.get("REEL_SERIES", "INDIA TECH IN 30 SECONDS")
MAX_LEN = 35.0          # ~30 s: the 29 s reel held viewers 7.6 s, the 48-56 s ones 2.7-5.4 s (Dec 2026)
END = 2.0               # closing card
SHORT_LEN, SHORT_END = 20.0, 1.5  # the short format (format.txt says "short"; bot/draft.py SHORT_RANKS)
SEND_LINE = "Send this to a friend who follows tech."
XF = 0.45               # crossfade between scenes
PAD = 0.22              # breath after each line
# Music: real Pixabay tracks (no YouTube Content ID), loudness-normalised to -14 LUFS, replace the synth beds that
# Sagar found dull (2026-12-09). Under the voice ~12 dB below it (the old beds sat ~17 dB below and were barely heard);
# louder on the end card where nobody speaks.
MUSIC_VOL, MUSIC_END = 0.16, 0.45
# Follower conversion (Sagar, 2026-12-09: "people are not following back"). 7-day numbers: 428 reached, all non-followers,
# 12 profile visits, ~1 follow. Viewers need a reason to come back, so every reel now carries a numbered series day,
# a mid-reel follow reminder with a concrete benefit, a spoken follow line tied to the story's next step and an end
# card that names that next step ("NEXT: India price reveal: 10 Dec").
SERIES_START = datetime.date(2026, 12, 4)  # first post on @techindiadaily
FOLLOW_PILL = "FOLLOW  for daily tech news"
FOLLOW_LINE = "Follow Techiee India Daily for tomorrow's big tech story."


def series_day(today=None):
    today = today or (datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)).date()
    return max(1, (today - SERIES_START).days + 1)


def ensure_follow_line(scenes):
    """The reel always ends on a spoken follow line; the writer is asked for one tied to the story's next step."""
    if scenes and "follow" not in scenes[-1]["line"].lower():
        scenes.append(dict(scenes[-1], line=FOLLOW_LINE, card="", card_source=""))


def ensure_send_line(scenes):
    """A short reel ends by asking for a share, not a follow: Instagram ranks reels by sends (Sagar said yes, 2026-12-27)."""
    if scenes and not re.match(r"(send|share) this", scenes[-1]["line"].strip(), re.I):
        scenes.append(dict(scenes[-1], line=SEND_LINE, kicker="SEND THIS", fact="Send this to a friend", card="", card_source=""))


def is_short(d):
    f = os.path.join(d, "format.txt")
    return os.path.exists(f) and open(f).read().strip() == "short"


def clean(t):
    return ms.ass_esc(t or "")


# Stock searches that return footage unrelated to the story. Insights (2026-12-06): 3 of 4 storytelling reels opened on
# a keyboard or a car-museum hall; viewers stayed 2.7-5.4 s on average, against 7.6 s for the reel that opened on the
# subject itself (Starlink dish). The first frame must show what the story is about.
GENERIC = re.compile(r"\b(keyboard|typing|desk|office|hall|exhibition|expo|corridor|building|workspace|computer screen|"
                     r"meeting|working)\b", re.I)
# Words that name a real subject: a search with one of these is kept even if it also says "desk" ("phone office desk").
SUBJECT = re.compile(r"(phone|foldable|satellite|antenna|dish|rocket|server|data ?cent|chip|wafer|car\b|charging|robot|"
                     r"drone|television|\btv\b|watch|earbuds|camera|payment|paying|upi|atm|card\b|tower|cable|battery)", re.I)


def is_generic(q):
    return not q or (bool(GENERIC.search(q)) and not SUBJECT.search(q))


def fix_generic_searches(scenes):
    """Swap a generic search for another scene's specific one; the opening scene gets one that names a subject.
    stock.py never reuses a clip, so two scenes with the same words still get different footage."""
    good = [s["search"] for s in scenes if not is_generic(s.get("search", ""))]
    if not good:
        return
    subject = [q for q in good if SUBJECT.search(q)] or good
    if is_generic(scenes[0].get("search", "")) or not SUBJECT.search(scenes[0].get("search", "")):
        if subject[0] != scenes[0].get("search"):
            scenes[0]["search"] = subject[0]
    for i, s in enumerate(scenes[1:], 1):
        if is_generic(s.get("search", "")):
            s["search"] = good[i % len(good)]


def chapters_of(scenes):
    out = []
    for s in scenes:
        k = clean(s.get("kicker")).upper() or "THE NEWS"
        if k in ("THE HOOK",):
            k = "HOOK"
        if out and out[-1]["label"] == k:
            out[-1]["scenes"].append(s)
        else:
            out.append({"label": k, "title": clean(s.get("fact")), "detail": clean(s.get("detail")), "scenes": [s]})
    return out


def headline(title):
    """Wrap to ~16 characters a line; the last word in saffron."""
    lines = textwrap.wrap(title, 16) or [""]
    last = lines[-1].rsplit(" ", 1)
    lines[-1] = (last[0] + " " if len(last) == 2 else "") + "{\\c" + ACC + "&}" + last[-1] + "{\\c&H00FFFFFF&}"
    return "\\N".join(lines), len(lines)


def box(x, y, w, h, colour, alpha, border=None):
    b = f"\\3c{border}&\\bord3" if border else "\\bord0"
    return f"{{\\pos({x},{y})\\an7\\p1\\1c{colour}&\\1a&H{alpha}&{b}\\shad0}}m 0 0 l {w} 0 l {w} {h} l 0 {h}{{\\p0}}"


def cap_size(text, size=88, room=W - 90):
    """Caption size that fits the screen: "BEZEL-FREE QUAD-CURVED DISPLAY" was cut off at both edges (26 Dec 2026)."""
    width = ImageFont.truetype(os.path.join(FONTS, "Montserrat-Black.ttf"), size).getlength(text) + len(text)
    return size if width <= room else int(size * room / width)


def build_ass(chapters, path, spoken, source, nxt="", total=None, leak=False):
    T = ms.ass_time
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Series,Montserrat ExtraBold,34,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,2,0,1,0,2,7,0,0,0,1
Style: Label,Montserrat ExtraBold,36,{ACC},&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,3,0,1,0,0,7,0,0,0,1
Style: Head,Montserrat Black,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,0,4,7,0,0,0,1
Style: Detail,Montserrat ExtraBold,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,0,3,7,0,0,0,1
Style: Card,Montserrat ExtraBold,50,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: Quote,Anton,150,{ACC},&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: Src,Montserrat ExtraBold,30,{GREY},&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,2,7,0,0,0,1
Style: Shape,Montserrat ExtraBold,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: Cap,Montserrat Black,88,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,7,4,5,70,70,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    bold = TEMPLATE == "bold"
    ev = [] if bold else [f"Dialogue: 2,{T(0)},{T(spoken)},Series,,0,0,0,,{{\\pos(190,92)\\c{GREY}&}}TECHIEE INDIA DAILY  /  {{\\c&H00FFFFFF&}}{SERIES}"
          f"  {{\\c{ACC}&}}DAY {series_day()}"]
    # mid-reel follow reminder (no voice, the story keeps going): from ~45% of the reel for 3 s
    if spoken > 14:
        f0 = round(spoken * 0.45, 2)
        pw = 17 * len(FOLLOW_PILL) + 76
        x, y = (BOLD_X, 340) if bold else ((W - pw) // 2, 1440)
        ev.append(f"Dialogue: 6,{T(f0)},{T(f0 + 3)},Shape,,0,0,0,,{{\\fad(200,200)}}" + box(x, y, pw, 76, PANEL, "20", ACC))
        ev.append(f"Dialogue: 7,{T(f0)},{T(f0 + 3)},Label,,0,0,0,,{{\\fad(200,200)\\pos({x + 36},{y + 18})\\c&H00FFFFFF&}}"
                  f"{{\\c{ACC}&}}+ FOLLOW{{\\c&H00FFFFFF&}}{FOLLOW_PILL[6:]}")
    # end card: name the story's next step so a follow has a payoff, else the daily promise
    if total and total > spoken:
        top, body = ("NEXT UP", clean(nxt)) if nxt else ("EVERY DAY", "A new India tech story")
        e = f"{{\\an8\\fad(150,0)"
        ev.append(f"Dialogue: 6,{T(spoken)},{T(total)},Label,,0,0,0,,{e}\\pos(540,1480)}}{top}")
        ev.append(f"Dialogue: 6,{T(spoken)},{T(total)},Detail,,0,0,0,,{e}\\pos(540,1535)\\c{ACC}&}}"
                  + "\\N".join(textwrap.wrap(body, 32)[:2]))
        ev.append(f"Dialogue: 6,{T(spoken)},{T(total)},Label,,0,0,0,,{e}\\pos(540,1680)\\c&H00FFFFFF&}}Follow so you don't miss it")
    if bold:
        ev += bold_events(chapters, spoken, source, leak)
        open(path, "w").write(head + "\n".join(ev) + "\n")
        return
    if leak:  # leaks may be reels, but the label stays on screen the whole time (Sagar, 2026-12-27)
        ev.append(f"Dialogue: 6,{T(0)},{T(spoken)},Shape,,0,0,0,," + box(70, 165, 660, 62, "&H002626DC", "00"))
        ev.append(f"Dialogue: 7,{T(0)},{T(spoken)},Label,,0,0,0,,{{\\pos(94,174)\\c&H00FFFFFF&}}LEAKED · NOT CONFIRMED")
    if source:
        ev.append(f"Dialogue: 2,{T(0)},{T(spoken)},Src,,0,0,0,,{{\\pos(70,1690)}}{source}")
    t, first = 0.0, True
    for c in chapters:
        prev_card = True  # fade the headline in at the start of a chapter and after a card
        for s in c["scenes"]:
            s0, s1 = t, t + s["dur"]
            card = clean(s.get("card"))
            if card:
                lines = textwrap.wrap(card, 34)[:6]
                bh = 150 + 64 * len(lines) + 60
                f = "{\\fad(200,150)}"
                ev.append(f"Dialogue: 3,{T(s0)},{T(s1)},Shape,,0,0,0,,{f}" + box(60, 230, 960, bh, PANEL, "40", ACC))
                ev.append(f"Dialogue: 4,{T(s0)},{T(s1)},Quote,,0,0,0,,{{\\fad(200,150)\\pos(95,215)}}“")
                ev.append(f"Dialogue: 4,{T(s0)},{T(s1)},Card,,0,0,0,,{{\\fad(250,150)\\pos(100,380)}}" + "\\N".join(lines))
                src = clean(s.get("card_source"))
                if src:
                    if not src.lower().startswith("source"):
                        src = "Source: " + src
                    ev.append(f"Dialogue: 4,{T(s0)},{T(s1)},Src,,0,0,0,,{{\\fad(250,150)\\pos(100,{380 + 64 * len(lines) + 22})\\c{ACC}&}}{src}")
                prev_card = True
            else:
                pop = "" if first else ("\\fad(250,150)" if prev_card else "")  # the hook is on screen from frame 1
                hl, n = headline(c["title"])
                lw = 26 * len(c["label"]) + 60
                ev.append(f"Dialogue: 3,{T(s0)},{T(s1)},Shape,,0,0,0,,{{{pop}}}" + box(70, 250, lw, 64, PANEL, "60", ACC))
                ev.append(f"Dialogue: 4,{T(s0)},{T(s1)},Label,,0,0,0,,{{{pop}\\pos(98,260)}}{c['label']}")
                ev.append(f"Dialogue: 4,{T(s0)},{T(s1)},Head,,0,0,0,,{{{pop}\\pos(70,350)}}{hl}")
                ul = 350 + 118 * n + 12
                ev.append(f"Dialogue: 3,{T(s0)},{T(s1)},Shape,,0,0,0,,{{{pop}}}" + box(72, ul, 150, 10, ACC, "00"))
                if c["detail"]:
                    ev.append(f"Dialogue: 4,{T(s0)},{T(s1)},Detail,,0,0,0,,{{{pop}\\pos(70,{ul + 40})}}"
                              + "\\N".join(textwrap.wrap(c["detail"], 30)[:2]))
                prev_card = False
            first = False
            ev += captions(s, s0, "\\pos(540,1250)")
            t = s1
    open(path, "w").write(head + "\n".join(ev) + "\n")


def captions(s, s0, place, size=88, room=W - 90):
    """Word-by-word captions of one line of voice, the spoken word in saffron."""
    T, ev = ms.ass_time, []
    parts = ms.chunks(s["line"])
    letters = sum(len(p) for p in parts) or 1
    speak = s.get("voice", s["dur"] - PAD)
    tt = s0 + 0.05
    for p in parts:
        cd = speak * len(p) / letters
        words = clean(p).upper().split()
        wl = sum(len(w) for w in words) or 1
        fs = cap_size(" ".join(words), size, room)
        wt = tt
        for k, w in enumerate(words):
            wd = cd * len(w) / wl
            shown = " ".join(("{\\c" + ACC + "&}" + x + "{\\c&H00FFFFFF&}") if j == k else x for j, x in enumerate(words))
            ev.append(f"Dialogue: 5,{T(wt)},{T(wt + wd)},Cap,,0,0,0,,{{{place}\\fs{fs}}}{shown}")
            wt += wd
        tt += cd
    return ev


BOLD_X, BOLD_ROOM = 64, 870   # left edge and text width: Instagram's buttons cover the right 150 px, its caption the bottom 320
ANTON_LINE, ANTON_ASC = 1.733, 1.404  # libass sizes a font by its full line (Windows metrics), PIL by its em
BOLD_BASE = 1330              # the headline grows upwards from here, so the captions below never move


def fit_headline(text, room=BOLD_ROOM - 40, biggest=134, smallest=84, most=3):
    """(lines, letter size): the biggest Anton size at which the headline fits in `most` lines without splitting a word."""
    words = text.upper().split() or [""]
    for size in range(biggest, smallest - 1, -5):
        font, lines = ImageFont.truetype(os.path.join(FONTS, "Anton-Regular.ttf"), size), [[]]
        for w in words:
            if lines[-1] and font.getlength(" ".join(lines[-1] + [w])) > room:
                lines.append([])
            lines[-1].append(w)
        if len(lines) <= most and all(font.getlength(" ".join(x)) <= room for x in lines):
            break
    if len(lines) > 1 and len(lines[-1]) == 1 and len(lines[-2]) > 2:  # no single word alone in the box
        lines[-1].insert(0, lines[-2].pop())
        if font.getlength(" ".join(lines[-1])) > room:
            lines[-2].append(lines[-1].pop(0))
    return [" ".join(x) for x in lines], size


def bold_events(chapters, spoken, source, leak):
    """The "bold" look: one headline per line of voice, the spoken words under it, and nothing else but the source."""
    T, ev, t, shown = ms.ass_time, [], 0.0, None
    if leak:  # the label stays on screen the whole time (Sagar, 2026-12-27)
        ev.append(f"Dialogue: 6,{T(0)},{T(spoken)},Shape,,0,0,0,," + box(BOLD_X, 250, 660, 62, "&H002626DC", "00"))
        ev.append(f"Dialogue: 7,{T(0)},{T(spoken)},Label,,0,0,0,,{{\\pos({BOLD_X + 24},259)\\c&H00FFFFFF&}}LEAKED · NOT CONFIRMED")
    if source:
        ev.append(f"Dialogue: 2,{T(0)},{T(spoken)},Src,,0,0,0,,{{\\pos({BOLD_X},1530)}}{source}")
    for ci, c in enumerate(chapters):
        for si, s in enumerate(c["scenes"]):
            s0, s1 = t, t + s["dur"]
            title = c["title"] if ci == 0 and si == 0 else clean(s.get("fact")) or c["title"]
            lines, size = fit_headline(title)
            font = ImageFont.truetype(os.path.join(FONTS, "Anton-Regular.ttf"), size)
            fs = round(size * ANTON_LINE)
            caps = font.getbbox("H")[3] - font.getbbox("H")[1]  # height of a capital letter
            step = caps + 46
            fx = "\\fad(180,0)" if shown not in (None, title) else ""  # on screen from frame 1; no blink while it stays the same
            for i, line in enumerate(lines):
                y = BOLD_BASE - (len(lines) - 1 - i) * step  # the letters stand on this line
                boxed = i == len(lines) - 1
                if boxed:
                    ev.append(f"Dialogue: 3,{T(s0)},{T(s1)},Shape,,0,0,0,,{{{fx}}}"
                              + box(BOLD_X, y - caps - 20, int(font.getlength(line)) + 40, caps + 40, ACC, "00"))
                ev.append(f"Dialogue: 4,{T(s0)},{T(s1)},Quote,,0,0,0,,{{{fx}\\fs{fs}\\pos({BOLD_X + (20 if boxed else 0)},{round(y - size * ANTON_ASC)})"
                          + ("\\c&H0020110B&}" if boxed else "\\c&H00FFFFFF&\\shad4\\4a&H60&}") + line)
            shown = title
            ev += captions(s, s0, f"\\an4\\pos({BOLD_X},1430)\\bord4", 78, BOLD_ROOM)
            t = s1
    return ev


def gradient(path):
    """Soft dark shade at the top (labels, headline, cards) and bottom (source line, waveform) only;
    the pictures keep their natural colours."""
    a = "255*max(0.72*pow(max(0,1-Y/900),1.3),0.75*pow(max(0,(Y-1050)/870),1.5))"
    if TEMPLATE == "bold":  # light shade behind the logo, a strong one behind the headline and captions
        a = "255*max(0.45*max(0,1-Y/300),0.8*min(1,max(0,(Y-700)/600)))"
    ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=black:s={W}x{H}", "-vf",
           f"format=rgba,geq=r=0:g=0:b=0:a='{a}'", "-frames:v", "1", path])


def spoken(t):
    """Hook text as it should be read aloud: ₹75k -> 75 thousand rupees."""
    t = re.sub(r"₹\s?([\d,.]+)\s?[kK]\b", r"\1 thousand rupees", t)
    t = re.sub(r"₹\s?([\d,.]+)\s?(lakh|crore)?", lambda m: f"{m.group(1)} {m.group(2) or ''} rupees".replace("  ", " "), t)
    return " ".join(t.split())


def say_hook_first(scenes, hook):
    """The voice opens on the on-screen hook. Gemini kept writing a plain first line ("Google Photos just launched...")
    under a sharp on-screen question; both 8 Dec reels did. If line 1 doesn't already say the hook, the hook is read
    out first (Claude, from Sagar's reel review, 2026-12-08)."""
    if not hook or not scenes:
        return
    words = {w for w in re.findall(r"[a-z0-9]+", hook.lower()) if len(w) > 3}
    first = set(re.findall(r"[a-z0-9]+", scenes[0]["line"].lower()))
    if words and len(words & first) >= 0.6 * len(words):
        return
    scenes.insert(0, dict(scenes[0], line=spoken(hook), card="", card_source=""))


def hold(picked, count):
    """{line without a picture: line whose picture it borrows}. A neighbour's shot stays on (each at most once more), because
    a full-screen look with a plain graphic behind the headline reads as an empty screen (test reels, 27 Dec 2026)."""
    out = {}
    for i in range(count):
        if i not in picked:
            near = next((j for j in (i - 1, i + 1, i - 2, i + 2) if j in picked and j not in out.values()), None)
            if near is not None:
                out[i] = near
    return out


def is_leak(d):
    """draft.label_leak marks the slides of a leaked story in spec.json."""
    try:
        return any(s.get("leak") for s in json.load(open(os.path.join(d, "spec.json")))["slides"])
    except (OSError, ValueError, KeyError):
        return False


def make_cover(d, work, scenes, source):
    """cover.jpg for Instagram (pipeline/cover.py): the clearest still of the reel's footage. Without a cover the reel is still posted, with its first frame as before."""
    try:
        for f in ("cover.jpg", "cover.txt"):
            if os.path.exists(os.path.join(d, f)):
                os.remove(os.path.join(d, f))
        stills = []
        for i, s in enumerate(scenes):
            if s.get("graphic") or "skip" in s:  # skip = the neighbour's picture, already in the list
                continue
            for k, at in enumerate((0.5, 0.5 + s["dur"] * 0.6) if s.get("clip") else (0.5,)):
                f = os.path.join(work, f"cover{i}-{k}.png")
                ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", os.path.join(work, f"s{i}.mp4"), "-frames:v", "1", f])
                if os.path.exists(f):
                    stills.append(f)
        still = cover.best(stills, cover.headline(d))
        print("cover:", cover.make(d, still, source, leak=is_leak(d)))
    except Exception as e:
        print(f"cover skipped: {str(e)[:200]}")


def main():
    d = sys.argv[1]
    scenes = [s for s in json.load(open(os.path.join(d, "scenes.json"))) if s.get("line", "").strip()]
    hook_file = os.path.join(d, "hook.txt")
    hook = open(hook_file).read().strip() if os.path.exists(hook_file) else ""
    work = os.path.join(d, "short")
    os.makedirs(work, exist_ok=True)

    say_hook_first(scenes, hook)
    short = is_short(d)
    max_len, end_len = (SHORT_LEN, SHORT_END) if short else (MAX_LEN, END)
    (ensure_send_line if short else ensure_follow_line)(scenes)
    nf = os.path.join(d, "next.txt")
    nxt = open(nf).read().strip() if os.path.exists(nf) else ""

    # 1. voice per line; speed up a little if the whole thing would pass max_len
    for i, s in enumerate(scenes):
        ms.tts(s["line"], os.path.join(work, f"a{i}.mp3"))
    raw = [ms.duration(os.path.join(work, f"a{i}.mp3")) for i in range(len(scenes))]
    budget = max_len - end_len - PAD * len(scenes)
    if sum(raw) > budget:
        f = min(sum(raw) / budget, 1.15)
        print(f"  voice {sum(raw):.1f}s > {budget:.1f}s budget, speeding up x{f:.2f}")
        for i in range(len(scenes)):
            a = os.path.join(work, f"a{i}.mp3")
            ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-i", a, "-af", f"atempo={f:.3f}", a + ".tmp.mp3"])
            os.replace(a + ".tmp.mp3", a)
        raw = [ms.duration(os.path.join(work, f"a{i}.mp3")) for i in range(len(scenes))]
    for i, s in enumerate(scenes):
        s["voice"], s["dur"] = raw[i], round(raw[i] + PAD, 2)
    spoken = sum(s["dur"] for s in scenes)
    chapters = chapters_of(scenes)
    if hook and chapters:
        chapters[0]["title"] = clean(hook)

    # 2. a picture per line: stock footage that Gemini has checked against the story, else a branded graphic
    fix_generic_searches(scenes)
    title = hook or scenes[0]["line"]
    picks = footage.choose(scenes, title + ". " + " ".join(s["line"] for s in scenes))
    held = hold(picks, len(scenes)) if TEMPLATE == "bold" else {}
    for i, s in enumerate(scenes):
        if i in held:
            continue
        c = picks.get(i)
        out = os.path.join(work, f"v{i}.mp4" if c and c["kind"] == "video" else f"i{i}.jpg")
        if c and stock.fetch(c, out):
            if c["kind"] == "video":
                s["clip"] = out; continue
            ms.upscale(out)
        else:
            footage.graphic(s, out := os.path.join(work, f"i{i}.jpg"), i, bold=TEMPLATE == "bold")
            s["graphic"] = True
        s["img"], s["stock"] = out, True
    for i, j in held.items():
        scenes[i].update({k: scenes[j][k] for k in ("img", "clip", "stock", "graphic") if k in scenes[j]})
        scenes[i]["skip"] = scenes[j]["dur"] if j < i else 0  # a clip carries on where it stopped
    print(f"pictures: {len(picks)} of {len(scenes)} lines have matched footage, the rest use a graphic")

    # 3. one clip per line (each XF longer for the crossfade), natural colours, slow zoom on stills
    grad = os.path.join(work, "grad.png")
    gradient(grad)
    vids = []
    for i, s in enumerate(scenes):
        dur = s["dur"] + XF
        frames = int(dur * FPS)
        out = os.path.join(work, f"s{i}.mp4")
        if s.get("clip"):
            ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", s["clip"], "-an", "-vf",
                   (f"trim=start={s['skip']},setpts=PTS-STARTPTS," if s.get("skip") else "") +
                   f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},fps={FPS},"
                   "eq=contrast=1.04:saturation=1.08,format=yuv420p", "-frames:v", str(frames),
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out])
        else:
            z = "min(1+0.0006*on,1.12)" if i % 2 == 0 else "max(1.12-0.0006*on,1.0)"
            crop = "" if s.get("stock") else "crop=iw:ih*0.94:0:0,"  # AI images: cut the provider's watermark strip
            ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", s["img"], "-vf",
                   f"{crop}scale=2160:3840:force_original_aspect_ratio=increase:flags=lanczos,crop=2160:3840,"
                   f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
                   "eq=contrast=1.06:saturation=1.12,unsharp=5:5:0.5,format=yuv420p",
                   "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out])
        vids.append((out, dur))
    end = os.path.join(work, "end.mp4")
    ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", ENDCARD, "-vf", f"scale={W}:{H},format=yuv420p",
           "-frames:v", str(int(end_len * FPS)), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", end])
    vids.append((end, end_len))
    total = spoken + end_len

    # 4. voice track + waveform
    with open(os.path.join(work, "alist.txt"), "w") as f:
        for i, s in enumerate(scenes):
            p = os.path.join(work, f"p{i}.wav")
            ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(work, f"a{i}.mp3"), "-af",
                   f"apad=whole_dur={s['dur']}", "-ar", "48000", "-ac", "2", p])
            f.write(f"file '{os.path.abspath(p)}'\n")
    voice = os.path.join(work, "voice.wav")
    ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(work, "alist.txt"), voice])
    wave = os.path.join(work, "wave.mov")
    ms.sh(["ffmpeg", "-y", "-loglevel", "error", "-i", voice, "-filter_complex",
           f"[0:a]showwaves=s={W}x110:mode=cline:draw=full:scale=sqrt:colors=#FF9933:rate={FPS},format=rgba", "-c:v", "png", wave])
    srcs = []
    for s in scenes:
        for part in re.split(r",|\bvia\b|\band\b", re.sub(r"(?i)^source:\s*", "", clean(s.get("card_source")))):
            if part.strip() and part.strip() not in srcs:
                srcs.append(part.strip())
    source = ("Source: " + ", ".join(srcs))[:64] if srcs else ""
    ass = os.path.join(work, "story.ass")
    build_ass(chapters, ass, spoken, source, nxt, total, leak=is_leak(d))

    # 5. compose: crossfades, shade, logo, waveform, text, voice + music
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for v, _ in vids:
        cmd += ["-i", v]
    n = len(vids)
    cmd += ["-i", voice, "-loop", "1", "-i", grad, "-i", LOGO, "-i", wave]
    vi, gi, li, wi = n, n + 1, n + 2, n + 3
    fc = [f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p[n{i}]" for i in range(n)]
    last, off = "n0", 0.0
    for i in range(1, n):
        off += vids[i - 1][1] - XF
        fc.append(f"[{last}][n{i}]xfade=transition=fade:duration={XF}:offset={off:.2f}[x{i}]")
        last = f"x{i}"
    fc.append(f"[{gi}:v]format=rgba[g];[{last}][g]overlay=0:0:shortest=1:enable='lt(t,{spoken:.2f})'[v0]")
    fc.append(f"[{li}:v]scale=96:-1,format=rgba[lg];[v0][lg]overlay=70:60:enable='lt(t,{spoken:.2f})'[v1]")
    fc.append(f"[v1][{wi}:v]overlay=0:{H - 150}:eof_action=pass[v2]" if TEMPLATE != "bold" else f"[{wi}:v]nullsink;[v1]null[v2]")
    fc.append(f"[v2]subtitles='{ass}':fontsdir='{FONTS}'[v]")
    music = glob.glob(os.path.join(HERE, "music", "*.mp3"))
    if music:
        bed, start = stock.pick_music(sorted(music))  # rotate beds + random start (Sagar, 2026-12-08: no repeats)
        cmd += ["-stream_loop", "-1", "-ss", str(start), "-i", bed]
        fc.append(f"[{vi}:a]apad=whole_dur={total:.2f},volume=1.5[vo];[{n + 4}:a]volume='if(lt(t,{spoken:.2f}),{MUSIC_VOL},{MUSIC_END})':eval=frame,"
                  f"afade=t=out:st={total - 1:.2f}:d=1[m];"
                  "[vo][m]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        fc.append(f"[{vi}:a]apad=whole_dur={total:.2f},volume=1.5[a]")
    cmd += ["-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(FPS), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", os.path.join(d, "reel.mp4")]
    ms.sh(cmd)
    make_cover(d, work, scenes, source)
    json.dump([{k: v for k, v in s.items() if k not in ("img", "clip", "stock", "graphic", "voice", "skip")} for s in scenes],
              open(os.path.join(d, "scenes.json"), "w"), indent=1, ensure_ascii=False)
    print(f"story: {os.path.join(d, 'reel.mp4')} {total:.1f}s, {len(chapters)} chapters, {len(scenes)} lines")


if __name__ == "__main__":
    main()
