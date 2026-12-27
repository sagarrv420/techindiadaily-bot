"""Free HD stock photos and video clips (free for commercial use, no attribution required).

Providers, first one with a key wins:
  PIXABAY_API_KEY  free key, shown at https://pixabay.com/api/docs/ after signing up
  PEXELS_API_KEY   free key from https://www.pexels.com/api/ (new keys paused as of Dec 2026)
Without a key every function returns False and callers fall back to AI images.
Files are downloaded (never hotlinked), as both providers ask.
"""
import datetime, json, os, random, urllib.parse, urllib.request

PIXABAY = os.environ.get("PIXABAY_API_KEY", "")
PEXELS = os.environ.get("PEXELS_API_KEY", "")
UA = "techindiadaily-bot"
MAX_BYTES = 80 * 1024 * 1024  # skip giant 4K files
# Clips and photos already shown in recent posts. Sagar (2026-12-08): "Don't use the same content again and again for
# creating reels". Before this, `used` only lived for one reel, so the same search ("person holding smartphone") picked
# the same top Pixabay clip in reel after reel. Committed by bot/commit.sh so every run remembers it.
HISTORY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stock_used.json")
HISTORY_DAYS = 30


def _today():
    return datetime.date.today().isoformat()


def load_history():
    """{"clips": {id: date}, "music": [bed names, newest last]}, with entries older than HISTORY_DAYS dropped."""
    try:
        h = json.load(open(HISTORY))
    except (OSError, ValueError):
        h = {}
    cut = (datetime.date.today() - datetime.timedelta(days=HISTORY_DAYS)).isoformat()
    h["clips"] = {k: v for k, v in (h.get("clips") or {}).items() if v >= cut}
    h["music"] = list(h.get("music") or [])[-10:]
    return h


def save_history(h):
    try:
        with open(HISTORY, "w") as f:
            json.dump(h, f, indent=0, sort_keys=True)
    except OSError as e:
        print(f"  stock history not saved: {e}")


def _remember(cid):
    h = load_history()
    h["clips"][cid] = _today()
    save_history(h)


def pick_music(beds):
    """A music bed not used in the last few reels (rotates through all of them), plus a random start second so even
    the same bed sounds different. Returns (path, start_seconds) or (None, 0)."""
    if not beds:
        return None, 0
    h = load_history()
    recent = h["music"][-(len(beds) - 1):] if len(beds) > 1 else []
    bed = random.choice([b for b in beds if os.path.basename(b) not in recent] or beds)
    h["music"] = (h["music"] + [os.path.basename(bed)])[-10:]
    save_history(h)
    return bed, random.randint(0, 20)


def _fresh_first(cands, used, good=lambda c: True):
    """Drop clips used in this reel; put clips shown in the last HISTORY_DAYS days last, oldest first (used only if
    nothing else fits). The best few fresh `good` ones are shuffled, so the same words don't always give the same picture."""
    seen = load_history()["clips"]
    cands = [c for c in cands if c[0] not in used]
    fresh, old = [c for c in cands if c[0] not in seen], [c for c in cands if c[0] in seen]
    best = [c for c in fresh if good(c)][:3]
    random.shuffle(best)
    return best + [c for c in fresh if c not in best] + sorted(old, key=lambda c: seen[c[0]])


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
    out.sort(key=lambda c: (c[3] <= c[2], c[4] < min_dur, -min(c[2], c[3])))
    return _fresh_first(out, used, good=lambda c: c[3] > c[2] and c[4] >= min_dur)  # shuffle only vertical, long-enough clips


def _stem(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "glasses")) else w


def exact(query, tags):
    """True when every meaningful word of the query is a tag. Whole words: "glasses" is not "glass"."""
    words = {_stem(w) for w in query.lower().replace(",", " ").split() if w not in STOP}
    return bool(words) and words <= {_stem(w) for w in tags.lower().replace(",", " ").split()}


def options(query, used, videos=4, photos=3):
    """Unused clips and photos for `query` with a thumbnail each, for footage.choose to look at (Pixabay only)."""
    if not PIXABAY or not query:
        return []
    seen, out = load_history()["clips"], []
    try:
        data = _get("https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
            {"key": PIXABAY, "q": query[:100], "video_type": "film", "safesearch": "true", "per_page": 100}))
        for h in data.get("hits", []):
            files = [f for f in h.get("videos", {}).values() if f.get("url") and (f.get("size") or 0) < MAX_BYTES
                     and min(f.get("width", 0), f.get("height", 0)) >= 720]
            thumb = next((f["thumbnail"] for f in reversed(list(h.get("videos", {}).values())) if f.get("thumbnail")), "")
            if files and thumb:
                f = min(files, key=lambda f: f.get("size") or 0)
                out.append({"id": "pb" + str(h["id"]), "url": f["url"], "thumb": thumb, "kind": "video", "tags": h.get("tags", ""),
                            "tall": f["height"] > f["width"]})
    except Exception as e:
        print(f"  stock video search failed ({query}): {type(e).__name__}")
    out = sorted((c for c in out if c["id"] not in used and c["id"] not in seen),
                 key=lambda c: (not c["tall"], -relevance(query, c["tags"])[0]))[:videos]
    try:
        data = _get("https://pixabay.com/api/?" + urllib.parse.urlencode(
            {"key": PIXABAY, "q": query[:100], "image_type": "photo", "orientation": "vertical", "min_height": 1200,
             "safesearch": "true", "per_page": 100}))
        found = [{"id": "pb" + str(p["id"]), "url": p.get("fullHDURL") or p["largeImageURL"], "thumb": p["webformatURL"],
                  "kind": "photo", "tags": p.get("tags", "")} for p in data.get("hits", [])]
        out += sorted((c for c in found if c["id"] not in used and c["id"] not in seen),
                      key=lambda c: -relevance(query, c["tags"])[0])[:photos]
    except Exception as e:
        print(f"  stock photo search failed ({query}): {type(e).__name__}")
    return out


def fetch(option, out):
    """Download a chosen option and remember it, so later reels don't show it again."""
    try:
        if _download(option["url"], out):
            _remember(option["id"])
            return True
    except Exception as e:
        print(f"  stock download failed ({option['id']}): {type(e).__name__}")
    return False


def video(query, min_dur, out, used):
    """Save an HD clip for `query` (vertical preferred; horizontal ones get centre-cropped later). `used` = ids taken."""
    if not (PIXABAY or PEXELS) or not query:
        return False
    try:
        cands = _candidates_video(query, min_dur, used)
    except Exception as e:
        print(f"  stock video search failed ({query}): {e}"); return False
    seen = load_history()["clips"]
    cands = [c for c in cands if c[0] not in seen]  # a clip shown lately: better a fresh photo (next step) than a repeat
    for cid, url, w, h, dur in cands[:4]:
        try:
            if _download(url, out):
                used.add(cid); _remember(cid); print(f"  stock video {cid} ({dur}s, {w}x{h})"); return True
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
    for cid, url in _fresh_first(cands, used):
        try:
            if _download(url, out):
                used.add(cid); _remember(cid); print(f"  stock photo {cid}"); return True
        except Exception as e:
            print(f"  stock photo download failed: {e}")
    return False
