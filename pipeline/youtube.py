"""Upload the bot's reels to YouTube Shorts (Sagar, 2026-12-05: "can you do it for me").

Setup, once, by Sagar (on the Google account that owns the channel):
  Google Cloud project -> enable "YouTube Data API v3" -> OAuth consent screen (External) published "In production"
  (in "Testing" Google's sign-in dies after 7 days) -> OAuth client of type "TVs and Limited Input devices" ->
  its ID and secret saved as the GitHub secrets YT_CLIENT_ID and YT_CLIENT_SECRET.
Then the youtube-connect workflow (`--connect`) sends him a code on Telegram; he types it at google.com/device and
picks the channel (Techiee India Daily, @techindiadaily, on the hrvs26 Google account). The app was published ("In production")
on 2026-12-05 with the home page and privacy policy at https://sagarrv420.github.io/, so a sign-in made after that
doesn't expire. One made while it was in "Testing" ends after 7 days (header line without "production"): the bot
reminds Sagar on day 6 for those. /youtube in Telegram reconnects (poll.py runs --connect). The refresh token is stored encrypted in youtube_token.enc (key: YT_CLIENT_SECRET), so nobody
copies it by hand and the file is useless without the GitHub secrets. Nothing here prints a token.

Google's device sign-in offers only the broad "youtube" scope (youtube.upload isn't allowed there), so that's asked for.
Google's quota guide (Nov 2026) says uploads from unaudited projects are no longer forced private; upload() reports
the privacy YouTube actually gave the video, so we see it if that ever changes.

  python pipeline/youtube.py --connect [--max-wait S]   sign in (Telegram code), save the token, say which channel
  python pipeline/youtube.py --upload DIR         upload DIR/reel.mp4 as a Short (once; skips a same-title video)
  python pipeline/youtube.py --catch-up [HOURS]   upload reels that went live on Instagram in the last HOURS (24)
  python pipeline/youtube.py --check              print the connected channel's name
  python pipeline/youtube.py --branding           set the channel banner (brand/youtube-banner.png), keywords, country
"""
import argparse, datetime, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
TOKEN_FILE = os.path.join(ROOT, "youtube_token.enc")
POSTED_LOG = os.path.join(ROOT, "posted.log")
APP_PUBLISHED = True  # Google Auth Platform publishing status "In production" (2026-12-05)
CID = os.environ.get("YT_CLIENT_ID", "").strip().strip('"').strip("'")
SECRET = os.environ.get("YT_CLIENT_SECRET", "").strip().strip('"').strip("'")
SCOPE = "https://www.googleapis.com/auth/youtube"
OAUTH = "https://oauth2.googleapis.com"
API = "https://www.googleapis.com/youtube/v3"
FOLLOW_YT = "Subscribe for India's tech news, simplified, every day."
BANNER = os.path.join(ROOT, "brand", "youtube-banner.png")
KEYWORDS = ('"tech news" "tech news India" "Techiee India Daily" "tech India" gadgets smartphones "mobile launch India" '
            '"India price" AI "AI tools" ISRO space startups "tech shorts" "technology news"')


sys.path.insert(0, os.path.join(ROOT, "bot"))
import hashtags  # noqa: E402


class YTError(Exception):
    pass


def connected():
    return bool(CID and SECRET and os.path.exists(TOKEN_FILE))


def connected_at():
    """When Sagar last signed in (first line of the token file), or None."""
    try:
        first = open(TOKEN_FILE).readline()
        return datetime.datetime.fromisoformat(first.split("connected", 1)[1].split()[0]) if first.startswith("#") else None
    except (OSError, ValueError, IndexError):
        return None


def expires_at():
    """When Google ends the saved sign-in: 7 days after a test-mode sign-in, None for one made after publishing."""
    try:
        first = open(TOKEN_FILE).readline()
    except OSError:
        return None
    at = connected_at()
    return None if (not at or "production" in first) else at + datetime.timedelta(days=7)


# ---------- text for the Short (also used by the Telegram kit) ----------
TITLE_MAX = 70  # longer titles are cut off in the app


def cut(text, n=TITLE_MAX):
    """A title without emojis, hashtags or angle brackets (YouTube refuses those), cut between words."""
    t = re.sub(r"#\w+|[<>]|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", "", text)
    t = re.sub(r"^\W*(leak(ed)?\s*:\s*)+", "Leak: ", " ".join(t.split()), flags=re.I)
    if len(t) > n:
        t = t[:n + 1].rsplit(" ", 1)[0]
        t = re.sub(r"(\s+(and|or|with|for|in|on|of|to|a|an|the|by|from|at))+$", "", t, flags=re.I)
    return t.strip(" ,;:-|")


def yt_title(d):
    """The writer's search title (yt_title.txt): 73% of the channel's views came from YouTube search (27 Dec 2026), and the
    Instagram caption used before was often cut off. A leaked story always says so. "" when the draft has none."""
    f = os.path.join(d, "yt_title.txt")
    t = cut(open(f).read()) if os.path.exists(f) else ""
    try:
        leak = any(s.get("leak") for s in json.load(open(os.path.join(d, "spec.json")))["slides"])
    except (OSError, ValueError, KeyError):
        leak = False
    if t and leak and not re.search(r"\bleak", t, re.I):
        t = cut(t, TITLE_MAX - 7) + " (leak)"
    return t


def shorts_text(d):
    """(title, description, tags) for DIR's reel, from its Instagram caption."""
    hook_f = os.path.join(d, "hook.txt")
    hook = open(hook_f).read().strip() if os.path.exists(hook_f) else ""
    cap = open(os.path.join(d, "caption.txt")).read().strip()
    title = yt_title(d) or cut(cap.splitlines()[0] if cap else hook)
    body, _ = hashtags.split(cap)
    line, tags = hashtags.youtube(cap)   # topic tag, #TechNews #Shorts #TechNewsIndia, more topics (max 10)
    desc = re.sub(r"(?m)^Follow @techindiadaily\b.*$", FOLLOW_YT, body)  # any wording of the IG follow line
    desc = re.sub(r"(?m)^Send this to .*$", "Send this to someone who needs it 📲", desc)
    desc = desc.replace("<", "").replace(">", "")[:4700] + "\n\n" + " ".join(line)
    return title, desc, tags


# ---------- Google sign-in ----------
def _form(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode())
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def _crypt(data, decrypt=False):
    """AES-256 with a key derived from YT_CLIENT_SECRET (openssl is on GitHub's runners)."""
    cmd = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-a", "-A", "-pass", "env:YT_KEY"]
    if decrypt:
        cmd.append("-d")
    r = subprocess.run(cmd, input=data, capture_output=True, env={**os.environ, "YT_KEY": SECRET})
    if r.returncode:
        raise YTError("Couldn't read the saved YouTube sign-in (was YT_CLIENT_SECRET changed? connect again)")
    return r.stdout


def access_token():
    if not (CID and SECRET):
        raise YTError("YT_CLIENT_ID / YT_CLIENT_SECRET are not set")
    if not os.path.exists(TOKEN_FILE):
        raise YTError("YouTube isn't connected yet (run the youtube-connect workflow)")
    line = [l for l in open(TOKEN_FILE, "rb").read().splitlines() if l.strip() and not l.startswith(b"#")][-1]
    refresh = _crypt(line.strip() + b"\n", decrypt=True).decode().strip()
    st, r = _form(f"{OAUTH}/token", {"client_id": CID, "client_secret": SECRET, "refresh_token": refresh,
                                     "grant_type": "refresh_token"})
    if st != 200 or "access_token" not in r:
        if r.get("error") == "invalid_grant":
            raise YTError("Google ended the YouTube sign-in (access removed, password changed, or a test-mode sign-in "
                          "older than 7 days). Send /youtube in Telegram to reconnect.")
        raise YTError(f"Google sign-in refresh failed ({st}): {r.get('error')} {r.get('error_description', '')}")
    return r["access_token"]


def api(token, method, path, params=None, body=None):
    url = f"{API}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise YTError(f"YouTube API {path} error {e.code}: {e.read().decode(errors='replace')[:400]}")


def channel(token):
    items = api(token, "GET", "channels", {"part": "snippet,contentDetails", "mine": "true"}).get("items") or []
    if not items:
        raise YTError("This Google account has no YouTube channel (or the wrong account was picked)")
    return items[0]


def connect(tell, max_wait=None):
    """Device sign-in: the code goes to Sagar on Telegram, he types it at google.com/device."""
    if not (CID and SECRET):
        raise YTError("Add the GitHub secrets YT_CLIENT_ID and YT_CLIENT_SECRET first")
    st, r = _form(f"{OAUTH}/device/code", {"client_id": CID, "scope": SCOPE})
    if st != 200:
        raise YTError(f"Google refused the sign-in request ({st}): {r.get('error')} {r.get('error_description', '')}. "
                      "Check the OAuth client type is \"TVs and Limited Input devices\" and YouTube Data API v3 is enabled.")
    mins = int(r.get("expires_in", 1800)) // 60
    tell(f"🔗 Connect YouTube to the bot:\n1. Open {r.get('verification_url', 'https://www.google.com/device')}\n"
         f"2. Type this code: {r['user_code']}\n3. Sign in with the Google account that owns the channel and pick the "
         "channel you want the Shorts on.\n4. If Google says the app isn't verified, tap Advanced → Go to (your app), "
         f"it's your own app. Then tap Allow / Continue.\nThe code works for {mins} minutes.")
    print("Sign-in code sent to Telegram; waiting for Sagar.", flush=True)
    life = int(r.get("expires_in", 1800))
    interval, end = int(r.get("interval", 5)), time.time() + min(life, max_wait or life)
    while time.time() < end:
        time.sleep(interval)
        st, t = _form(f"{OAUTH}/token", {"client_id": CID, "client_secret": SECRET, "device_code": r["device_code"],
                                         "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        err = t.get("error")
        if st == 200 and t.get("refresh_token"):
            stamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            with open(TOKEN_FILE, "wb") as f:
                mode = " production" if APP_PUBLISHED else ""
                f.write(f"# connected {stamp}{mode}\n".encode() + _crypt(t["refresh_token"].encode()) + b"\n")
            try:
                ch = channel(t["access_token"])
            except YTError:  # signed in, but that account has no channel yet: the saved sign-in works once it has one
                tell("⚠️ Google sign-in worked, but this Google account has no YouTube channel yet, so there's nowhere to "
                     "upload. Create the channel (YouTube app → You → Create a channel) on this same account, then send "
                     "/youtube again. If the channel is on a different Google account, tell Claude which one.")
                raise
            name = ch["snippet"]["title"]
            later = ("This sign-in doesn't expire." if APP_PUBLISHED else
                     "Google ends this sign-in after 7 days, so I'll remind you to send /youtube for a new code.")
            tell(f"✅ YouTube connected: channel \"{name}\". Every reel that goes live on Instagram is now also uploaded to "
                 f"YouTube Shorts, and I'll send you the link. {later} Wrong channel? Send /youtube and pick the right one.")
            print(f"Connected to channel: {name} ({ch['id']})", flush=True)
            return ch
        if err == "slow_down":
            interval += 5
        elif err != "authorization_pending":
            tell(f"❌ YouTube wasn't connected: {t.get('error_description') or err}. Nothing changed.")
            raise YTError(f"device sign-in ended: {err}")
    tell("⌛ The YouTube code wasn't used in time. Nothing changed; send /youtube for a new code any time.")
    raise YTError("device code expired")


# ---------- upload ----------
def _logged(key):
    return os.path.exists(POSTED_LOG) and any(l.split()[1:2] == [key] for l in open(POSTED_LOG))


def _recent_titles(token, ch, n=25):
    pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    try:
        items = api(token, "GET", "playlistItems", {"part": "snippet", "playlistId": pl, "maxResults": str(n)}).get("items", [])
    except YTError:
        return {}
    return {i["snippet"]["title"].strip(): i["snippet"]["resourceId"]["videoId"] for i in items}


def upload(d, token=None):
    """Upload DIR/reel.mp4 as a public Short. Returns (url, privacy, note). Never uploads the same reel twice."""
    d = os.path.normpath(d)
    key = os.path.relpath(os.path.abspath(d), ROOT) + "#youtube"
    if _logged(key):
        return None, None, "already on YouTube (posted.log)"
    video = os.path.join(d, "reel.mp4")
    if not os.path.exists(video):
        raise YTError(f"{video} is gone (videos are kept 3 days)")
    token = token or access_token()
    ch = channel(token)
    title, desc, tags = shorts_text(d)
    same = _recent_titles(token, ch).get(title.strip())
    if same:  # Sagar already uploaded it by hand from the Telegram kit
        url = f"https://www.youtube.com/shorts/{same}"
        _log(key, url)
        return url, None, "already on the channel (same title), not uploaded again"
    meta = {"snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "28",
                        "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "embeddable": True}}
    data = open(video, "rb").read()
    last = ""
    for attempt in range(3):
        if attempt:
            time.sleep(20 * attempt)
        try:
            req = urllib.request.Request(
                "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                data=json.dumps(meta).encode(), method="POST",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
                         "X-Upload-Content-Length": str(len(data)), "X-Upload-Content-Type": "video/mp4"})
            with urllib.request.urlopen(req, timeout=60) as r:
                loc = r.headers["Location"]
            put = urllib.request.Request(loc, data=data, method="PUT", headers={"Content-Type": "video/mp4"})
            with urllib.request.urlopen(put, timeout=600) as r:
                v = json.load(r)
            break
        except urllib.error.HTTPError as e:
            last = f"{e.code}: {e.read().decode(errors='replace')[:400]}"
            if e.code < 500:
                raise YTError(f"YouTube refused the upload {last}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = str(e)
    else:
        raise YTError(f"YouTube upload failed 3 times: {last}")
    url = f"https://www.youtube.com/shorts/{v['id']}"
    _log(key, url)
    st = v.get("status") or {}
    note = st.get("rejectionReason") or st.get("failureReason") or ""
    return url, st.get("privacyStatus"), note


def _log(key, url):
    with open(POSTED_LOG, "a") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {url}\n")


def live_reels(hours=24):
    """Draft dirs of reels that went live on Instagram in the last HOURS, oldest first."""
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
    out = []
    for line in open(POSTED_LOG) if os.path.exists(POSTED_LOG) else []:
        parts = line.split()
        if len(parts) >= 2 and parts[1].endswith("#reel"):
            when = datetime.datetime.strptime(parts[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
            if when >= since:
                out.append(os.path.join(ROOT, parts[1][: -len("#reel")]))
    return out


def branding(token=None):
    """Banner, keywords, country and language on the channel (Sagar 2026-12-06: "complete my YouTube channel").
    Name, description and links were set in YouTube Studio; the profile photo has no API. channels.update replaces
    the whole brandingSettings, so the current values (description, trailer) are read first and sent back."""
    token = token or access_token()
    ch = api(token, "GET", "channels", {"part": "brandingSettings", "mine": "true"})["items"][0]
    with open(BANNER, "rb") as f:
        req = urllib.request.Request("https://www.googleapis.com/upload/youtube/v3/channelBanners/insert?uploadType=media",
                                     data=f.read(), method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "image/png"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            banner_url = json.load(r)["url"]
    except urllib.error.HTTPError as e:
        raise YTError(f"banner upload error {e.code}: {e.read().decode(errors='replace')[:400]}")
    old = ch.get("brandingSettings", {}).get("channel", {})
    keep = {k: old[k] for k in ("description", "unsubscribedTrailer", "trackingAnalyticsAccountId") if old.get(k)}
    body = {"id": ch["id"], "brandingSettings": {
        "channel": {**keep, "keywords": KEYWORDS, "country": "IN", "defaultLanguage": "en"},
        "image": {"bannerExternalUrl": banner_url}}}
    new = api(token, "PUT", "channels", {"part": "brandingSettings"}, body)["brandingSettings"]
    print("Banner set:", "yes" if new.get("image", {}).get("bannerExternalUrl") else "no")
    print("Keywords:", new["channel"].get("keywords"))
    print("Country:", new["channel"].get("country"), "| language:", new["channel"].get("defaultLanguage"))
    print("Description kept:", bool(new["channel"].get("description")) == bool(keep.get("description")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--connect", action="store_true")
    ap.add_argument("--max-wait", type=int, help="with --connect: stop waiting for the code after this many seconds")
    ap.add_argument("--upload")
    ap.add_argument("--catch-up", type=float, nargs="?", const=24.0)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--branding", action="store_true")
    a = ap.parse_args()
    sys.path.insert(0, os.path.join(ROOT, "bot"))
    try:
        if a.connect:
            from common import load_state, owner, say
            chat = owner(load_state())
            connect(lambda text: say(chat, text) if chat else print(text), a.max_wait)
        if a.check:
            print("Channel:", channel(access_token())["snippet"]["title"])
        if a.branding:
            branding()
        if a.upload:
            url, privacy, note = upload(a.upload)
            print(f"YOUTUBE: {url} {privacy or '-'} {note}".rstrip(), flush=True)
        if a.catch_up is not None:
            from common import for_youtube, load_state, owner, say
            chat = owner(load_state())
            token = access_token()
            drafts = load_state()["drafts"]
            for d in live_reels(a.catch_up):
                info = drafts.get(os.path.basename(d))
                if info and not for_youtube(info):
                    print(f"{d}: not a phone story, stays off YouTube", flush=True)
                    continue
                try:
                    url, privacy, note = upload(d, token)
                except YTError as e:
                    print(f"{d}: {e}", flush=True)
                    say(chat, f"⚠️ YouTube upload failed for {os.path.basename(d)}: {e}")
                    continue
                if url:
                    print(f"YOUTUBE: {url} {privacy or '-'} {note}".rstrip(), flush=True)
                    if privacy in (None, "public"):
                        say(chat, f"▶️ On YouTube Shorts: {url}" + (f" ({note})" if note else ""))
                    else:
                        say(chat, f"⚠️ Uploaded to YouTube, but YouTube made it {privacy}: {url} {note}")
    except YTError as e:
        sys.exit(f"YOUTUBE_ERROR: {e}")


if __name__ == "__main__":
    main()
