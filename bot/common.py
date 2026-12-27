"""Shared helpers: repo paths, state file, Telegram API, Claude client."""
import datetime, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STATE = os.path.join(ROOT, "state.json")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
TG = "https://api.telegram.org/bot" + os.environ.get("TELEGRAM_BOT_TOKEN", "")
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

# Two batches a day so something goes out morning to night (Sagar, 2026-12-05). Quality over volume: each batch is
# the top 3 stories = 4 posts (story 1 as reel + carousel, stories 2-3 as 3-slide image posts), 8 posts a day.
# Times are IST, picked for peak Indian audience hours; nothing between 11 PM and 7 AM.
# The evening batch's last post moved from 7:30 AM next day to 10 PM the same evening, and story 3 from 9:30 to 9 PM to
# keep the 45-min gap (Sagar approved Claude's schedule suggestions, 2026-12-09). Morning-before-noon pm slots would still
# fall on the next day (slot_at).
# Slots sit on :00/:30 because the poll workflow checks at those times.
BATCHES = {
    "am": {"name": "Morning", "icon": "☀️", "draft": "06:00", "approve_by": "09:00",
           "slots": {"reel": "09:00", 2: "12:30", 3: "15:00", 4: "17:00", 5: "16:00", "carousel": "15:00"}},
    "pm": {"name": "Evening", "icon": "🌙", "draft": "15:00", "approve_by": "18:00",
           "slots": {"reel": "18:00", 2: "20:00", 3: "21:00", 4: "22:00", "carousel": "20:00"}},
}
# A third daily reel (Sagar approved, 2026-12-09): reels drive all discovery and image posts reach 0-2 accounts, so the
# morning batch's story 2 (12:30 PM) is a reel too. It replaces that image post, so the
# day still has 8 posts: reels at 9 AM, 12:30 PM and 6 PM. Ranks listed here are made and posted as reels.
REEL_RANKS = {"am": (1, 2), "pm": (1,)}
# Saturday's morning batch has one more post (Sagar, 2026-12-11: "for the 5 pm post add a reel also on the same topic"):
# the AI India 2027 bulletin goes out as a reel at 5 PM (rank 4's slot) and as its carousel at 4 PM (rank 5), so the
# afternoon runs 3, 4, 5, 6 PM, one hour apart. Rank 5 exists only on Saturdays.
SLOTS = BATCHES["am"]["slots"]  # morning slots (kept for older callers)
# The reel's story is no longer reposted as a carousel: viewers saw the same story twice a day (Claude, from Sagar's
# reel review, 2026-12-08). Its old carousel slot now carries a 4th story as an image post, so a batch is still 4 posts.
# "carousel" stays in the slots only for items queued before this change.
BATCH_SIZE = 4  # stories per batch when image posts are on: 1 reel + 3 image posts
# Image posts are off (Sagar, 2026-12-27): 76 of them reached 44 accounts in total, while phone reels reach about 95 each.
# Only the reel slots are filled now (9 AM, 12:30 PM, 6 PM; Saturday's AI reel; Sunday's recap). True brings them back.
IMAGE_POSTS = False
REEL_POOL = 6   # stories researched per batch when only reels are made, so there is a choice and a spare
MIN_SCORE = 6   # image-post stories (2-3) must score at least this out of 10, else the slot is left empty
REEL_STYLE = os.environ.get("REEL_STYLE", "story")  # story = ~30 s chapter explainer (Sagar chose 30 s over 50 s, 2026-12-06); short = <30 s
POST_HOURS = (7, 23)  # IST [from, to): nothing posts between 11 PM and 7 AM, even late items (Claude, 2026-12-07)
MIN_GAP_MIN = 45  # never two posts within 45 min (no bulk posting), even if approvals come in late or GitHub runs late

# Weekly recap (Sagar, 2026-12-06: "a weekly post with all what we have learnt in the week"): every Sunday one extra
# reel, "This week in tech: what India needs to know", made from the week's posted stories. It is the only extra post
# of the week. Made from 4 PM IST, posted at 7 PM IST: 60 min away from the evening reel (6 PM) and carousel (8 PM).
RECAP_DAY = 6          # Sunday (Monday = 0); None switches the recap off
RECAP_MAKE_FROM = 16   # IST hour from which the recap draft is made (it needs a few hours of buffer before its slot)
RECAP_SLOT = "19:00"


# Posting volume after Instagram's anti-spam block (Sagar chose "4 a day for a week", 2026-12-05): no new batch on
# 6 Dec (only the 5 approved leftovers go out, spread through the day), then the morning batch only (4 posts a day)
# up to and including 13 Dec, then both batches again. A /batch sent by Sagar in Telegram still always works.
# Sagar lifted the limit early on 7 Dec, 8:27 PM ("Run evening batches also"): both batches daily from 7 Dec.
QUIET_DAYS = set()  # 6 Dec was quiet; Sagar wants fresh news daily instead (5 Dec, 8:40 PM)
ONE_BATCH_UNTIL = "2026-12-06"


# Autopilot (Sagar, 2026-12-06: "make the posts autonomous"): drafts are checked automatically (poll.check_draft) and,
# if they pass, approved for their usual slots with no tap needed. Telegram then only reports what happened; ❌/⏭ under a
# draft still stops it. One switch: the repo variable AUTO_APPROVE (1 = on, the default; 0 = back to manual approval).
# /auto and /manual in Telegram flip it too and win over the variable until flipped again.
AUTO_APPROVE_DEFAULT = os.environ.get("AUTO_APPROVE", "").strip().lower() not in ("0", "false", "no", "off")  # unset = on


def auto_mode(state=None):
    """True when drafts are approved automatically (autopilot), False for manual approval in Telegram."""
    state = state if state is not None else load_state()
    v = state.get("auto_approve")
    return AUTO_APPROVE_DEFAULT if v is None else bool(v)


def batch_scheduled(bid):
    """False if the scheduled/catch-up run should not make batch bid (e.g. 2026-12-07-pm) because of the volume limit."""
    day = str(bid)[:10]
    if day in QUIET_DAYS:
        return False
    return not (day <= ONE_BATCH_UNTIL and period_of(bid) == "pm")


def period_of(batch):
    """'am' or 'pm' from a batch id: 2026-12-05-am, 2026-12-05-pm (older ids like 2026-12-04 were morning batches)."""
    return "pm" if str(batch or "").endswith("-pm") else "am"


def current_period(t=None):
    """Which batch a run belongs to: before noon IST = morning, from noon = evening."""
    t = t or datetime.datetime.now(IST)
    return "am" if t.hour < 12 else "pm"


def batch_id(t=None):
    t = t or datetime.datetime.now(IST)
    return f"{t:%Y-%m-%d}-{current_period(t)}"


# A scheduled or catch-up run only makes a batch inside its window. GitHub ran the 3 PM backup crons ~9 h late on 6 Dec
# (12:11 AM IST on 7 Dec), and that run tried to make the 7 Dec MORNING batch at midnight with stale news, which would
# also break the 12 h freshness check for the 5 PM post (Claude, 2026-12-07). /batch from Sagar ignores this.
BATCH_WINDOWS = {"am": (5, 12), "pm": (14, 20)}  # IST hours [from, to)


def in_batch_window(t=None):
    t = t or datetime.datetime.now(IST)
    lo, hi = BATCH_WINDOWS[current_period(t)]
    return lo <= t.hour < hi


def has_batch(state, bid):
    """True if the batch bid (e.g. 2026-12-05-am) was already made; old ids without -am/-pm count as morning."""
    return any(str(v.get("batch") or "")[:10] == bid[:10] and period_of(v.get("batch")) == period_of(bid)
               and not is_recap(v.get("batch")) for v in state["drafts"].values())


def is_recap(batch):
    """Weekly recap drafts carry batch ids like 2026-12-13-recap."""
    return str(batch or "").endswith("-recap")


def reel_ranks(batch):
    """Story ranks of a batch that are reels (1 always; 2 too in the morning batch)."""
    return (1,) if is_recap(batch) else REEL_RANKS.get(period_of(batch), (1,))


def slot_hhmm(batch, what, rank=None):
    if is_recap(batch):
        return RECAP_SLOT
    slots = BATCHES[period_of(batch)]["slots"]
    if what == "reel" and rank and rank != 1 and rank in slots:  # a second reel (REEL_RANKS) takes its rank's slot
        return slots[rank]
    return slots[what] if what in ("reel", "carousel") else slots.get(rank, slots[max(k for k in slots if isinstance(k, int))])


def slot_at(batch, what, rank=None):
    """Exact IST time of a post in a batch. Evening times before noon are the next morning."""
    hhmm = slot_hhmm(batch, what, rank)
    h, m = map(int, hhmm.split(":"))
    try:
        day = datetime.date.fromisoformat(str(batch)[:10])
    except ValueError:
        day = datetime.datetime.now(IST).date()
    t = datetime.datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    if period_of(batch) == "pm" and h < 12:
        t += datetime.timedelta(days=1)
    return t


def schedule_lines(batch, n=BATCH_SIZE, reels=None, images=IMAGE_POSTS):
    """Human-readable posting times of a batch, in posting order, for Telegram."""
    def when(what, rank=None):
        t = slot_at(batch, what, rank)
        nxt = " (next day)" if t.date() > datetime.date.fromisoformat(str(batch)[:10]) else ""
        return fmt_slot(slot_hhmm(batch, what, rank)) + nxt
    reels = reel_ranks(batch) if reels is None else reels
    posts = [(slot_at(batch, "reel", r), f"{r}️⃣ Reel {when('reel', r)}") for r in reels if r <= max(n, 1)]
    posts += [(slot_at(batch, "image", r), f"{r}️⃣ Image post {when('image', r)}") for r in range(2, n + 1) if images and r not in reels]
    return [line for _, line in sorted(posts)]


# What a story is about, from its headline, so a day's reels cover different kinds of tech news (Sagar, 27 Dec 2026: "i dont
# need only phone stories, i need techindia daily which includes all latest updates"). First match wins.
POLICY = re.compile(r"\b(bans?|banned|court|lawsuit|sue[sd]?|fined|regulator|antitrust|probes?|settle[sd]?|settlement|outage|"
                    r"ipo|stake|layoffs?)\b", re.I)
TOPICS = [
    ("rules and business", POLICY),
    ("money and scams", re.compile(r"\b(upi|rbi|npci|banks?|banking|payments?|paytm|phonepe|bharatpe|cred|frauds?|scams?|"
                                   r"fraudsters|aadhaar)\b", re.I)),
    ("space", re.compile(r"\b(isro|nasa|spacex|starlink|satellites?|rockets?|gaganyaan|chandrayaan|moon|mars|orbit)\b", re.I)),
    ("cars and robots", re.compile(r"\b(evs?|tesla|cybercab|robotaxi|electric (car|scooter|bike|vehicle)s?|ola electric|ather|robots?|humanoids?)\b", re.I)),
    ("phones and gadgets", re.compile(
        r"\b(phones?|smartphones?|iphones?|galaxy|pixel|oneplus|redmi|xiaomi|oppo|vivo|iqoo|realme|poco|motorola|"
        r"nothing (phone|ear)|lava|cmf|infinix|tecno|razr|reno|honor|huawei|foldables?|tablets?|ipads?|macbooks?|laptops?|"
        r"chromebooks?|smartwatch(es)?|galaxy watch|apple watch|pixel watch|earbuds|airpods|headphones|smart ?tvs?|"
        r"playstation|ps5|ps6|xbox)\b", re.I)),
    ("AI", re.compile(r"\b(ai|openai|chatgpt|gpt|claude|anthropic|gemini|deepmind|deepseek|copilot|llms?|agents?)\b", re.I)),
    ("apps", re.compile(r"\b(whatsapp|instagram|facebook|youtube|telegram|snapchat|messaging|browsers?|chrome|google (maps|search)|apps?)\b",
                        re.I)),
]


def topic(title):
    """The kind of story, or None when no word gives it away (such a story never counts as a repeat of a topic)."""
    return next((name for name, words in TOPICS if words.search(title or "")), None)


# Instagram's reels no longer go to YouTube (Sagar, 27 Dec 2026: "can you stop the youtube reels same content from instagram").
# True brings the automatic uploads back. Shorts already on the channel stay there.
REELS_TO_YOUTUBE = False


def for_youtube(info):
    """Whether a reel posted on Instagram is also uploaded to YouTube. Sunday's recap never is, because it retells other
    reels. info = the draft's entry in state.json."""
    return REELS_TO_YOUTUBE and info.get("kind") != "recap"


def fmt_slot(hhmm):
    h, m = map(int, hhmm.split(":"))
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"


def load_state():
    try:
        return json.load(open(STATE))
    except FileNotFoundError:
        return {"offset": 0, "owner_chat_id": None, "drafts": {}}


def save_state(s):
    with open(STATE, "w") as f:
        json.dump(s, f, indent=2, ensure_ascii=False)


def owner(state):
    # strip: a secret pasted on a phone can carry a stray space or newline and then no chat would match (security check, 2026-12-06)
    return (os.environ.get("TELEGRAM_CHAT_ID") or "").strip().strip('"') or state.get("owner_chat_id")


# ---------- Telegram ----------
def tg(method, params=None, files=None, timeout=60):
    url = f"{TG}/{method}"
    if files:
        boundary = "----tib" + str(time.time_ns())
        body = b""
        for k, v in (params or {}).items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, p in files.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{os.path.basename(p)}\"\r\n"
                     f"Content-Type: {'video/mp4' if p.endswith('.mp4') else 'image/png'}\r\n\r\n").encode() + open(p, "rb").read() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=json.dumps(params or {}).encode(),
                                     headers={"Content-Type": "application/json"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            print(f"Telegram {method} error {e.code}: {e.read().decode(errors='replace')[:300]}")
            return None
        except (urllib.error.URLError, OSError) as e:
            # The runner's network dropped ("Network is unreachable") in getUpdates and crashed the whole
            # 8 PM check on 2026-12-09, so a Telegram hiccup must never stop publishing: retry once, carry on.
            print(f"Telegram {method} network error: {e}", flush=True)
            if attempt == 0:
                time.sleep(5)
    return None


def say(chat, text, buttons=None):
    p = {"chat_id": chat, "text": text[:4096], "disable_web_page_preview": True}
    if buttons:
        p["reply_markup"] = {"inline_keyboard": buttons}
    return tg("sendMessage", p)


def send_draft(chat, draft_id, d, info=None):
    """Send one draft with its buttons. main and recap = reel video (no carousel since 2026-12-08); single = image(s)."""
    info = info or {}
    kind, rank = info.get("kind", "main"), info.get("rank", 1)
    auto = auto_mode()
    slides = sorted((f for f in os.listdir(d) if f.startswith("slide-") and f.endswith(".png")), key=lambda f: int(f[6:-4]))
    if kind in ("recap", "main"):
        pass  # reels go out as a reel only, so only the video is shown
    elif len(slides) == 1:
        tg("sendPhoto", {"chat_id": chat}, files={"photo": os.path.join(d, slides[0])}, timeout=120)
    else:
        media, files = [], {}
        for i, f in enumerate(slides[:10]):
            media.append({"type": "photo", "media": f"attach://p{i}"})
            files[f"p{i}"] = os.path.join(d, f)
        tg("sendMediaGroup", {"chat_id": chat, "media": json.dumps(media)}, files=files, timeout=180)
    if kind in ("main", "recap") and os.path.exists(os.path.join(d, "reel.mp4")):
        tg("sendVideo", {"chat_id": chat, "caption": "🎬 Reel with voiceover"},
           files={"video": os.path.join(d, "reel.mp4")}, timeout=300)
    caption = open(os.path.join(d, "caption.txt")).read().strip()
    sources = open(os.path.join(d, "sources.txt")).read().strip() if os.path.exists(os.path.join(d, "sources.txt")) else ""
    hook_note = os.path.join(d, "hook_note.txt")
    if kind in ("main", "recap") and os.path.exists(hook_note):
        head_extra = "\n" + open(hook_note).read().strip()
    else:
        head_extra = ""
    if kind == "main":
        head = f"1️⃣ REEL · {draft_id}"
        b = info.get("batch")
        when = f"{'Autopilot posts' if auto else 'If approved:'} reel at {fmt_slot(slot_hhmm(b, 'reel'))} IST."
        buttons = [[{"text": "✅ Approve", "callback_data": f"approve:{draft_id}"},
                    {"text": "❌ Reject (use story 2)", "callback_data": f"reject:{draft_id}"}]]
    elif kind == "recap":
        head = f"🗓 WEEKLY RECAP REEL · {draft_id}"
        when = f"{'Autopilot posts it' if auto else 'If approved: posted'} at {fmt_slot(slot_hhmm(info.get('batch'), 'reel'))} IST (reel only)."
        buttons = [[{"text": "✅ Approve", "callback_data": f"approve:{draft_id}"},
                    {"text": "⏭ Skip", "callback_data": f"skip:{draft_id}"}]]
    else:
        head = f"{rank}️⃣ IMAGE POST · {draft_id}"
        when = f"{'Autopilot posts it' if auto else 'If approved: posted'} at {fmt_slot(slot_hhmm(info.get('batch'), 'image', rank))} IST."
        buttons = [[{"text": "✅ Approve", "callback_data": f"approve:{draft_id}"},
                    {"text": "⏭ Skip", "callback_data": f"skip:{draft_id}"}]]
    if auto:  # nothing to approve: the checks run by themselves; the second button still stops the post
        buttons = [buttons[0][1:]]
        tail = "🤖 Autopilot: no tap needed. Tap the button only to stop this post. Reply with a change to edit it."
    else:
        tail = "Check facts, prices and dates against the sources. Reply to this message with a change to edit it."
    text = f"{head}{head_extra}\n\n{caption}\n\n🔗 Sources:\n{sources}\n\n{when}\n{tail}"
    r = say(chat, text, buttons)
    if r and info is not None:
        info["msg_id"] = r.get("message_id")


# ---------- Claude ----------
def claude():
    import anthropic
    return anthropic.Anthropic()


def run(cmd):
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


def render(d, reel=True):
    if not os.path.exists(os.path.join(ROOT, ".render-ready")):
        r = run(["bash", "bot/setup_render.sh"])
        print(r.stdout[-1000:], r.stderr[-1000:])
    r = run([sys.executable, "pipeline/gen_images.py", os.path.join(d, "spec.json"), d])
    print(r.stdout[-2000:], r.stderr[-2000:])
    r = run(["node", "pipeline/render.js", os.path.join(d, "spec.json"), d])
    print(r.stdout[-2000:], r.stderr[-2000:])
    if r.returncode != 0:
        raise RuntimeError("render failed: " + r.stderr[-500:])
    if not reel:
        return
    r = None
    if os.path.exists(os.path.join(d, "scenes.json")) and REEL_STYLE == "story":
        r = run([sys.executable, "pipeline/make_story.py", d])  # ~30 s explainer in chapters
        print(r.stdout[-500:], r.stderr[-1000:])
    spec = json.load(open(os.path.join(d, "spec.json")))
    if any(s.get("leak") for s in spec["slides"]) and (r is None or r.returncode != 0):
        # only make_story puts the LEAKED label on the video, and an unlabelled leak must never be posted
        raise RuntimeError("the reel of a leaked story could not be made with its LEAKED label")
    if os.path.exists(os.path.join(d, "scenes.json")) and (r is None or r.returncode != 0):
        r = run([sys.executable, "pipeline/make_short.py", d])  # faceless short under 30 s
        print(r.stdout[-500:], r.stderr[-1000:])
    if r is None or r.returncode != 0:
        r = run([sys.executable, "pipeline/make_reel.py", d])  # fallback: slideshow Reel
        print(r.stdout[-500:], r.stderr[-1000:])
