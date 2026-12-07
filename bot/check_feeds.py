"""Read-only news source check: fetch every feed (current list + candidates), count last-24h items, and try to read one
article from each the way notes_for does (browser-like page fetch, then the feed's own article text as fallback).
Posts nothing, sends nothing to Telegram, writes nothing. With SHORTLIST=1 and GEMINI_API_KEY it also prints the
shortlist the bot would pick from all feeds right now (Claude, 2026-12-07)."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import free_llm as F

# Indian startup / tech sites Sagar asked to add (2026-12-07); a site can appear twice with different feed URLs.
CANDIDATES = [
    ("Indian Startup News", "https://indianstartupnews.com/feed", False),
    ("Indian Startup News", "https://indianstartupnews.com/rss", False),
    ("Entrackr", "https://entrackr.com/feed", False),
    ("Entrackr", "https://entrackr.com/rss", False),
    ("YourStory", "https://yourstory.com/feed", False),
    ("YourStory", "https://yourstory.com/rss", False),
    ("Trak.in", "https://trak.in/feed/", False),
    ("Techcircle", "https://www.techcircle.in/feed", False),
    ("ET Startups", "https://economictimes.indiatimes.com/tech/startups/rssfeeds/78570540.cms", False),
    ("Moneycontrol Tech", "https://www.moneycontrol.com/rss/technology.xml", False),
    ("Business Standard Tech", "https://www.business-standard.com/rss/technology-108.rss", False),
    ("Indian Express Tech", "https://indianexpress.com/section/technology/feed/", False),
    ("HT Tech", "https://tech.hindustantimes.com/rss/tech", False),
    ("Analytics India Mag", "https://analyticsindiamag.com/feed/", False),
    ("BGR India", "https://www.bgr.in/feed/", False),
    ("91mobiles", "https://www.91mobiles.com/hub/feed/", False),
    ("TechPP", "https://techpp.com/feed/", False),
    ("StartupTalky", "https://startuptalky.com/rss/", False),
]


def check(name, url, official):
    try:
        raw = F.fetch(url)
    except Exception as e:
        return f"FAIL  {name:24} {url}  feed error: {str(e)[:80]}"
    items = F.headlines(hours=24, limit=200, feeds=[(name, url, official)])
    if not items:
        return f"EMPTY {name:24} {url}  feed ok ({len(raw)} bytes) but 0 items in last 24h"
    it = items[0]
    page = F.article_text(it["link"], limit=9000)
    page_n = 0 if page.startswith("(") else len(page)
    feed_n = len(it.get("feed_text", ""))
    usable = max(page_n, feed_n) >= 400
    how = "page" if page_n >= 400 else ("feed text" if feed_n >= 400 else "none")
    return (f"{'OK   ' if usable else 'NOART'} {name:24} {url}  24h items={len(items):3}  newest={it['age_h']}h  "
            f"article: page={page_n} feed={feed_n} -> {how}  | {it['title'][:70]}")


if __name__ == "__main__":
    print("== Candidates ==", flush=True)
    for c in CANDIDATES:
        print(check(*c), flush=True)
    print("\n== Current list (free_llm.FEEDS) ==", flush=True)
    for c in F.FEEDS:
        print(check(*c), flush=True)
    if os.environ.get("SHORTLIST") == "1" and F.KEY:
        import datetime
        print("\n== Shortlist from all feeds right now (dry run, nothing written) ==", flush=True)
        for r in F.shortlist([], datetime.date.today().isoformat(), n=10):
            print(f"{r['score']:2}/10  {r['title'][:90]}  <- {', '.join(sorted({g['source'] for g in r['group']}))}", flush=True)
