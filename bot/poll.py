"""Read new Telegram messages/buttons, act on them, and publish approved posts when their time comes.
Runs every ~30 minutes from GitHub Actions.

Autopilot (common.auto_mode, on by default): every new draft is checked by itself (check_draft) and approved for its
usual slot, or dropped with a note if a check fails; Telegram only reports. ❌ / ⏭ under a draft still stops it.
  /manual -> back to tapping ✅ Approve for every post      /auto -> autopilot again
  /pause  -> stop all posting until /resume                 /resume -> post again
Buttons (manual mode):
  ✅ Approve                 -> queue the post for its time slot (common.BATCHES, IST)
  ❌ Reject (use story 2)    -> reel story dropped; the best remaining story becomes the reel
  ⏭ Skip                    -> single-image post dropped for the day
Commands from the owner chat:
  /batch   -> make a full batch now (3 stories; morning batch before noon IST, evening batch after)
  /draft   -> make one extra reel draft now
  /status  -> pending drafts and the publishing queue
  /postnow -> post everything already approved right away (ignores the time slots); also "post now"
  /approveall -> approve every pending draft for its usual slot; also "approve all"
  /report  -> the weekly numbers report now (it also comes by itself on Sunday evenings)
  /youtube -> new Google code to (re)connect YouTube Shorts uploads (or switch channel)
  reply "approve" / "skip" to a draft -> same as its buttons; short words like "ok" or "done" are never edit requests
  a reply to a draft message (or any text) -> change request for that draft (or the latest pending one)
The first chat that sends /start or "hi" becomes the owner (unless TELEGRAM_CHAT_ID is set).
"""
import datetime, os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(__file__))
from common import (ROOT, IST, BATCHES, MIN_GAP_MIN, POST_HOURS, fmt_slot, slot_at, slot_hhmm, period_of, load_state, save_state,
                    owner, tg, say, run, batch_id, has_batch, batch_scheduled, auto_mode, RECAP_DAY, RECAP_MAKE_FROM,
                    RECAP_SLOT, for_youtube)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import youtube  # noqa: E402  (YouTube Shorts upload, pipeline/youtube.py)


APPROVE_WORDS = {"approve", "approved", "yes", "post", "post it", "go"}
SKIP_WORDS = {"skip", "reject", "drop"}
ACK_WORDS = {"ok", "okay", "done", "thanks", "thank you", "hi", "hello", "fine", "good", "nice", "great"}


def now():
    return datetime.datetime.now(IST)


def latest_pending(state):
    p = [k for k, v in state["drafts"].items() if v["status"] == "pending"]
    main = [k for k in p if state["drafts"][k].get("kind", "main") == "main"]
    return (main or p or [None])[-1]


def approve(state, chat, draft_id, auto=False):
    info = state["drafts"].get(draft_id)
    if not info or info["status"] != "pending":
        say(chat, f"{draft_id} is not waiting for approval (status: {info and info['status']})."); return
    info["status"] = "approved"
    q = state.setdefault("queue", [])
    b, rank = info.get("batch"), info.get("rank")
    kind = info.get("kind", "main")
    # The reel story is a reel only; its carousel repeated the same story later the same day (2026-12-08)
    items = {"main": ["reel"], "recap": ["reel"]}.get(kind, ["image"])
    msg = []
    for what in items:
        at = slot_at(b, what, rank)  # a slot that has already passed goes out in the next free check
        q.append({"draft": draft_id, "what": what, "at": at.isoformat()})
        day = "" if at.date() == now().date() else " tomorrow"
        msg.append(f"{what} at {fmt_slot(slot_hhmm(b, what, rank))}{day}" if at > now() else f"{what} in the next free slot (soon)")
    q.sort(key=lambda x: x["at"])
    save_state(state)
    say(chat, f"{'🤖 Checks passed, auto-approved' if auto else '✅ Approved'} {draft_id}: " + ", ".join(msg) + " IST.")


# ---------- Autopilot: automatic checks instead of Sagar's look at each draft ----------
AUTO_MAX_AGE_H = 12  # only drafts made in the last 12 h are auto-approved; older leftovers wait for a tap


def _stem(w):
    """bans, banned, banning -> ban, so a reworded headline still matches (Meta glasses ran on 25 and 27 Dec 2026)."""
    for end in ("ned", "ning", "ing", "ed", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            return w[:-len(end)]
    return w


def _words(t):
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if (len(w) > 3 and w not in ("over", "with", "from", "after", "into"))
            or w.isdigit()}


def _similar(a, b):
    """Same story = mostly the same words AND at least 2 shared real words. Version numbers alone don't count:
    "apple ios 27 3" matched "apple homeview 27 3" and the iOS 27.3 post was dropped as a repeat (2026-12-15)."""
    a, b = _words(a), _words(b)
    shared = a & b
    return (bool(a and b) and len(shared) / len(a | b) >= 0.6
            and sum(1 for w in shared if not w.isdigit()) >= 2)


def check_draft(state, draft_id):
    """The checks a draft must pass to be posted without a tap. Returns a list of problems (empty = good to post)."""
    info = state["drafts"].get(draft_id, {})
    d = os.path.join(ROOT, "drafts", draft_id)
    problems = []
    if not os.path.isdir(d):
        return ["the draft folder is missing"]
    cap = open(os.path.join(d, "caption.txt")).read().strip() if os.path.exists(os.path.join(d, "caption.txt")) else ""
    if len(cap) < 60:
        problems.append("the caption is missing or too short")
    elif re.search(r"\{\{|\}\}|lorem ipsum|TODO|as an ai\b|\[insert", cap, re.I):
        problems.append("the caption has placeholder text in it")
    if info.get("facts") == "wrong":  # first fact check (draft.check_facts): still not true after its corrections
        problems.append("the fact check found something wrong: " + "; ".join(info.get("facts_wrong") or ["see the log"]))
    src = open(os.path.join(d, "sources.txt")).read() if os.path.exists(os.path.join(d, "sources.txt")) else ""
    if not re.search(r"https?://\S+\.\S+", src):
        problems.append("no source link behind the facts")
    slides = [f for f in os.listdir(d) if re.fullmatch(r"slide-\d+\.png", f)]
    if not slides or "slide-1.png" not in slides:
        problems.append("the images didn't render")
    elif any(os.path.getsize(os.path.join(d, f)) < 20_000 for f in slides):
        problems.append("an image looks blank (file too small)")
    elif info.get("kind", "main") == "main" and len(slides) < 2:
        problems.append("the carousel has only one slide")
    if info.get("kind", "main") in ("main", "recap"):
        reel = os.path.join(d, "reel.mp4")
        if not os.path.exists(reel) or os.path.getsize(reel) < 500_000:
            problems.append("the reel video didn't render")
        else:
            dur = _duration(reel)
            if dur is not None and not 8 <= dur <= 90:
                problems.append(f"the reel is {dur:.0f} s long (expected 8-90 s)")
    if info.get("kind") == "recap" or info.get("series"):
        return problems  # the recap and weekly series posts retell the week's posted stories by design, so the repeat checks below don't apply
    # Never post the same story twice: compare with everything already posted or queued in the last 7 days.
    cutoff = now() - datetime.timedelta(days=7)
    title = info.get("title", "")
    for k, v in state["drafts"].items():
        if k == draft_id or v.get("status") not in ("approved", "published"):
            continue
        try:
            recent = datetime.datetime.fromisoformat(v.get("created", "")) >= cutoff
        except ValueError:
            recent = True
        if recent and _similar(title, v.get("title", "")):
            problems.append(f"same story as {k}, already posted or scheduled"); break
    log = os.path.join(ROOT, "posted.log")
    if os.path.exists(log) and not any(p.startswith("same story") for p in problems):
        slug = re.sub(r"^\d{4}-\d\d-\d\d(-[ap]m)?-\d+-", "", draft_id).replace("-", " ")
        for line in open(log).read().splitlines()[-60:]:
            m = re.search(r"drafts/(\S+?)(#|\s)", line + " ")
            if m and m.group(1) != draft_id and _similar(slug, re.sub(r"^\d{4}-\d\d-\d\d(-[ap]m)?-\d+-", "", m.group(1)).replace("-", " ")):
                problems.append(f"same story as {m.group(1)}, already posted"); break
    return problems


def _duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=30)
        return float(r.stdout.strip())
    except Exception:  # no ffprobe on the runner: size check above is enough
        return None


def auto_approve(state, chat):
    """Autopilot: check every fresh pending draft and approve it for its slot, or drop it and say why.
    A failed reel story hands its slot to the best image story of the batch (same as ❌ Reject)."""
    if not auto_mode(state):
        return
    for k in [k for k, v in state["drafts"].items() if v["status"] == "pending"]:
        state = load_state()
        info = state["drafts"].get(k, {})
        if info.get("status") != "pending":
            continue
        try:
            fresh = now() - datetime.datetime.fromisoformat(info.get("created", "")) < datetime.timedelta(hours=AUTO_MAX_AGE_H)
        except ValueError:
            fresh = False
        if not fresh:
            continue
        problems = check_draft(state, k)
        if not problems:
            approve(state, chat, k, auto=True)
            continue
        not_posting(state, chat, k, "; ".join(problems))


def not_posting(state, chat, k, why):
    """Drop a draft that failed a check and say why. A failed reel hands its slot to the next story of its batch."""
    info = state["drafts"].get(k, {})
    if info.get("kind") == "recap":
        drop(state, k, "skipped")
        say(chat, f"🤖 Not posting this week's recap ({k}): {why}.")
    elif info.get("series"):  # the AI India 2027 reel/carousel: just skip it, never hand its slot to another story
        drop(state, k, "skipped")
        say(chat, f"🤖 Not posting {k} (weekly series): {why}.")
    elif info.get("kind", "main") == "main":
        drop(state, k, "rejected")
        spare = spare_story(state, info.get("batch"))
        if spare:
            drop(state, spare, "promoted")
            say(chat, f"🤖 Not posting {k}: {why}. Story {state['drafts'][spare].get('rank', 2)} becomes the reel instead.")
            make_draft(["--promote", spare, "--rank", str(info.get("rank") or 1)])
        elif has_spare(state, info.get("batch")):
            say(chat, f"🤖 Not posting {k}: {why}. The next story becomes the reel instead.")
            make_draft(["--promote-spare", info["batch"], "--rank", str(info.get("rank") or 1)])
        else:
            say(chat, f"🤖 Not posting {k}: {why}. No other story left in this batch, so this reel slot stays empty.")
    else:
        drop(state, k, "skipped")
        say(chat, f"🤖 Not posting {k}: {why}. Its slot stays empty.")


def remind(state, chat):
    """In the last 45 minutes before a batch's approval deadline (9 AM / 6 PM), nudge once about drafts still waiting."""
    if auto_mode(state):
        return
    for k, v in state["drafts"].items():
        if v["status"] != "pending" or v.get("reminded") or v.get("kind") == "recap":
            continue
        b = v.get("batch")
        deadline = slot_at(b, "reel")
        if deadline - datetime.timedelta(minutes=45) <= now() < deadline:
            pend = [x for x, y in state["drafts"].items() if y["status"] == "pending" and y.get("batch") == b]
            for x in pend:
                state["drafts"][x]["reminded"] = True
            save_state(state)
            name = BATCHES[period_of(b)]["name"].lower()
            say(chat, f"⏰ {len(pend)} post(s) of the {name} batch still need your ✅ before {fmt_slot(BATCHES[period_of(b)]['approve_by'])}:\n"
                      + "\n".join(f"• {x}" for x in pend))
            return


def drop(state, draft_id, status):
    if draft_id in state["drafts"] and state["drafts"][draft_id]["status"] in ("pending", "approved"):
        state["drafts"][draft_id]["status"] = status
    state["queue"] = [x for x in state.get("queue", []) if x["draft"] != draft_id]
    save_state(state)


def spare_story(state, batch):
    """Best remaining single-image story of the same batch (not yet published)."""
    c = [(bool(v.get("leak")), v.get("rank", 9), k) for k, v in state["drafts"].items()
         if v.get("batch") == batch and v.get("kind") == "single" and not v.get("series") and v["status"] in ("pending", "approved")]
    return min(c)[2] if c else None


def has_spare(state, batch):
    """A story of this batch is left for the reel slot."""
    sp = state.get("spares") or {}
    return bool(batch and sp.get("batch") == batch and sp.get("stories"))


AUTO_STORY = False  # True = every published reel is also posted to the Story (Sagar switched this off, 2026-12-04)
AUTO_FACEBOOK = False  # True = every Instagram post also goes to the Facebook Page right after (Sagar: Instagram only for now, 2026-12-04)
YOUTUBE_KIT = True  # after a reel goes live, send the video + a ready title/description to Telegram for YouTube Shorts (growth plan, 2026-12-05)
# Once YouTube is connected (youtube_token.enc + YT_CLIENT_* secrets) the reel is uploaded instead; the kit is the fallback.


def youtube_kit(chat, draft_id):
    """YouTube shares ad money with creators in India and Instagram doesn't, so every news reel also goes to YouTube Shorts.
    Before YouTube is connected (or if an upload fails), this sends Sagar the file and the words to copy so he can
    upload from his phone. A failure here never touches the Instagram post."""
    d = os.path.join(ROOT, "drafts", draft_id)
    video = os.path.join(d, "reel.mp4")
    if not os.path.exists(video):
        return
    try:
        title, desc, _ = youtube.shorts_text(d)
        tg("sendVideo", {"chat_id": chat, "caption": "▶️ Same reel for YouTube Shorts: save this video, then in the YouTube app "
                                                     "tap + → Upload a video. The title and description to paste are in the next "
                                                     "two messages."}, files={"video": video}, timeout=300)
        say(chat, title)
        say(chat, desc)
    except Exception as e:
        print("youtube kit failed:", e)


def youtube_upload(chat, draft_id):
    """Sagar (2026-12-05): "can you do it for me". The reel he approved for Instagram also goes to YouTube Shorts.
    Runs in its own process (like publish.py) and falls back to the Telegram kit if YouTube refuses."""
    r = run([sys.executable, "pipeline/youtube.py", "--upload", os.path.join("drafts", draft_id)])
    out = r.stdout + r.stderr
    print(out[-800:], flush=True)
    m = re.search(r"YOUTUBE: (\S+) (\S+) ?(.*)", out)
    if m and m.group(1) != "None":
        url, privacy, note = m.group(1), m.group(2), m.group(3).strip()
        if privacy in ("public", "-"):
            say(chat, f"▶️ Also on YouTube Shorts: {url}" + (f" ({note})" if note else ""))
        else:
            say(chat, f"⚠️ Uploaded to YouTube, but YouTube made it {privacy}: {url} {note}\n"
                      "Open it in the YouTube Studio app and set it to Public if you can.")
        return
    if m:  # already uploaded earlier
        return
    err = (re.search(r"YOUTUBE_ERROR: (.*)", out) or re.search(r"(.{0,300})$", out.strip())).group(1)
    say(chat, f"⚠️ The YouTube upload didn't work ({err[:300]}). Here's the reel to upload by hand instead:")
    youtube_kit(chat, draft_id)


def youtube_connect(chat):
    """/youtube: Google code on Telegram, wait up to 15 min for Sagar to type it, then upload reels he missed."""
    if not (youtube.CID and youtube.SECRET):
        say(chat, "YouTube isn't set up yet: the GitHub secrets YT_CLIENT_ID and YT_CLIENT_SECRET are missing.")
        return
    r = run([sys.executable, "pipeline/youtube.py", "--connect", "--max-wait", "900"])
    print((r.stdout + r.stderr)[-600:], flush=True)
    if r.returncode == 0:
        r = run([sys.executable, "pipeline/youtube.py", "--catch-up", "48"])
        print((r.stdout + r.stderr)[-800:], flush=True)


def youtube_reminder(state, chat):
    """A sign-in made while the Google app was in Testing ends 7 days after consent: remind Sagar once, on day 6, in
    the daytime. Sign-ins made after the app was published (2026-12-05) don't expire, so nothing is sent for them."""
    ends = youtube.expires_at() if youtube.connected() else None
    at = youtube.connected_at()
    if not ends or state.get("yt_reminded") == at.isoformat() or not 9 <= now().hour < 21:
        return
    if datetime.datetime.now(datetime.timezone.utc) >= ends - datetime.timedelta(days=1):
        ends = ends.astimezone(IST)
        say(chat, f"🔁 The YouTube sign-in ends around {ends:%a %d %b, %I:%M %p} (Google's 7-day limit for test apps). "
                  "Send /youtube when you have a minute: you'll get a code to type at google.com/device (sign in as the "
                  "channel's account). Until then reels still go to YouTube.")
        state["yt_reminded"] = at.isoformat()
        save_state(state)


WEEKLY_DAY, WEEKLY_HOUR = 6, 19  # Sunday from 7 PM IST


def weekly_report(state, chat, forced=False):
    """Sunday-evening numbers report (or /report and poll.py --weekly). Never blocks posting if Instagram refuses it."""
    week = now().strftime("%G-W%V")
    if not forced and not (now().weekday() == WEEKLY_DAY and now().hour >= WEEKLY_HOUR
                           and (state.get("weekly") or {}).get("week") != week and state.get("weekly_failed") != week):
        return
    try:
        import weekly
        text = weekly.report(state)
        state.pop("weekly_failed", None)
        save_state(state)
        say(chat, text)
    except BaseException as e:  # publish.call exits on API errors
        print("weekly report failed:", e)
        state["weekly_failed"] = week
        save_state(state)
        if forced:
            say(chat, f"⚠️ The weekly report failed: {str(e)[-300:]}")


def weekly_recap(state, chat):
    """Sunday from RECAP_MAKE_FROM IST: make the weekly recap reel (once a week; posted at RECAP_SLOT).
    Tried once per Sunday, so a failure never repeats the 10-minute draft run every 30 minutes."""
    t = now()
    slot_h = int(RECAP_SLOT.split(":")[0])
    if RECAP_DAY is None or t.weekday() != RECAP_DAY or not RECAP_MAKE_FROM <= t.hour < slot_h:
        return  # made before the slot only: a recap after 7 PM would crowd the evening posts
    day = f"{t:%Y-%m-%d}"
    if state.get("recap_tried") == day or any(v.get("batch") == day + "-recap" for v in state["drafts"].values()):
        return
    state["recap_tried"] = day
    save_state(state)
    make_draft(["--recap"])


def publish_fb(chat, draft_id, what):
    """Same post on the Facebook Page. A Facebook failure never marks the Instagram post as failed."""
    cmd = [sys.executable, "pipeline/publish_fb.py", "--dir", os.path.join("drafts", draft_id)] + (["--reel"] if what == "reel" else [])
    r = run(cmd)
    out = (r.stdout + r.stderr).replace(os.environ.get("IG_ACCESS_TOKEN", "~~"), "***")
    print(out[-8000:], flush=True)  # the whole publish log (every upload attempt)
    m = re.search(r"PUBLISHED: (\S+)", out)
    state = load_state()
    info = state["drafts"].get(draft_id, {})
    if m:
        info.setdefault("links", {})["fb_" + what] = m.group(1)
        say(chat, f"📘 Also on Facebook ({what}): {m.group(1)}")
    else:
        say(chat, f"⚠️ Instagram is fine, but posting to Facebook failed ({what}):\n{out[-400:]}")
    save_state(state)


FACTS_GIVE_UP_H = 6  # a post whose facts can't be checked for this long after its slot is old news and is dropped
# Corrections before a post is given up. It was one; on 30 Dec 2026 the 9 AM slot stayed empty because the check found one more
# wording problem after the first correction and no story was left (Claude, 2026-12-30). Every version is still checked in full.
FACTS_TRIES = 3


def facts_hold(state, chat, item):
    """Second fact check, right before publishing (bot/factcheck.py; Sagar, 2026-12-28: "double checks always before
    publishing"). True = don't publish now: a wrong post is corrected and checked again (FACTS_TRIES), then replaced by the next
    story; when the check can't run, the post waits for the next poll. Nothing goes out unchecked."""
    draft_id, info = item["draft"], state["drafts"].get(item["draft"], {})
    if item["what"] == "story" or info.get("facts_checked"):
        return False  # the Story repeats a reel that is already live; facts_checked is cleared by every edit
    import factcheck
    try:
        wrong = factcheck.check_files(os.path.join(ROOT, "drafts", draft_id), single=item["what"] == "image",
                                      times=1 if info.get("facts") == "ok" else 2)
    except factcheck.Unavailable as e:
        print(f"{draft_id}: not published, {e}", flush=True)
        if now() - datetime.datetime.fromisoformat(item["at"]) > datetime.timedelta(hours=FACTS_GIVE_UP_H):
            drop(state, draft_id, "skipped")
            say(chat, f"🤖 Not posting {draft_id}: its facts couldn't be checked for {FACTS_GIVE_UP_H} hours.")
        elif not info.get("facts_waiting"):
            info["facts_waiting"] = True
            save_state(state)
            say(chat, f"⏳ {draft_id} is waiting: the fact check isn't available right now. I'll try again every 30 minutes "
                      "and post it only once it's checked.")
        return True
    if not wrong:
        info["facts_checked"] = now().isoformat()
        save_state(state)
        return False
    why = "; ".join(wrong[:3])
    tries = int(info.get("facts_fixed") or 0)  # an older draft has True here, which counts as 1
    if tries >= FACTS_TRIES:
        not_posting(state, chat, draft_id, "the fact check still found something wrong: " + why)
        return True
    info["facts_fixed"] = tries + 1  # a fixed number of corrections, so a post can never go round in circles
    drop(state, draft_id, "pending")
    say(chat, f"🔎 The fact check stopped {draft_id}: {why}\nI'm correcting it and will check it again before posting.")
    make_draft(["--fix-facts", draft_id, "; ".join(wrong)])
    return True


def publish_item(state, chat, item):
    if facts_hold(state, chat, item):
        return
    q = state.get("queue", [])
    if item in q:
        q.remove(item)
    prev_publish = state.get("last_publish")
    state["last_publish"] = now().isoformat()
    save_state(state)
    draft_id, what = item["draft"], item["what"]
    info = state["drafts"].get(draft_id, {})
    cmd = [sys.executable, "pipeline/publish.py", "--dir", os.path.join("drafts", draft_id)]
    if what == "reel":
        cmd += ["--reel", "--feed"]
    elif what == "story":
        cmd += ["--story"]
    if item.get("container"):  # uploaded earlier, still being processed by Instagram then
        cmd += ["--container", item["container"]]
    r = run(cmd)
    out = (r.stdout + r.stderr).replace(os.environ.get("IG_ACCESS_TOKEN", "~~"), "***")
    print(out[-8000:], flush=True)  # the whole publish log (every upload attempt)
    m = re.search(r"PUBLISHED: (\S+)", out)
    if what == "story":  # extra share of the reel: a failure here never marks the post as failed
        if m:
            info.setdefault("links", {})["story"] = m.group(1)
            say(chat, "📲 Reel added to the Story too.")
        else:
            say(chat, f"⚠️ The reel is live, but adding it to the Story failed:\n{out[-400:]}")
        save_state(state)
        return
    if "2207051" in out or "action is blocked" in out:
        # Instagram's anti-spam check blocked publishing: keep the post, pause all posting, don't retry for hours.
        q.insert(0, {k: v for k, v in item.items() if k != "retry"})
        state["last_publish"] = prev_publish
        until = now() + datetime.timedelta(hours=BLOCK_PAUSE_H)
        state["pause_until"] = until.isoformat()
        say(chat, f"⛔ Instagram blocked this post for now (\"action is blocked\", its anti-spam check). Nothing was posted. "
                  f"I've paused all posting until {until:%d %b %I:%M %p}, because retrying makes blocks last longer. "
                  "Your approved posts stay in the queue. Send /resume to try earlier.")
        save_state(state)
        return
    if META_BLOCK.search(out):
        # Meta locked the app/developer account ("API access blocked", code 200 / subcode 5258005, 7 Dec 2026): every call
        # fails before anything is uploaded, and only Sagar can lift it in the Meta developer site. Keep the post queued,
        # don't spend its retry, tell Sagar once, and try again at each check until it works (Claude, 2026-12-07).
        q.insert(0, item)
        state["last_publish"] = prev_publish
        if not state.get("meta_blocked"):
            state["meta_blocked"] = now().isoformat()
            say(chat, "⛔ Meta has blocked the bot's access to Instagram (\"API access blocked\"). Nothing was posted, and "
                      "the post stays in the queue.\n\nTo fix it: open developers.facebook.com on your phone, log in with the "
                      "Facebook account that owns the app, and complete any security check or verification it asks for "
                      "(also check the app's dashboard and business.facebook.com for a notice). The bot tries again every "
                      "30 minutes and tells you as soon as posting works.")
        save_state(state)
        return
    if state.pop("meta_blocked", None):
        say(chat, "✅ Meta's block is gone: the bot can reach Instagram again.")
    pend = re.search(r"PENDING_CONTAINER: (\d+)", out)
    if pend and not m:
        same = item.get("container") == pend.group(1)  # a new container means the video was uploaded again just now
        since = (item.get("pending_since") if same else None) or now().isoformat()
        if now() - datetime.datetime.fromisoformat(since) < datetime.timedelta(hours=3):
            q.insert(0, {**item, "container": pend.group(1), "pending_since": since,
                         "at": (now() + datetime.timedelta(minutes=10)).isoformat()})
            state["last_publish"] = prev_publish
            if not same:
                say(chat, f"⏳ The {what} for {draft_id} is uploaded, but Instagram is still processing it. "
                          "I'll publish it at the next check once it's ready.")
            save_state(state)
            return
        item = {k: v for k, v in item.items() if k not in ("container", "pending_since")}
    if m:
        info.setdefault("links", {})[what] = m.group(1)
        if not any(x["draft"] == draft_id for x in q):
            info["status"] = "published"
        say(chat, f"🎉 Live on Instagram ({what}): {m.group(1)}")
        save_state(state)
        if what == "reel" and not for_youtube(info):
            print(f"{draft_id}: stays off YouTube (common.for_youtube)", flush=True)
        elif what == "reel" and youtube.connected():
            youtube_upload(chat, draft_id)
        elif what == "reel" and YOUTUBE_KIT:
            youtube_kit(chat, draft_id)
        if AUTO_FACEBOOK:
            publish_fb(chat, draft_id, what)
        if what == "reel" and AUTO_STORY:  # also post the reel to the Story
            time.sleep(10)
            publish_item(load_state(), chat, {"draft": draft_id, "what": "story", "at": now().isoformat()})
        return
    elif not item.get("retry"):
        # Instagram's upload server fails now and then; try once more 20 minutes later instead of giving up.
        again = now() + datetime.timedelta(minutes=20)
        base = {k: v for k, v in item.items() if k not in ("container", "pending_since")}  # a fresh upload next time
        q.insert(0, {**base, "at": again.isoformat(), "retry": 1})
        state["last_publish"] = prev_publish  # a failed try isn't a post, so it doesn't hold up the next one
        say(chat, f"⚠️ Instagram's upload failed for {draft_id} ({what}). Nothing was posted yet; "
                  f"I'll try again at about {again:%I:%M %p}.\n{out[-300:]}")
    else:
        info["status"] = "failed"
        state["last_publish"] = prev_publish
        say(chat, f"❌ Publishing {draft_id} ({what}) failed twice:\n{out[-700:]}\n\nNothing was posted for it.")
    save_state(state)


META_BLOCK = re.compile(r"API access blocked|\b5258005\b")  # Meta-side app/account lock, not a post problem
BLOCK_PAUSE_H = 12  # Instagram "action is blocked" (anti-spam): stop posting this long, retrying only makes it worse


def paused(state):
    """The time posting is paused until (after Instagram blocked an action), or None."""
    u = state.get("pause_until")
    if u and datetime.datetime.fromisoformat(u) > now():
        return datetime.datetime.fromisoformat(u)
    return None


def publish_due(state, chat):
    """Publish at most one due item per run, and never within MIN_GAP_MIN of the last post."""
    if paused(state) or not POST_HOURS[0] <= now().hour < POST_HOURS[1]:
        return  # night: a late item waits for 7 AM
    q = state.get("queue", [])
    due = [x for x in q if datetime.datetime.fromisoformat(x["at"]) <= now()]
    if not due:
        return
    last = state.get("last_publish")
    if last and now() - datetime.datetime.fromisoformat(last) < datetime.timedelta(minutes=MIN_GAP_MIN):
        return
    publish_item(state, chat, due[0])


def publish_all_now(state, chat):
    """/postnow (or poll.py --now): publish every approved post in the queue right away, ignoring the time slots."""
    q = list(state.get("queue", []))
    if not q:
        say(chat, "Nothing approved is waiting to be posted."); return
    if paused(state):
        say(chat, f"⏸ Posting is paused until {paused(state):%d %b %I:%M %p} (after /pause or an Instagram anti-spam block). "
                  "Send /resume to post again."); return
    say(chat, f"🚀 Posting {len(q)} approved item(s) now...")
    for i, item in enumerate(q):
        if i:
            time.sleep(20)
        if paused(load_state()):
            break
        publish_item(load_state(), chat, item)


DEPS = ["anthropic", "pillow", "edge-tts", "opencv-contrib-python-headless==4.10.0.84"]


def make_draft(extra=None):
    # Writing/rendering needs extra packages; installed only when needed so routine checks stay under a minute.
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *DEPS], cwd=ROOT)
    cmd = [sys.executable, "bot/draft.py"] + (extra or [])
    print("+", cmd, flush=True)
    subprocess.run(cmd, cwd=ROOT)


def webhook_warning(state):
    """Since 10 Dec ~11 AM IST another app has set a webhook on the Telegram bot, so getUpdates answers 409 and every
    command, button and reply from Sagar is ignored (posting itself still works). Log where it points (host only, the
    URL can hold a secret) and tell Sagar once a day; the bot never deletes someone else's webhook (Claude, 2026-12-13)."""
    info = tg("getWebhookInfo") or {}
    url = info.get("url") or ""
    if not url:
        return
    host = re.sub(r"^https?://([^/:?#]+).*$", r"\1", url)
    print(f"Telegram webhook is set (host {host}): commands and buttons can't reach the bot", flush=True)
    today = now().date().isoformat()
    if owner(state) and state.get("webhook_warned") != today:
        state["webhook_warned"] = today
        say(str(owner(state)), f"⚠️ Another app ({host}) is connected to this Telegram bot, so I can't read your commands, "
                               "buttons or replies (/pause, ❌, edits). Posting still runs on autopilot. "
                               "To fix it, switch off that app's Telegram trigger or give it its own bot.")
        save_state(state)


def main():
    state = load_state()
    updates = tg("getUpdates", {"offset": state.get("offset", 0), "timeout": 0,
                                "allowed_updates": ["message", "callback_query"]})
    if updates is None:
        webhook_warning(state)
    updates = updates or []
    actions = []
    for u in updates:
        state["offset"] = u["update_id"] + 1
        if "callback_query" in u:
            q = u["callback_query"]; chat = str(q["message"]["chat"]["id"])
            tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Got it"})
            if chat != str(owner(state)): continue
            act, _, draft_id = q.get("data", "").partition(":")
            actions.append((act, draft_id, chat))
        elif "message" in u:
            msg = u["message"]; chat = str(msg["chat"]["id"]); text = (msg.get("text") or "").strip()
            if not owner(state) and text.lower().startswith(("/start", "hi")) and msg["chat"]["type"] == "private":
                state["owner_chat_id"] = chat
                say(chat, "✅ Linked! Two batches a day arrive here: around 6 AM IST (approve by 9 AM) and around 3 PM IST "
                          "(approve by 6 PM). Morning stories 1-2 and evening story 1 are reels, the rest image posts.\n"
                          "Commands: /batch (new batch now), /draft (one extra reel), /status, /report, /youtube.")
                continue
            if chat != str(owner(state)): continue
            if text.startswith("/start"):
                say(chat, "Already linked. Commands: /batch, /draft, /status.")
            elif text.startswith("/batch"):
                actions.append(("batch", "", chat))
            elif text.startswith("/draft"):
                actions.append(("new", "", chat))
            elif text.startswith("/postnow") or text.lower().strip(" !.") in ("post now", "post all", "post all now"):
                actions.append(("postnow", "", chat))
            elif text.startswith("/pause") or text.lower().strip(" !.") in ("pause", "pause posting", "stop posting"):
                state["pause_until"] = (now() + datetime.timedelta(days=30)).isoformat(); save_state(state)
                say(chat, "⏸ Posting paused. Nothing goes out until you send /resume (new drafts still arrive and wait in the queue).")
            elif text.startswith("/manual") or text.lower().strip(" !.") in ("manual", "manual approval"):
                state["auto_approve"] = False; save_state(state)
                say(chat, "✋ Manual mode: every post needs your ✅ Approve again (approve by 9 AM / 6 PM). Send /auto to go back to autopilot.")
            elif text.startswith("/auto") or text.lower().strip(" !.") in ("auto", "autopilot"):
                state["auto_approve"] = True; save_state(state)
                actions.append(("auto", "", chat))
            elif text.startswith("/resume") or text.lower().strip(" !.") in ("resume", "resume posting"):
                state.pop("pause_until", None); save_state(state)
                say(chat, "▶️ Posting resumed. Approved posts go out at the next check, one at a time.")
            elif text.startswith("/report") or text.lower().strip(" !.") in ("report", "weekly report"):
                actions.append(("report", "", chat))
            elif text.startswith("/youtube") or text.lower().strip(" !.") in ("youtube", "connect youtube"):
                actions.append(("youtube", "", chat))
            elif text.startswith("/approveall") or text.lower().strip(" !.") in ("approve all", "approve all posts"):
                actions.append(("approveall", "", chat))
            elif text.startswith("/status"):
                pend = [f"• {BATCHES[period_of(v.get('batch'))]['icon']} {k} ({v.get('kind', 'main')})"
                        for k, v in state["drafts"].items() if v["status"] == "pending"]
                queue = [f"• {datetime.datetime.fromisoformat(x['at']).strftime('%d %b %I:%M %p')}: {x['draft']} ({x['what']})"
                         for x in state.get("queue", [])]
                mode = "🤖 Autopilot on (send /manual to approve posts yourself)\n" if auto_mode(state) else "✋ Manual approval (send /auto for autopilot)\n"
                hold = mode + f"⏸ Posting paused until {paused(state):%d %b %I:%M %p} (send /resume to try earlier)\n\n" if paused(state) else mode
                say(chat, hold + "Waiting for approval:\n" + ("\n".join(pend) or "none") + "\n\nScheduled:\n" + ("\n".join(queue) or "none"))
            elif text:
                target = None
                rid = (msg.get("reply_to_message") or {}).get("message_id")
                if rid:  # the draft's text message, or one of its photos/video sent just before it
                    ids = [(v["msg_id"], k) for k, v in state["drafts"].items() if isinstance(v.get("msg_id"), int)]
                    target = next((k for m, k in ids if m == rid), None) or \
                        min(((m, k) for m, k in ids if rid < m <= rid + 12), default=(0, None))[1]
                word = text.lower().strip(" !.,👍✅")
                if word in APPROVE_WORDS or word in SKIP_WORDS or word in ACK_WORDS or not word:
                    # Typed approvals (Sagar, 5 Dec): a reply "approve"/"skip" acts like the button; short words
                    # like "done" or "ok" without a reply are never taken as an edit request.
                    if target and word in APPROVE_WORDS | {"ok", "okay", ""}:
                        actions.append(("approve", target, chat))
                    elif target and word in SKIP_WORDS:
                        main = state["drafts"][target].get("kind", "main") == "main"
                        actions.append(("reject" if main else "skip", target, chat))
                    else:
                        say(chat, "To approve a post, tap ✅ Approve under it (or reply to it with \"approve\"). "
                                  "To approve everything waiting, type \"approve all\". "
                                  "To change a post, reply to it with what to change.")
                    continue
                actions.append(("edit", (target or latest_pending(state), text), chat))
    save_state(state)  # save offset first so a crash never repeats an action

    for act, arg, chat in actions:
        state = load_state()
        if act == "approve":
            approve(state, chat, arg)
        elif act in ("reject", "redo"):
            info = state["drafts"].get(arg)
            if not info or info["status"] not in ("pending", "approved"):
                say(chat, f"{arg} can't be rejected now (status: {info and info['status']})."); continue
            drop(state, arg, "rejected")
            spare = None if info.get("series") else spare_story(state, info.get("batch"))
            if spare:
                drop(state, spare, "promoted")
                say(chat, "❌ Rejected. Making the next story into the reel, give me a few minutes...")
                make_draft(["--promote", spare, "--rank", str(info.get("rank") or 1)])
            elif not info.get("series") and has_spare(state, info.get("batch")):
                say(chat, "❌ Rejected. Making the next story into the reel, give me a few minutes...")
                make_draft(["--promote-spare", info["batch"], "--rank", str(info.get("rank") or 1)])
            else:
                say(chat, "❌ Rejected. No other story left in this batch; send /draft for a fresh one.")
        elif act == "skip":
            drop(state, arg, "skipped")
            say(chat, f"⏭ Skipped {arg}.")
        elif act == "batch":
            say(chat, "🛠 Making a new batch, this takes 10-20 minutes...")
            make_draft(["--batch"])
        elif act == "new":
            say(chat, "🛠 Making a new reel draft, give me a few minutes...")
            make_draft()
        elif act == "postnow":
            publish_all_now(state, chat)
        elif act == "report":
            weekly_report(state, chat, forced=True)
        elif act == "youtube":
            youtube_connect(chat)
        elif act == "auto":
            say(chat, "🤖 Autopilot on: each new draft is checked (caption, sources, images, reel, not a repeat) and posted at "
                      "its slot with no tap needed. I'll message you after every post or problem. /manual to switch back, /pause to stop.")
        elif act == "approveall":
            pend = [k for k, v in state["drafts"].items() if v["status"] == "pending"]
            if not pend:
                say(chat, "Nothing is waiting for approval.")
            for k in pend:
                approve(load_state(), chat, k)
        elif act == "edit":
            d, text = arg
            if not d or state["drafts"].get(d, {}).get("status") not in ("pending", "approved"):
                say(chat, "There's no draft waiting right now. Send /draft for a new one."); continue
            drop(state, d, "pending")  # an edited draft needs approving again
            say(chat, f"✏️ Updating {d}: \"{text[:200]}\"")
            make_draft(["--edit", d, text])

    state = load_state()
    # Post what is due BEFORE making a batch: making one takes 10-20 min, and the 3 PM post went out at 3:10-3:14 PM
    # on 9, 11 and 12 Dec because it waited behind the evening batch (Claude, 2026-12-13).
    if owner(state) and "--now" not in sys.argv:
        auto_approve(load_state(), str(owner(state)))
        publish_due(load_state(), str(owner(state)))
        state = load_state()
    # The 6:00 AM and 3:00 PM checks from the outside timer (cron-job.org) are what normally make the batches; GitHub's
    # own draft.yml schedule is only a backup and usually runs 15-90 min late. A check between 6 AM and noon, or
    # 3 PM and 8 PM, makes the morning/evening batch if it is still missing.
    t = now()
    bid = batch_id(t)
    due = 6 <= t.hour < 12 or 15 <= t.hour < 20
    if "--no-catchup" not in sys.argv and owner(state) and due and not has_batch(state, bid) and batch_scheduled(bid):
        b = BATCHES[period_of(bid)]
        start = datetime.datetime.combine(t.date(), datetime.time.fromisoformat(b["draft"]), t.tzinfo)
        if t - start > datetime.timedelta(minutes=45):  # only a really late batch is worth a warning (it said "didn't
            # start on time" every day at 6:00 and 3:00, the normal start; Sagar, 2026-12-13: "not starting on time")
            say(str(owner(state)), f"{b['icon']} The {b['name'].lower()} batch is late (it starts at {b['draft']}), so I'm "
                                   "making it now. It takes 10-20 minutes...")
        make_draft(["--batch", "--if-missing"])
        state = load_state()
    if "--no-catchup" not in sys.argv and owner(state):
        weekly_recap(state, str(owner(state)))
        state = load_state()
    if owner(state):
        auto_approve(load_state(), str(owner(state)))  # autopilot: checks + approval for fresh drafts (no-op in manual mode)
        state = load_state()
        if "--now" in sys.argv:
            publish_all_now(state, str(owner(state)))
        else:
            remind(state, str(owner(state)))
            publish_due(load_state(), str(owner(state)))
        weekly_report(load_state(), str(owner(state)), forced="--weekly" in sys.argv)
        youtube_reminder(load_state(), str(owner(state)))


if __name__ == "__main__":
    main()
