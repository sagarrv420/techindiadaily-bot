"""Free HD stock photos and video clips (free for commercial use, no attribution required).

Providers, first one with a key wins:
  PIXABAY_API_KEY  free key, shown at https://pixabay.com/api/docs/ after signing up
  PEXELS_API_KEY   free key from https://www.pexels.com/api/ (new keys paused as of Dec 2026)
Without a key every function returns False and callers fall back to AI images.
Files are downloaded (never hotlinked), as both providers ask.
"""
import json, os, urllib.parse, urllib.request

PIXABAY = os.environ.get("PIXABAY_API_KEY", "")
PEXELS = os.environ.get("PEXELS_API_KEY", "")
UA = "techindiadaily-bot"
MAX_BYTES = 80 * 1024 * 1024  # skip giant 4K files


def _get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _download(url, out):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180) as r, open(out, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    return os.path.getsize(out) > 20000


STOP = {"a", "an", "the", "of", "in", "on", "with", "and", "at", "for", "to", "people", "person", "view", "close", "up"}


def relevance(query, tags):
    """How many of the query's words appear in the result's tags (prefix match, so 'antennas' ~ 'antenna').
    Pixabay's search is loose ('satellite dish' returned a salad), so results whose tags miss the topic are dropped."""
    words = [w for w in query.lower().replace(",", " ").split() if w not in STOP]
    tagw = tags.lower().replace(",", " ").split()
    return sum(any(t[:5] == w[:5] for t in tagw) for w in words), len(words)


def _relevant(query, tags):
    hit, n = relevance(query, tags)
    return hit >= max(1, (n + 1) // 2)


def _candidates_video(query, min_dur, used):
    """[(id, url, w, h, duration)] best first: vertical before horizontal, long enough, sharpest."""
    out = []
    if PIXABAY:
        data = _get("https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
            {"key": PIXABAY, "q": query[:100], "video_type": "film", "safesearch": "true", "per_page": 30}))
        for h in data.get("hits", []):
            files = [f for f in h.get("videos", {}).values() if f.get("url") and (f.get("size") or 0) < MAX_BYTES]
            files = [f for f in files if min(f.get("width", 0), f.get("height", 0)) >= 1080] or \
                    [f for f in files if min(f.get("width", 0), f.get("height", 0)) >= 720]
            if files and _relevant(query, h.get("tags", "")):
                f = min(files, key=lambda f: f.get("size") or 0)
                out.append(("pb" + str(h["id"]), f["url"], f["width"], f["height"], h.get("duration", 0)))
    elif PEXELS:
        data = _get("https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
            {"query": query, "orientation": "portrait", "size": "medium", "per_page": 20}), {"Authorization": PEXELS})
        for v in data.get("videos", []):
            files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and (f.get("height") or 0) >= 1280]
            if files:
                f = min(files, key=lambda f: abs((f.get("height") or 0) - 1920))
                out.append(("px" + str(v["id"]), f["link"], f.get("width", 0), f.get("height", 0), v.get("duration", 0)))
    out = [c for c in out if c[0] not in used]
    out.sort(key=lambda c: (c[3] <= c[2], c[4] < min_dur, -min(c[2], c[3])))
    return out


def video(query, min_dur, out, used):
    """Save an HD clip for `query` (vertical preferred; horizontal ones get centre-cropped later). `used` = ids taken."""
    if not (PIXABAY or PEXELS) or not query:
        return False
    try:
        cands = _candidates_video(query, min_dur, used)
    except Exception as e:
        print(f"  stock video search failed ({query}): {e}"); return False
    for cid, url, w, h, dur in cands[:4]:
        try:
            if _download(url, out):
                used.add(cid); print(f"  stock video {cid} ({dur}s, {w}x{h})"); return True
        except Exception as e:
            print(f"  stock video download failed: {e}")
    return False


def photo(query, out, used, w=1080, h=1920):
    """Save a vertical HD photo for `query` (callers upscale it if it is smaller than w x h)."""
    if not (PIXABAY or PEXELS) or not query:
        return False
    try:
        if PIXABAY:
            data = _get("https://pixabay.com/api/?" + urllib.parse.urlencode(
                {"key": PIXABAY, "q": query[:100], "image_type": "photo", "orientation": "vertical",
                 "min_height": 1200, "safesearch": "true", "per_page": 30}))
            cands = [("pb" + str(p["id"]), p.get("fullHDURL") or p["largeImageURL"]) for p in data.get("hits", [])
                     if _relevant(query, p.get("tags", ""))]
        else:
            data = _get("https://api.pexels.com/v1/search?" + urllib.parse.urlencode(
                {"query": query, "orientation": "portrait", "size": "large", "per_page": 20}), {"Authorization": PEXELS})
            cands = [("px" + str(p["id"]), p["src"]["original"] + "?" + urllib.parse.urlencode(
                {"auto": "compress", "cs": "tinysrgb", "fit": "crop", "w": w, "h": h})) for p in data.get("photos", [])]
    except Exception as e:
        print(f"  stock photo search failed ({query}): {e}"); return False
    for cid, url in cands:
        if cid in used:
            continue
        try:
            if _download(url, out):
                used.add(cid); print(f"  stock photo {cid}"); return True
        except Exception as e:
            print(f"  stock photo download failed: {e}")
    return False
