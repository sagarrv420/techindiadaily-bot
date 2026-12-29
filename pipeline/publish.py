#!/usr/bin/env python3
"""Publish an approved carousel (or single image) to Instagram.

Images are hosted on catbox.moe (IMAGE_HOST=catbox; refuses uploads from the cloud as of 2026-12-04) or as unpublished
Facebook Page photos (IMAGE_HOST=page, default; needs pages_manage_posts on the token), so Instagram can fetch them.

Usage:
  python3 publish.py --check                      # read-only token test
  python3 publish.py --dir DRAFT_DIR              # publish DRAFT_DIR/slide-*.png + caption.txt
Env: IG_ACCESS_TOKEN (system-user token). Never prints the token.
"""
import argparse, datetime, glob, json, os, sys, time, urllib.parse, urllib.request

API = "https://graph.facebook.com/v21.0"
TOKEN = os.environ.get("IG_ACCESS_TOKEN", "").strip().strip("'\"").strip()
if TOKEN.upper().startswith("IG_ACCESS_TOKEN="):  # pasted as NAME=value
    TOKEN = TOKEN.split("=", 1)[1].strip().strip("'\"")


def token_shape():
    """Describe the token without revealing it (for 'Malformed access token' errors)."""
    odd = [n for n, bad in (("spaces or line breaks", any(c.isspace() for c in TOKEN)),
                            ("quotes", any(c in "'\"" for c in TOKEN))) if bad]
    return (f"The saved IG_ACCESS_TOKEN is {len(TOKEN)} characters, "
            f"{'starts' if TOKEN.startswith('EAA') else 'does NOT start'} with EAA"
            f"{', contains ' + ' and '.join(odd) if odd else ''}. A valid one is one line of about 200 characters starting with EAA.")

def call(method, path, params=None, files=None):
    params = dict(params or {}); params["access_token"] = TOKEN
    url = f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params))
    elif files:
        boundary = "----selfpost" + str(time.time_ns())
        body = b""
        for k, v in params.items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, p in files.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{os.path.basename(p)}\"\r\n"
                     "Content-Type: image/png\r\n\r\n").encode() + open(p, "rb").read() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode())
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace").replace(TOKEN, "***")
        hint = "\n" + token_shape() if "Malformed access token" in msg or "Invalid OAuth" in msg else ""
        sys.exit(f"API error {e.code} on {path}: {msg}{hint}")

def ids():
    pages = call("GET", "me/accounts", {"fields": "id,name,access_token,instagram_business_account{id,username}"})["data"]
    for p in pages:
        if p.get("instagram_business_account"):
            return p
    sys.exit("No Page with a linked Instagram account found for this token.")

def host_image(page, path):
    ptoken = page["access_token"]
    global TOKEN
    saved, TOKEN = TOKEN, ptoken
    try:
        r = call("POST", f"{page['id']}/photos", {"published": "false", "temporary": "true"}, files={"source": path})
        return call("GET", r["id"], {"fields": "images"})["images"][0]["source"]
    finally:
        TOKEN = saved  # also after an error: a reel whose cover can't be hosted is still posted, with the right token

def host_catbox(path):
    """Upload to catbox.moe (free, public) and return the direct file URL."""
    boundary = "----selfpost" + str(time.time_ns())
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"reqtype\"\r\n\r\nfileupload\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"fileToUpload\"; filename=\"{os.path.basename(path)}\"\r\n"
            "Content-Type: image/png\r\n\r\n").encode() + open(path, "rb").read() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request("https://catbox.moe/user/api.php", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "selfpost"})
    with urllib.request.urlopen(req, timeout=120) as r:
        url = r.read().decode().strip()
    if not url.startswith("https://"): sys.exit(f"catbox upload failed: {url[:200]}")
    return url

def host_video(d):
    """A public URL for DIR/reel.mp4, for Instagram to fetch itself (video_url) when Meta's upload server keeps
    refusing the direct upload (6 Dec 2026 morning: 5 of 5 "ProcessingFailedError", OIL FILE_DELETED).
    REEL_VIDEO_URL (set by hand for one draft; must contain the draft's folder name), else litterbox.catbox.moe
    (free, public, the file deletes itself after 12 hours)."""
    url = os.environ.get("REEL_VIDEO_URL", "").strip()
    if url and os.path.basename(os.path.normpath(d)) in url:
        return url
    path = os.path.join(d, "reel.mp4")
    boundary = "----selfpost" + str(time.time_ns())
    head = "".join(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n"
                   for k, v in (("reqtype", "fileupload"), ("time", "12h")))
    body = (head + f"--{boundary}\r\nContent-Disposition: form-data; name=\"fileToUpload\"; filename=\"reel.mp4\"\r\n"
            "Content-Type: video/mp4\r\n\r\n").encode() + open(path, "rb").read() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request("https://litterbox.catbox.moe/resources/internals/api.php", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "selfpost"})
    with urllib.request.urlopen(req, timeout=300) as r:
        url = r.read().decode().strip()
    if not url.startswith("https://"):
        raise RuntimeError(f"video host answered: {url[:200]}")
    return url


def to_jpeg(path):
    """Instagram only accepts JPEG for images; convert PNG slides to high-quality JPEG."""
    from PIL import Image
    out = path.rsplit(".", 1)[0] + ".jpg"
    Image.open(path).convert("RGB").save(out, "JPEG", quality=92)
    return out

def broken(st):
    """A video container whose upload or processing phase says "error" never finishes, although its status_code
    stays IN_PROGRESS (5 Dec 2026: OIL FILE_NOT_FOUND, the bot waited on one for over an hour)."""
    vs = st.get("video_status") or {}
    return any((vs.get(p) or {}).get("status") == "error" for p in ("uploading_phase", "processing_phase"))


def container_state(cid, fields="status_code"):
    """status_code (and video_status) of a container. Instagram has no video_status for a video it fetched from a
    public address and answers 2207065, which stopped every such post (27 Dec 2026): then ask without it."""
    try:
        return call("GET", cid, {"fields": fields + ",video_status"})
    except SystemExit as e:
        if "2207065" not in str(e):
            raise
        return call("GET", cid, {"fields": fields})


def is_ready(cid, tries):
    """True when the container is FINISHED within tries*5 s, False if Instagram is still processing it,
    None if the container is broken (upload it again)."""
    for _ in range(tries):
        st = container_state(cid)
        s = st.get("status_code")
        if s == "FINISHED": return True
        if s in ("ERROR", "EXPIRED"): sys.exit(f"Media container {cid} failed processing ({s})")
        if broken(st): return None
        time.sleep(5)
    return False

def publish_container(ig, cid, caption=""):
    """media_publish, but check the account before believing an error: on 5 Dec 2026 Instagram answered
    "action is blocked" (2207051) three times while the posts went live anyway, which made a duplicate."""
    started = time.time() - 120
    err = ""
    for attempt in range(5):
        try:
            return call("POST", f"{ig['id']}/media_publish", {"creation_id": cid})["id"]
        except SystemExit as e:
            err = str(e)
        # 2207027 "media is not ready, please wait" came on 2026-12-09 for a carousel whose container already
        # said FINISHED. Nothing goes live with that answer, so wait and publish the same container again.
        if "2207027" not in err or attempt == 4:
            break
        print(f"Instagram says the media is not ready yet (try {attempt + 1} of 5); waiting 30 s.", flush=True)
        time.sleep(30)
    if err:
        key = " ".join((caption or "").split())[:60]
        for _ in range(4):
            time.sleep(15)
            try:
                recent = call("GET", f"{ig['id']}/media", {"fields": "id,caption,timestamp", "limit": "5"}).get("data", [])
            except SystemExit:
                continue
            for m in recent:
                # Only a post made just now counts: a reel and its carousel share the caption's first line.
                when = datetime.datetime.strptime(m.get("timestamp", "1970-01-01T00:00:00+0000"), "%Y-%m-%dT%H:%M:%S%z")
                if when.timestamp() < started:
                    continue
                if key and " ".join((m.get("caption") or "").split())[:60] == key:
                    print(f"Instagram answered with an error but the post is live (media {m['id']}): {err[:160]}", flush=True)
                    return m["id"]
        sys.exit(err)

def wait_ready(cid, tries=30):
    for _ in range(tries):
        s = call("GET", cid, {"fields": "status_code"}).get("status_code")
        if s == "FINISHED": return
        if s == "ERROR": sys.exit(f"Media container {cid} failed processing")
        time.sleep(5)
    sys.exit("Timed out waiting for media processing")

def upload_video(uri, data, ctype=None):
    """Send the whole file to rupload.facebook.com. Returns (ok, message)."""
    h = {"Authorization": f"OAuth {TOKEN}", "offset": "0", "file_size": str(len(data))}
    if ctype:
        h["Content-Type"] = ctype
    req = urllib.request.Request(uri, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return True, resp.read().decode(errors="replace")[:300]
    except urllib.error.HTTPError as e:
        return False, f"{e.code}: {e.read().decode(errors='replace')[:300]}".replace(TOKEN, "***")
    except Exception as e:
        return False, str(e)[:300]


def container_status(cid):
    try:
        return container_state(cid, "status_code,status")
    except SystemExit as e:
        return {"error": str(e)[:300]}


def host_cover(page, d):
    """Public address of DIR/cover.jpg (pipeline/cover.py) for Instagram's cover_url, or "" when there is none or the
    upload fails: a missing cover never stops a reel (Instagram then shows the first frame)."""
    path = os.path.join(d, "cover.jpg")
    if not page or not os.path.exists(path):
        return ""
    try:
        return host_image(page, path)
    except (Exception, SystemExit) as e:
        print(f"cover not used: {str(e)[:300]}", flush=True)
        return ""


def new_container(ig, params, cover=""):
    """Create the media container, with the cover if Instagram accepts it. Nothing is live yet at this point, so asking
    again without the cover can't make a duplicate."""
    if cover:
        try:
            r = call("POST", f"{ig['id']}/media", {**params, "cover_url": cover})
            print("cover: sent with the reel", flush=True)
            return r
        except SystemExit as e:
            print(f"cover refused, going on without it: {str(e)[:300]}", flush=True)
    return call("POST", f"{ig['id']}/media", params)


def publish_reel(ig, d, caption, feed=False, page=None):
    """Upload DIR/reel.mp4 straight to Instagram as a Reel (resumable upload, no public hosting needed).
    feed=True: also on the grid/feed (the morning reel is its own post). False: Reels tab and Reels feed only."""
    return publish_video(ig, d, {"media_type": "REELS", "caption": caption, "share_to_feed": "true" if feed else "false"},
                         cover=host_cover(page, d))


def publish_story(ig, d):
    """Post DIR/reel.mp4 as a Story too (Sagar, 2026-12-04). The API can't add a reel sticker, so the video itself is shared."""
    return publish_video(ig, d, {"media_type": "STORIES"})


def publish_video(ig, d, params, cover=""):
    """Resumable upload of DIR/reel.mp4 with the given container params, then publish.
    The upload is retried with a fresh container (Meta's upload server sometimes answers "Request processing failed")."""
    video = os.path.join(d, "reel.mp4")
    data = open(video, "rb").read()
    last = ""
    # Meta's upload server sometimes refuses several uploads in a row ("OIL Error FILE_NOT_FOUND", 2026-12-05 evening:
    # 3 of 3 failed; 2026-12-06 morning 5 of 5), so after the first failure Instagram fetches the video from a public
    # copy instead ("url"), then more direct uploads with fresh containers and growing pauses.
    tries = [None, "url", None, "application/octet-stream", None]
    if os.path.basename(os.path.normpath(d)) in os.environ.get("REEL_VIDEO_URL", ""):
        tries = ["url", None, "application/octet-stream", None, None]  # a public copy was given for this draft: use it first
    for attempt, ctype in enumerate(tries):
        if attempt >= 2:
            cover = ""  # two tries failed: rule the cover out as the reason
        if attempt and ctype != "url":
            time.sleep(30 + 30 * attempt)
        if ctype == "url":
            try:
                url = host_video(d)
                r = new_container(ig, {**params, "video_url": url}, cover)
                print(f"{params['media_type'].lower()} attempt {attempt + 1}: Instagram fetches the video from a public copy", flush=True)
            except (Exception, SystemExit) as e:
                print(f"  public copy failed: {str(e)[:300]}", flush=True)
                last = f"public copy failed: {str(e)[:200]}"
                continue
        else:
            r = new_container(ig, {**params, "upload_type": "resumable"}, cover)
            time.sleep(20)  # uploading right after creating the container gave "OIL Error FILE_NOT_FOUND" (2026-12-04)
            ok, msg = upload_video(r["uri"], data, ctype)
            print(f"{params['media_type'].lower()} upload attempt {attempt + 1} ({ctype or 'default type'}): {'ok' if ok else 'failed'} {msg}", flush=True)
        if ctype != "url" and not ok:
            st = container_status(r["id"])
            print("  container status:", json.dumps(st)[:400], flush=True)
            phase = ((st.get("video_status") or {}).get("uploading_phase") or {}).get("status")
            if phase != "complete":
                last = msg
                continue
        try:
            ready = is_ready(r["id"], tries=72)
        except SystemExit as e:  # ERROR / EXPIRED: Instagram couldn't fetch or process it; try the next way
            print(f"  {e}", flush=True)
            last = str(e)[:200]
            continue
        if ready is None:
            print(f"  container {r['id']} broke at Instagram after the upload: {json.dumps(container_status(r['id']))[:300]}", flush=True)
            last = "upload broke at Instagram"
            continue
        if not ready:
            # Uploaded, but Instagram is slow to process it (2026-12-05 evening: over 15 min). The bot keeps the
            # container and publishes it at a later check instead of uploading again.
            print(f"PENDING_CONTAINER: {r['id']}", flush=True)
            sys.exit(3)
        mid = publish_container(ig, r["id"], params.get("caption", ""))
        try:
            link = call("GET", mid, {"fields": "permalink"}).get("permalink")
        except SystemExit:
            link = None
        return link or f"https://www.instagram.com/stories/techindiadaily/ (media {mid})"
    sys.exit(f"Video upload failed {len(tries)} times: {last}")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--check", action="store_true"); ap.add_argument("--dir")
    ap.add_argument("--reel", action="store_true", help="publish DIR/reel.mp4 as a Reel instead of the carousel")
    ap.add_argument("--feed", action="store_true", help="with --reel: also show the Reel on the grid/feed")
    ap.add_argument("--story", action="store_true", help="post DIR/reel.mp4 as a Story")
    ap.add_argument("--container", help="with --reel/--story: publish this already-uploaded container once it's processed")
    a = ap.parse_args()
    if not TOKEN: sys.exit("IG_ACCESS_TOKEN is not set.")
    page = ids(); ig = page["instagram_business_account"]
    if a.check:
        print(f"OK: Page '{page['name']}' -> Instagram @{ig['username']} (id {ig['id']})"); return
    log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "posted.log")
    key = os.path.relpath(os.path.abspath(a.dir), os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    if a.reel: key += "#reel"
    if a.story: key += "#story"
    if os.path.exists(log) and any(l.split()[1:2] == [key] for l in open(log)):
        sys.exit(f"Already published ({key} is in posted.log). Not posting again.")
    full = container_state(a.container) if a.container else {}
    if a.container and broken(full):  # never going to finish: upload the video again in this same run
        print(f"Uploaded container {a.container} broke at Instagram ({json.dumps(full.get('video_status'))[:240]}); uploading again.", flush=True)
        a.container = None
    if a.container:
        st = full.get("status_code")
        if st == "IN_PROGRESS":
            print(f"PENDING_CONTAINER: {a.container}", flush=True); sys.exit(3)
        if st != "FINISHED":
            sys.exit(f"Uploaded container {a.container} is {st}; it can't be published")
        cap = open(os.path.join(a.dir, "caption.txt")).read().strip() if a.reel else ""
        mid = publish_container(ig, a.container, cap)
        link = call("GET", mid, {"fields": "permalink"}).get("permalink") or f"media {mid}"
        with open(log, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {link}\n")
        print(f"PUBLISHED: {link}"); return
    if a.story:
        link = publish_story(ig, a.dir)
        with open(log, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {link}\n")
        print(f"PUBLISHED: {link}"); return
    if a.reel:
        caption = open(os.path.join(a.dir, "caption.txt")).read().strip()
        link = publish_reel(ig, a.dir, caption, feed=a.feed, page=page)
        with open(log, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {link}\n")
        print(f"PUBLISHED: {link}"); return
    slides = sorted(glob.glob(os.path.join(a.dir, "slide-*.png")))
    caption = open(os.path.join(a.dir, "caption.txt")).read().strip()
    if not slides: sys.exit("No slide-*.png in " + a.dir)
    if os.environ.get("IMAGE_HOST", "page") == "catbox":
        urls = [host_catbox(to_jpeg(s)) for s in slides]
    else:
        urls = [host_image(page, s) for s in slides]
    print("hosted:", *urls, sep="\n  ")
    if len(urls) == 1:
        cid = call("POST", f"{ig['id']}/media", {"image_url": urls[0], "caption": caption})["id"]
    else:
        children = [call("POST", f"{ig['id']}/media", {"image_url": u, "is_carousel_item": "true"})["id"] for u in urls]
        for c in children: wait_ready(c)
        cid = call("POST", f"{ig['id']}/media", {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption})["id"]
    wait_ready(cid)
    mid = publish_container(ig, cid, caption)
    link = call("GET", mid, {"fields": "permalink"}).get("permalink")
    with open(log, "a") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {link}\n")
    print(f"PUBLISHED: {link}")

if __name__ == "__main__":
    main()
