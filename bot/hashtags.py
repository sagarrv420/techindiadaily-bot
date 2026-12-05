"""Hashtags for Instagram and YouTube Shorts (Sagar, 2026-12-06: "add some viral hashtags so that it will go viral").

No hashtag makes a post viral; hashtags put it in front of people who follow or search that topic. So every post gets
a fixed reach pair plus the writer's most specific topic tags:
  Instagram: at most 5 hashtags per post (Instagram's limit since Dec 2025): 3 topic tags + #TechNews #TechNewsIndia.
  YouTube:   up to 10 (YouTube ignores ALL hashtags on a video with more than 15): a topic tag first, then
             #TechNews #Shorts #TechNewsIndia, more topic tags, #IndiaTech #TechShorts. Hidden tags get keywords.
Tags with no search value or that only look spammy (#viral, #trending, #fyp, our own name) are dropped.
"""
import re

REACH_IG = ["#TechNews", "#TechNewsIndia"]
REACH_YT = ["#TechNews", "#Shorts", "#TechNewsIndia"]
EXTRA_YT = ["#IndiaTech", "#TechShorts"]
YT_KEYWORDS = ["Techiee India Daily", "tech news India", "tech news", "tech news today", "India tech news",
               "technology news", "tech shorts"]
SKIP = {t.lower() for t in ["TechNews", "TechNewsIndia", "IndiaTech", "TechIndia", "TechShorts", "Shorts",
                            "TechIndiaDaily", "TechieeIndiaDaily", "Viral", "Trending", "Explore", "ExplorePage",
                            "FYP", "ForYou", "Reels", "ReelsIndia", "InstaReels", "Tech", "Technology", "News"]}
IG_MAX, YT_MAX = 5, 10
TAG = re.compile(r"#\w+", re.UNICODE)


def split(caption):
    """(body, tags): tags from the trailing lines that hold only hashtags; body is the rest."""
    lines = caption.rstrip().split("\n")
    tags = []
    while lines and lines[-1].strip() and all(w.startswith("#") for w in lines[-1].split()):
        tags = TAG.findall(lines.pop()) + tags
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines), tags


def _topics(tags):
    out, seen = [], set()
    for t in tags:
        k = t[1:].lower()
        if k and k not in SKIP and k not in seen and not k.isdigit():
            seen.add(k)
            out.append(t)
    return out


def _pick(*groups, limit, taken=()):
    out, seen = [], {t.lower() for t in taken}
    for g in groups:
        for t in g:
            if t.lower() not in seen and len(out) < limit:
                seen.add(t.lower())
                out.append(t)
    return out


def instagram(caption):
    """Caption with its hashtag line rebuilt: up to 3 topic tags + #TechNews #TechNewsIndia, 5 in all
    (hashtags inside the text count too)."""
    body, tags = split(caption)
    in_body = TAG.findall(body)
    room = max(0, IG_MAX - len(in_body))
    topics = _topics(tags)
    line = _pick(topics[:max(0, room - len(REACH_IG))], REACH_IG, topics, limit=room, taken=in_body)
    return (body + "\n\n" + " ".join(line)).strip() if line else body


BRANDS = ["YouTube", "WhatsApp", "OnePlus", "PlayStation", "MacBook", "iPhone", "iPad", "AirPods", "ChatGPT", "OpenAI",
          "DeepSeek", "LinkedIn", "PhonePe", "PayPal", "TikTok", "SpaceX", "GitHub", "PlayStore", "AppStore", "FaceTime"]


def _words(tag):
    """'SamsungGalaxyS27' -> 'Samsung GalaxyS27', 'AndroidAuto' -> 'Android Auto'; brand names stay whole."""
    for i, b in enumerate(BRANDS):
        tag = tag.replace(b, chr(0xE000 + i))   # one private-use character per brand while splitting
    tag = re.sub(r"(?<=[a-z0-9])(?=[A-Z][a-z])", " ", tag)
    tag = re.sub(r"(?<=[A-Za-z0-9])(?=[\ue000-\ue0ff])|(?<=[\ue000-\ue0ff])(?=[A-Za-z\ue000-\ue0ff])", " ", tag)
    for i, b in enumerate(BRANDS):
        tag = tag.replace(chr(0xE000 + i), b)
    return tag.strip()


def youtube(caption):
    """(hashtag list for the description, hidden tags) for a Short made from this Instagram caption."""
    body, tags = split(caption)
    topics = _topics(tags + TAG.findall(body))
    line = _pick(topics[:1], REACH_YT, topics[1:5], EXTRA_YT, limit=YT_MAX)
    words = [_words(t[1:]) for t in topics[:6]]
    hidden, size = [], 0
    for k in _pick(words, YT_KEYWORDS, limit=20):
        if size + len(k) + 3 > 450:   # YouTube allows 500 characters of tags
            break
        hidden.append(k)
        size += len(k) + 3
    return line, hidden
