#!/usr/bin/env python3
"""Check the token's permissions, and optionally delete one Instagram post.

Usage:
  python3 pipeline/delete_media.py                                  # show what the token may do
  python3 pipeline/delete_media.py --media ID --shortcode SHORTCODE  # delete that post
  python3 pipeline/delete_media.py --media find --shortcode SHORTCODE  # only show the id of that recent post, delete nothing
The shortcode (the part after /p/ or /reel/ in the link) must match the media id, so a typo can't delete the wrong post.
Needs instagram_manage_contents on IG_ACCESS_TOKEN. Never prints the token.
"""
import argparse, json, os, sys, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
from publish import API, TOKEN, call, ids

ap = argparse.ArgumentParser()
ap.add_argument("--media", default="")
ap.add_argument("--shortcode", default="")
a = ap.parse_args()
if not TOKEN: sys.exit("IG_ACCESS_TOKEN is not set.")

try:
    perms = call("GET", "me/permissions").get("data", [])
    granted = sorted(p["permission"] for p in perms if p.get("status") == "granted")
    print("Token permissions:", ", ".join(granted) or "(none listed)")
    for need in ("instagram_manage_contents", "instagram_manage_insights"):
        print(f"  {need}: {'YES' if need in granted else 'missing'}")
except SystemExit as e:
    print("Could not list permissions:", e)

page = ids(); ig = page["instagram_business_account"]
print(f"Instagram account: @{ig.get('username')}")
if not a.media:
    sys.exit(0)

if a.media == "find":  # posted.log keeps links, not ids (2026-12-28)
    recent = call("GET", f"{ig['id']}/media", {"fields": "id,permalink", "limit": "50"}).get("data", [])
    hit = [x["id"] for x in recent if a.shortcode and f"/{a.shortcode}/" in x.get("permalink", "")]
    print("MEDIA_ID:", hit[0] if hit else "not found among the last 50 posts", "(nothing deleted)")
    sys.exit(0)

m = call("GET", a.media, {"fields": "id,permalink,caption,timestamp,owner"})
link = m.get("permalink", "")
print(f"Post {m['id']}: {link} ({m.get('timestamp')}) {(m.get('caption') or '')[:60]!r}")
if (m.get("owner") or {}).get("id") not in (None, ig["id"]):
    sys.exit("That post is not on our account. Nothing deleted.")
if not a.shortcode or f"/{a.shortcode}/" not in link:
    sys.exit(f"The link does not contain /{a.shortcode}/. Nothing deleted.")

req = urllib.request.Request(f"{API}/{a.media}?" + urllib.parse.urlencode({"access_token": TOKEN}), method="DELETE")
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        print("Deleted:", json.load(r))
except urllib.error.HTTPError as e:
    sys.exit(f"Delete failed {e.code}: {e.read().decode(errors='replace').replace(TOKEN, '***')}")
