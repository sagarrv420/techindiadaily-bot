#!/usr/bin/env python3
"""Publish an approved carousel (or single image) to Instagram.

Images are hosted on catbox.moe (IMAGE_HOST=catbox; refuses uploads from the cloud as of 2026-12-04) or as unpublished
Facebook Page photos (IMAGE_HOST=page, default; needs pages_manage_posts on the token), so Instagram can fetch them.

Usage:
  python3 publish.py --check                      # read-only token test
  python3 publish.py --dir DRAFT_DIR              # publish DRAFT_DIR/slide-*.png + caption.txt
Env: IG_ACCESS_TOKEN (system-user token). Never prints the token.
"""
import argparse, glob, json, os, sys, time, urllib.parse, urllib.request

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
    r = call("POST", f"{page['id']}/photos", {"published": "false", "temporary": "true"}, files={"source": path})
    url = call("GET", r["id"], {"fields": "images"})["images"][0]["source"]
    TOKEN = saved
    return url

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

def host_video(page, path):
    """Upload the video to the Facebook Page as a DRAFT reel (never shown) and return (video_id, CDN url) for Instagram's
    video_url. Fallback for when Instagram's own upload server keeps refusing the file (2026-12-05: 8 refusals in a row).
    Uses the Page's reel upload, which the system user may do (a plain unpublished /videos upload needs Page admin)."""
    global TOKEN
    saved, TOKEN = TOKEN, page["access_token"]
    try:
        r = call("POST", f"{page['id']}/video_reels", {"upload_phase": "start"})
        vid, upload_url = r["video_id"], r["upload_url"]
        time.sleep(5)
        data = open(path, "rb").read()
        req = urllib.request.Request(upload_url, data=data, headers={
            "Authorization": f"OAuth {TOKEN}", "offset": "0", "file_size": str(len(data))})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                print("facebook upload:", resp.read()[:120].decode(errors="replace"), flush=True)
        except urllib.error.HTTPError as e:
            sys.exit(f"Facebook video hosting upload failed {e.code}: {e.read().decode(errors='replace')[:300].replace(TOKEN, '***')}")
        call("POST", f"{page['id']}/video_reels", {"upload_phase": "finish", "video_id": vid, "video_state": "DRAFT",
                                                    "description": "hosting copy for Instagram"})
        info = {}
        for _ in range(90):
            info = call("GET", vid, {"fields": "status,source"})
            vs = (info.get("status") or {}).get("video_status")
            if vs == "ready" and info.get("source"):
                return vid, info["source"]
            if vs in ("error", "upload_failed", "expired"):
                break
            time.sleep(5)
        sys.exit(f"Facebook video {vid} not ready: {json.dumps(info)[:300]}")
    finally:
        TOKEN = saved


def delete_hosted_video(page, vid):
    global TOKEN
    saved, TOKEN = TOKEN, page["access_token"]
    try:
        call("POST", vid, {"method": "delete"})
    except SystemExit as e:
        print(f"  (could not delete the hosting copy {vid}: {str(e)[:150]})", flush=True)
    finally:
        TOKEN = saved


def publish_video_hosted(ig, d, params, publish=True):
    """Host the video on the Facebook Page (unpublished), let Instagram fetch it by URL, publish, then delete the copy."""
    page = ids()
    vid, url = host_video(page, os.path.join(d, "reel.mp4"))
    print(f"hosted on Facebook as unpublished video {vid}", flush=True)
    try:
        r = call("POST", f"{ig['id']}/media", {**params, "video_url": url})
        wait_ready(r["id"], tries=120)
        if not publish:
            return f"TEST OK: container {r['id']} FINISHED (not published)"
        mid = call("POST", f"{ig['id']}/media_publish", {"creation_id": r["id"]})["id"]
        try:
            link = call("GET", mid, {"fields": "permalink"}).get("permalink")
        except SystemExit:
            link = None
        return link or f"https://www.instagram.com/techindiadaily/ (media {mid})"
    finally:
        delete_hosted_video(page, vid)


def to_jpeg(path):
    """Instagram only accepts JPEG for images; convert PNG slides to high-quality JPEG."""
    from PIL import Image
    out = path.rsplit(".", 1)[0] + ".jpg"
    Image.open(path).convert("RGB").save(out, "JPEG", quality=92)
    return out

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
        return call("GET", cid, {"fields": "status_code,status,video_status"})
    except SystemExit as e:
        return {"error": str(e)[:300]}


def publish_reel(ig, d, caption, feed=False):
    """Upload DIR/reel.mp4 straight to Instagram as a Reel (resumable upload, no public hosting needed).
    feed=True: also on the grid/feed (the morning reel is its own post). False: Reels tab and Reels feed only."""
    return publish_video(ig, d, {"media_type": "REELS", "caption": caption, "share_to_feed": "true" if feed else "false"})


def publish_story(ig, d):
    """Post DIR/reel.mp4 as a Story too (Sagar, 2026-12-04). The API can't add a reel sticker, so the video itself is shared."""
    return publish_video(ig, d, {"media_type": "STORIES"})


def publish_video(ig, d, params):
    """Resumable upload of DIR/reel.mp4 with the given container params, then publish.
    The upload is retried with a fresh container (Meta's upload server sometimes answers "Request processing failed")."""
    video = os.path.join(d, "reel.mp4")
    data = open(video, "rb").read()
    last = ""
    # Meta's upload server sometimes refuses many uploads in a row ("OIL Error FILE_NOT_FOUND", 2026-12-05 evening:
    # 8 of 8 failed), so after 2 tries the video goes to Instagram by URL via an unpublished Facebook Page copy.
    tries = [None, "application/octet-stream"]
    for attempt, ctype in enumerate(tries):
        if attempt:
            time.sleep(30 + 30 * attempt)
        r = call("POST", f"{ig['id']}/media", {**params, "upload_type": "resumable"})
        time.sleep(20)  # uploading right after creating the container gave "OIL Error FILE_NOT_FOUND" (2026-12-04)
        ok, msg = upload_video(r["uri"], data, ctype)
        print(f"{params['media_type'].lower()} upload attempt {attempt + 1} ({ctype or 'default type'}): {'ok' if ok else 'failed'} {msg}", flush=True)
        if not ok:
            st = container_status(r["id"])
            print("  container status:", json.dumps(st)[:400], flush=True)
            phase = ((st.get("video_status") or {}).get("uploading_phase") or {}).get("status")
            if phase != "complete":
                last = msg
                continue
        wait_ready(r["id"], tries=72)
        mid = call("POST", f"{ig['id']}/media_publish", {"creation_id": r["id"]})["id"]
        try:
            link = call("GET", mid, {"fields": "permalink"}).get("permalink")
        except SystemExit:
            link = None
        return link or f"https://www.instagram.com/stories/techindiadaily/ (media {mid})"
    print(f"Instagram's upload server refused {len(tries)} times ({last[:120]}); hosting the video on the Facebook Page instead", flush=True)
    return publish_video_hosted(ig, d, params)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--check", action="store_true"); ap.add_argument("--dir")
    ap.add_argument("--reel", action="store_true", help="publish DIR/reel.mp4 as a Reel instead of the carousel")
    ap.add_argument("--feed", action="store_true", help="with --reel: also show the Reel on the grid/feed")
    ap.add_argument("--story", action="store_true", help="post DIR/reel.mp4 as a Story")
    ap.add_argument("--test-hosted", action="store_true", help="check the Facebook-hosted reel path without publishing")
    a = ap.parse_args()
    if not TOKEN: sys.exit("IG_ACCESS_TOKEN is not set.")
    page = ids(); ig = page["instagram_business_account"]
    if a.check:
        print(f"OK: Page '{page['name']}' -> Instagram @{ig['username']} (id {ig['id']})"); return
    if a.test_hosted:
        print(publish_video_hosted(ig, a.dir, {"media_type": "REELS", "caption": "test", "share_to_feed": "false"}, publish=False)); return
    log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "posted.log")
    key = os.path.relpath(os.path.abspath(a.dir), os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    if a.reel: key += "#reel"
    if a.story: key += "#story"
    if os.path.exists(log) and any(l.split()[1:2] == [key] for l in open(log)):
        sys.exit(f"Already published ({key} is in posted.log). Not posting again.")
    if a.story:
        link = publish_story(ig, a.dir)
        with open(log, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {link}\n")
        print(f"PUBLISHED: {link}"); return
    if a.reel:
        caption = open(os.path.join(a.dir, "caption.txt")).read().strip()
        link = publish_reel(ig, a.dir, caption, feed=a.feed)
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
    mid = call("POST", f"{ig['id']}/media_publish", {"creation_id": cid})["id"]
    link = call("GET", mid, {"fields": "permalink"}).get("permalink")
    with open(log, "a") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {link}\n")
    print(f"PUBLISHED: {link}")

if __name__ == "__main__":
    main()
