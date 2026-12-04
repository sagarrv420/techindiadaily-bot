#!/usr/bin/env python3
"""Post an approved draft to the Facebook Page as well (same files, same caption), right after Instagram.

Usage:
  python3 publish_fb.py --dir DRAFT_DIR            # photo post (1 slide) or multi-photo post (carousel)
  python3 publish_fb.py --dir DRAFT_DIR --reel     # DRAFT_DIR/reel.mp4 as a Facebook Reel
  add --test to make hidden copies only (unpublished photos/post, DRAFT reel), which are deleted again:
  a permissions check that never shows anything on the Page.
Env: IG_ACCESS_TOKEN (the system-user token; the Page's own token is fetched from it). Never prints tokens.
"""
import argparse, glob, json, os, sys, time, urllib.error, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish as ig  # noqa: E402  (shares call(), ids() and the token clean-up)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def fb_caption(d):
    cap = open(os.path.join(d, "caption.txt")).read().strip()
    return cap.replace("Follow @techindiadaily for", "Follow Tech India Daily for")


def permalink(obj_id):
    try:
        u = ig.call("GET", obj_id, {"fields": "permalink_url"}).get("permalink_url", "")
    except SystemExit:
        u = ""
    if u.startswith("/"):
        u = "https://www.facebook.com" + u
    return u or f"https://www.facebook.com/{obj_id}"


def delete(obj_id):
    try:
        ig.call("POST", obj_id, {"method": "delete"})
    except SystemExit as e:
        print(f"  (could not delete test object {obj_id}: {str(e)[:120]})")


def post_photos(page, d, caption, test):
    slides = sorted(glob.glob(os.path.join(d, "slide-*.png")))
    if not slides:
        sys.exit("No slide-*.png in " + d)
    if len(slides) == 1:
        r = ig.call("POST", f"{page['id']}/photos", {"caption": caption, "published": "false" if test else "true"},
                    files={"source": slides[0]})
        if test:
            delete(r["id"]); return f"test photo {r['id']} (created and deleted)"
        return permalink(r.get("post_id") or r["id"])
    photo_ids = [ig.call("POST", f"{page['id']}/photos", {"published": "false"}, files={"source": s})["id"] for s in slides]
    params = {"message": caption, "published": "false" if test else "true"}
    for i, pid in enumerate(photo_ids):
        params[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
    r = ig.call("POST", f"{page['id']}/feed", params)
    if test:
        delete(r["id"])
        for pid in photo_ids:
            delete(pid)
        return f"test multi-photo post {r['id']} with {len(photo_ids)} photos (created and deleted)"
    return permalink(r["id"])


def post_reel(page, d, caption, test):
    data = open(os.path.join(d, "reel.mp4"), "rb").read()
    r = ig.call("POST", f"{page['id']}/video_reels", {"upload_phase": "start"})
    vid, url = r["video_id"], r["upload_url"]
    time.sleep(5)
    req = urllib.request.Request(url, data=data, headers={
        "Authorization": f"OAuth {ig.TOKEN}", "offset": "0", "file_size": str(len(data)),
        "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            print("facebook reel upload:", resp.read()[:200].decode(errors="replace"), flush=True)
    except urllib.error.HTTPError as e:
        sys.exit(f"Facebook reel upload failed {e.code}: {e.read().decode(errors='replace')[:300].replace(ig.TOKEN, '***')}")
    r = ig.call("POST", f"{page['id']}/video_reels", {"upload_phase": "finish", "video_id": vid,
                                                      "video_state": "DRAFT" if test else "PUBLISHED", "description": caption})
    print("facebook reel finish:", r, flush=True)
    st = {}
    for _ in range(50):
        st = ig.call("GET", vid, {"fields": "status"}).get("status", {})
        vs, pub = st.get("video_status"), (st.get("publishing_phase") or {}).get("status")
        if vs in ("error", "upload_failed", "expired"):
            sys.exit(f"Facebook reel processing failed: {json.dumps(st)[:400]}")
        if vs == "ready" and (test or pub in ("complete", None)):
            break
        time.sleep(6)
    print("facebook reel status:", json.dumps(st)[:300], flush=True)
    if test:
        delete(vid); return f"test draft reel {vid} (created and deleted)"
    return permalink(vid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--reel", action="store_true")
    ap.add_argument("--test", action="store_true", help="hidden copies only, deleted again")
    a = ap.parse_args()
    if not ig.TOKEN:
        sys.exit("IG_ACCESS_TOKEN is not set.")
    page = ig.ids()
    ig.TOKEN = page["access_token"]  # Page token for everything Page-side
    caption = fb_caption(a.dir)
    log = os.path.join(ROOT, "posted.log")
    key = os.path.relpath(os.path.abspath(a.dir), os.path.abspath(ROOT)) + ("#fbreel" if a.reel else "#fb")
    if not a.test and os.path.exists(log) and any(l.split()[1:2] == [key] for l in open(log)):
        sys.exit(f"Already on Facebook ({key} is in posted.log). Not posting again.")
    link = post_reel(page, a.dir, caption, a.test) if a.reel else post_photos(page, a.dir, caption, a.test)
    if a.test:
        print(f"TEST OK: {link}"); return
    with open(log, "a") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {key} {link}\n")
    print(f"PUBLISHED: {link}")


if __name__ == "__main__":
    main()
