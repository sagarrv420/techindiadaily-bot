"""Shared helpers: repo paths, state file, Telegram API, Claude client."""
import json, os, subprocess, sys, time, urllib.parse, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STATE = os.path.join(ROOT, "state.json")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
TG = "https://api.telegram.org/bot" + os.environ.get("TELEGRAM_BOT_TOKEN", "")
IST = __import__("datetime").timezone(__import__("datetime").timedelta(hours=5, minutes=30))

# Publishing times (IST) for an approved morning batch: story 1's reel and carousel, stories 2-5 as single images.
SLOTS = {"reel": "09:00", 2: "11:00", 3: "13:00", 4: "15:30", 5: "18:00", "carousel": "20:00"}
REEL_STYLE = os.environ.get("REEL_STYLE", "story")  # story = ~50 s chapter explainer (Sagar, Dec 2026); short = <30 s
MIN_GAP_MIN = 60  # never two posts within an hour (no bulk posting), even if approvals come in late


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
    return os.environ.get("TELEGRAM_CHAT_ID") or state.get("owner_chat_id")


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
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)["result"]
    except urllib.error.HTTPError as e:
        print(f"Telegram {method} error {e.code}: {e.read().decode(errors='replace')[:300]}")
        return None


def say(chat, text, buttons=None):
    p = {"chat_id": chat, "text": text[:4096], "disable_web_page_preview": True}
    if buttons:
        p["reply_markup"] = {"inline_keyboard": buttons}
    return tg("sendMessage", p)


def send_draft(chat, draft_id, d, info=None):
    """Send one draft with its buttons. main = carousel album + reel video; single = one image."""
    info = info or {}
    kind, rank = info.get("kind", "main"), info.get("rank", 1)
    slides = sorted((f for f in os.listdir(d) if f.startswith("slide-") and f.endswith(".png")), key=lambda f: int(f[6:-4]))
    if len(slides) == 1:
        tg("sendPhoto", {"chat_id": chat}, files={"photo": os.path.join(d, slides[0])}, timeout=120)
    else:
        media, files = [], {}
        for i, f in enumerate(slides[:10]):
            media.append({"type": "photo", "media": f"attach://p{i}"})
            files[f"p{i}"] = os.path.join(d, f)
        tg("sendMediaGroup", {"chat_id": chat, "media": json.dumps(media)}, files=files, timeout=180)
    if kind == "main" and os.path.exists(os.path.join(d, "reel.mp4")):
        tg("sendVideo", {"chat_id": chat, "caption": "🎬 Reel with voiceover"},
           files={"video": os.path.join(d, "reel.mp4")}, timeout=300)
    caption = open(os.path.join(d, "caption.txt")).read().strip()
    sources = open(os.path.join(d, "sources.txt")).read().strip() if os.path.exists(os.path.join(d, "sources.txt")) else ""
    if kind == "main":
        head = f"1️⃣ REEL + CAROUSEL · {draft_id}"
        when = f"If approved: reel at {fmt_slot(SLOTS['reel'])}, carousel at {fmt_slot(SLOTS['carousel'])} IST."
        buttons = [[{"text": "✅ Approve", "callback_data": f"approve:{draft_id}"},
                    {"text": "❌ Reject (use story 2)", "callback_data": f"reject:{draft_id}"}]]
    else:
        head = f"{rank}️⃣ IMAGE POST · {draft_id}"
        when = f"If approved: posted at {fmt_slot(SLOTS.get(rank, '18:00'))} IST."
        buttons = [[{"text": "✅ Approve", "callback_data": f"approve:{draft_id}"},
                    {"text": "⏭ Skip", "callback_data": f"skip:{draft_id}"}]]
    text = f"{head}\n\n{caption}\n\n🔗 Sources:\n{sources}\n\n{when}\nCheck facts, prices and dates against the sources. Reply to this message with a change to edit it."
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
        r = run([sys.executable, "pipeline/make_story.py", d])  # ~50 s explainer in chapters
        print(r.stdout[-500:], r.stderr[-1000:])
    if os.path.exists(os.path.join(d, "scenes.json")) and (r is None or r.returncode != 0):
        r = run([sys.executable, "pipeline/make_short.py", d])  # faceless short under 30 s
        print(r.stdout[-500:], r.stderr[-1000:])
    if r is None or r.returncode != 0:
        r = run([sys.executable, "pipeline/make_reel.py", d])  # fallback: slideshow Reel
        print(r.stdout[-500:], r.stderr[-1000:])
