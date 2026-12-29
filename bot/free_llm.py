"""Free research + writing: news from public RSS feeds, writing with Google's Gemini API free tier.

Needs env GEMINI_API_KEY (free key from aistudio.google.com, no card).
Model: GEMINI_TEXT_MODEL, else the first of MODELS that this key can use (older models get retired for new keys).
"""
import datetime, email.utils, html, json, os, re, time, urllib.error, urllib.request
import xml.etree.ElementTree as ET

KEY = os.environ.get("GEMINI_API_KEY", "")
MODELS = [m for m in [os.environ.get("GEMINI_TEXT_MODEL"), "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-flash-latest"] if m]
API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
UA = {"User-Agent": "Mozilla/5.0 (techindiadaily-bot)"}
# Some news sites and newsrooms refuse a bot user agent for article pages (7 Dec 2026 morning: every shortlisted article came
# back too short three runs in a row). Articles are fetched like a normal browser; feeds keep the honest UA (Claude, 2026-12-07).
BROWSER_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/131.0 Safari/537.36", "Accept": "text/html,application/xhtml+xml",
              "Accept-Language": "en-IN,en;q=0.9"}
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"

# Global tech first (framework: global tech, explained for India), official newsrooms, then Indian outlets for ₹ prices/launch dates.
FEEDS = [
    # Apple's India newsroom carries the same stories as the global one, with India pages (Sagar, 2026-12-06).
    ("Apple Newsroom India", "https://www.apple.com/in/newsroom/rss-feed.rss", True),
    ("Google Blog", "https://blog.google/rss/", True),
    ("OpenAI News", "https://openai.com/news/rss.xml", True),
    ("Samsung Newsroom", "https://news.samsung.com/global/feed", True),
    # More official sources so more stories pass the trust rule on their own (Sagar, 2026-12-06).
    # India-focused: launches with ₹ prices, features rolling out in India, payment and government rules.
    ("Samsung Newsroom India", "https://news.samsung.com/in/feed", True),
    ("Google India Blog", "https://blog.google/intl/en-in/rss/", True),
    ("RBI Press Releases", "https://www.rbi.org.in/pressreleases_rss.xml", True),  # mostly banking notices; scoring drops them
    ("PIB India", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3", True),  # all ministries; may block some servers
    # Global big names.
    ("Microsoft News", "https://news.microsoft.com/source/feed/", True),
    ("NVIDIA Newsroom", "https://nvidianews.nvidia.com/releases.xml", True),
    ("Meta Newsroom", "https://about.fb.com/feed/", True),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml", True),
    ("Android Developers", "https://developer.android.com/static/blog/atom.xml", True),
    ("Amazon News", "https://www.aboutamazon.com/news/feed", True),
    ("The Verge", "https://www.theverge.com/rss/index.xml", False),
    ("TechCrunch", "https://techcrunch.com/feed/", False),
    ("Engadget", "https://www.engadget.com/rss.xml", False),
    ("9to5Google", "https://9to5google.com/feed/", False),
    ("9to5Mac", "https://9to5mac.com/feed/", False),
    ("Android Authority", "https://www.androidauthority.com/feed/", False),
    ("GSMArena", "https://www.gsmarena.com/rss-news-reviews.php3", False),
    ("Gadgets 360", "https://feeds.feedburner.com/gadgets360-latest", False),
    ("Mint Tech", "https://www.livemint.com/rss/technology", False),
    ("ET Tech", "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms", False),
    ("The Hindu Tech", "https://www.thehindu.com/sci-tech/technology/feeder/default.rss", False),
    ("Inc42", "https://inc42.com/feed/", False),
    ("MediaNama", "https://www.medianama.com/feed/", False),  # Indian tech policy: UPI, SIM, telecom and data rules
    # Indian startup news (Sagar, 2026-12-07). Each checked with bot/check_feeds.py on GitHub: feed works and articles read.
    # Left out: ET Startups (article pages unreadable), Trak.in/Techcircle/HT Tech (broken or stale feeds),
    # Moneycontrol/Business Standard/Indian Express (403 to servers).
    ("Indian Startup News", "https://indianstartupnews.com/rss", False),
    ("Entrackr", "https://entrackr.com/rss", False),
    ("YourStory", "https://yourstory.com/feed", False),
    ("StartupTalky", "https://startuptalky.com/rss/", False),
    ("Analytics India Mag", "https://analyticsindiamag.com/feed/", False),  # Indian AI industry; articles come from the feed text
    ("TechPP", "https://techpp.com/feed/", False),
]
ATOM = "{http://www.w3.org/2005/Atom}"


def fetch(url, timeout=30, headers=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers or UA), timeout=timeout) as r:
        return r.read()


def _when(txt):
    if not txt:
        return None
    try:
        w = email.utils.parsedate_to_datetime(txt)
    except Exception:
        try:
            w = datetime.datetime.fromisoformat(txt.strip().replace("Z", "+00:00"))
        except Exception:
            return None
    return w if w.tzinfo else w.replace(tzinfo=datetime.timezone.utc)


def headlines(hours=24, limit=150, feeds=None):
    """Last-24h headlines from all feeds (RSS or Atom), newest first, with source name and age."""
    now = datetime.datetime.now(datetime.timezone.utc)
    items, seen = [], set()
    for name, url, official in feeds or FEEDS:
        try:
            root = ET.fromstring(fetch(url))
        except Exception as e:
            print(f"feed failed {name}: {e}"); continue
        entries = list(root.iter("item")) or list(root.iter(ATOM + "entry"))
        for it in entries[:40]:
            title = (it.findtext("title") or it.findtext(ATOM + "title") or "").strip()
            link = (it.findtext("link") or "").strip()
            if not link:
                l = it.find(ATOM + "link")
                link = l.get("href", "") if l is not None else ""
            desc = it.findtext("description") or it.findtext(ATOM + "summary") or it.findtext(ATOM + "content") or ""
            full = it.findtext(CONTENT) or it.findtext(ATOM + "content") or ""  # many feeds carry the whole article
            full = "\n".join(" ".join(html.unescape(re.sub("<[^>]+>", " ", p)).split())
                             for p in re.split(r"(?i)</p>|<br\s*/?>", full))
            desc = " ".join(re.sub("<[^>]+>", " ", html.unescape(desc)).split())
            when = _when(it.findtext("pubDate") or it.findtext(ATOM + "published") or it.findtext(ATOM + "updated"))
            if not title or not link or link in seen or (when and when < now - datetime.timedelta(hours=hours)):
                continue
            seen.add(link)
            age = round((now - when).total_seconds() / 3600, 1) if when else None
            items.append({"title": html.unescape(title), "link": link, "source": name, "official": official,
                          "age_h": age, "summary": desc[:300], "feed_text": full.strip()[:15000]})
    items.sort(key=lambda x: x["age_h"] if x["age_h"] is not None else 99)
    return items[:limit]


def article_text(url, limit=15000):
    try:
        raw = fetch(url, headers=BROWSER_UA).decode("utf-8", "replace")
    except Exception as e:
        return f"(could not fetch article: {e})"
    raw = re.sub(r"(?is)<(script|style|nav|footer|header|aside|form)[^>]*>.*?</\1>", " ", raw)
    paras = re.findall(r"(?is)<p[^>]*>(.*?)</p>", raw)
    text = "\n".join(" ".join(html.unescape(re.sub("<[^>]+>", " ", p)).split()) for p in paras)
    return "\n".join(l for l in text.splitlines() if len(l) > 40)[:limit]


# Gemini answers 503 "high demand" / 500 / 429 at busy times (the 7 Dec 12:16 AM IST batch died on 503 from
# gemini-3.5-flash after 5 tries without ever trying the other models). Busy errors are temporary: try each model a few
# times with growing waits, then the next model, then go round all models again after a longer pause (Claude, 2026-12-07).
BUSY = (429, 500, 502, 503, 504)
ROUNDS = int(os.environ.get("GEMINI_ROUNDS", "3"))   # passes over the model list before giving up (~10 min worst case)
SLEEP = float(os.environ.get("GEMINI_SLEEP", "1"))  # tests set 0 to skip the waits


def _wait(sec):
    time.sleep(sec * SLEEP)


def gemini(prompt, system=None, schema=None, tries=3, temperature=0.7, images=()):
    """generateContent with retries. A model this key can't use (404/403) is dropped for good; a busy model (503/429/500)
    gets `tries` attempts with backoff, then the next model is tried; after all models, wait and go round again."""
    if not KEY:
        raise RuntimeError("GEMINI_API_KEY is not set")
    parts = [{"text": prompt}]
    for i, b64 in enumerate(images):  # base64 JPEGs, numbered so the answer can point at them
        parts += [{"text": f"Picture {i}:"}, {"inlineData": {"mimeType": "image/jpeg", "data": b64}}]
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if schema:
        body["generationConfig"].update(responseMimeType="application/json", responseJsonSchema=schema)
    last = ""
    for rnd in range(ROUNDS):
        if not MODELS:
            break
        if rnd:
            print(f"All Gemini models busy; waiting before round {rnd + 1} of {ROUNDS}", flush=True)
            _wait(60 * rnd)
        for model in list(MODELS):
            for t in range(tries):
                req = urllib.request.Request(API.format(model), data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
                try:
                    with urllib.request.urlopen(req, timeout=180) as r:
                        data = json.load(r)
                    try:
                        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                    except (KeyError, IndexError):
                        last = f"Gemini ({model}) returned no text: " + json.dumps(data)[:300]
                        print(last, flush=True)
                        _wait(5); continue  # blocked/empty answer: ask again, then another model
                except urllib.error.HTTPError as e:
                    last = f"Gemini ({model}) error {e.code}: " + e.read().decode(errors="replace")[:300]
                    print(last, flush=True)
                    if e.code in (404, 403):
                        MODELS.remove(model)  # retired or not allowed for this key: never ask it again in this run
                        break
                    if e.code in BUSY:
                        if t < tries - 1:
                            _wait(10 * 2 ** t)  # 10 s, 20 s
                        continue
                    raise RuntimeError(last)
                except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                    last = f"Gemini ({model}) network error: {e}"
                    print(last, flush=True)
                    _wait(10)
            print("Gemini: trying the next model", flush=True)
    raise RuntimeError(last or "no Gemini model available")


SCORE_SCHEMA = {"type": "object", "properties": {"stories": {"type": "array", "items": {"type": "object", "properties": {
    "index": {"type": "integer", "description": "best headline for this story"},
    "also": {"type": "array", "items": {"type": "integer"}, "description": "other headlines about the SAME story"},
    "big_name": {"type": "integer", "description": "0-3: Apple, Google, OpenAI, Samsung, ISRO, Microsoft, Meta, Nvidia and similar = 3"},
    "india": {"type": "integer", "description": "0-3: India launch, price in rupees, Indian users affected"},
    "visual": {"type": "integer", "description": "0-2: something real to show, such as a product, app, rocket, car or place"},
    "share": {"type": "integer", "description": "0-3: would Indian readers send this to family or friends? 3 = a warning (scam, fraud, "
              "fake app, security flaw, data leak hitting Indians), money (price cut, deal, buy-or-wait, cheaper plan), a free tool "
              "or feature with steps, or a rule that changes daily life (UPI, SIM, telecom tariffs, government apps); "
              "0 = industry or business news few people forward"},
    "everyday": {"type": "boolean", "description": "true if it touches an ordinary Indian's phone or gadgets, the apps and AI tools they use, or "
                 "their money (UPI, banks, scams, bills, prices); false for company deals, funding, developer tools, foreign policy or a "
                 "local problem abroad"},
    "rumour": {"type": "boolean", "description": "true if it is a leak, rumour or unconfirmed report"},
    "why": {"type": "string"}},
    "required": ["index", "also", "big_name", "india", "visual", "share", "everyday", "rumour", "why"]}}}, "required": ["stories"]}


# Headline words that mean "not confirmed yet" (Gemini sometimes misses them). Leaks are allowed but labelled (Sagar, 2026-12-04).
RUMOUR_WORDS = re.compile(r"\b(leak(s|ed)?|rumou?r(s|ed)?|reportedly|seemingly|tipped|allegedly|unconfirmed|geekbench|renders?|"
                          r"spotted|sources say|could launch|may launch|expected to launch|set to launch)\b", re.I)


def shortlist(avoid, today, n=5, focus="", only=None, hours=24):
    """Framework step 2: score ~10 stories, keep the top n that pass the trust rule.
    focus: an extra instruction for the scorer; only: a regex a headline must match (used by the AI India 2027 series)."""
    items = headlines(hours=hours)
    if only is not None:
        items = [x for x in items if only.search(x["title"] + " " + x["summary"][:200])]
    if not items:
        raise RuntimeError("No fresh headlines from the news feeds")
    listing = "\n".join(f"{i}. [{x['source']}{', official' if x['official'] else ''}, {x['age_h']}h ago] {x['title']} | {x['summary'][:140]}"
                         for i, x in enumerate(items))
    got = json.loads(gemini(f"""Today is {today} (India time). You choose stories for @techindiadaily, an Instagram page that explains
global tech news for Indian readers (India price in rupees, India launch date, what it means for Indian users).
The page is new and grows when readers forward posts to friends, so favour stories people send on: warnings about scams
and security risks, money savers (price cuts, deals, buy or wait), free tools Indians can use today, and rule changes in daily life
(UPI, SIM, telecom, government apps). Big launches with the India price still count.
The page is about what touches a reader's phone, apps or money: phones and gadgets (India price, launch, leaks), AI people really use
(ChatGPT, Gemini, AI features on phones), WhatsApp, UPI and other everyday apps, scams and security. Mark every other story everyday=false.
When the headlines allow it, about half of the 10 stories are about phones and gadgets.
From the headlines below, find the 10 most interesting DIFFERENT stories. For each, list every other headline about the same story in "also",
and score it. Mark leaks, rumours and "reportedly" stories as rumour=true. Skip stories that repeat these already-covered ones:
{avoid or '(none yet)'}
{focus}
Headlines:
{listing}""", schema=SCORE_SCHEMA))["stories"]
    ranked, used, untrusted = [], set(), []
    for s in got:
        idx = [i for i in [s["index"]] + s.get("also", []) if 0 <= i < len(items)]
        if not idx or idx[0] in used:
            continue
        group = [items[i] for i in idx]
        leak = bool(s.get("rumour")) or any(RUMOUR_WORDS.search(g["title"]) for g in group)
        official = any(g["official"] for g in group)
        outlets = {g["source"] for g in group}
        if not official and len(outlets) < 2:  # trust rule: official source or 2+ trusted outlets
            untrusted.append(items[idx[0]]["title"])
            continue
        age = min(g["age_h"] for g in group if g["age_h"] is not None) if any(g["age_h"] is not None for g in group) else 24
        fresh = 2 if age <= 12 else 1
        raw = min(s["big_name"], 3) + min(s["india"], 3) + fresh + min(s["visual"], 2) + min(s.get("share", 0), 3)  # out of 13
        score = round(raw * 10 / 13)  # kept out of 10 for MIN_SCORE and the Telegram messages
        used.update(idx)
        ranked.append({"title": items[idx[0]]["title"], "score": score, "why": s.get("why", ""), "group": group, "leak": leak,
                       "everyday": s.get("everyday", True)})
    if only is None:  # phones, everyday AI and apps, money; the rest only on a day with nothing else (Sagar, 2026-12-29)
        off = [r["title"] for r in ranked if not r["everyday"]]
        ranked = [r for r in ranked if r["everyday"]] or ranked
        if off:
            print("not about phones, apps or money: " + "; ".join(t[:60] for t in off), flush=True)
    ranked.sort(key=lambda r: -r["score"])
    print(f"shortlist ({hours}h, {len(items)} headlines): {len(got)} scored, {len(ranked)} pass the trust rule"
          + (f"; single-source, dropped: {'; '.join(t[:60] for t in untrusted)}" if untrusted else ""), flush=True)
    return ranked[:n]


def notes_for(story):
    """Research notes from the story's articles (main + corroborating), with sources."""
    texts, links = [], []
    for g in story["group"][:4]:
        body = article_text(g["link"], limit=9000)
        if len(body) < 400 and len(g.get("feed_text", "")) > len(body):
            body = g["feed_text"][:9000]  # the page refused us or is built by JavaScript: use the article text from the feed
        if len(body) >= 400:
            texts.append(f"ARTICLE from {g['source']} ({g['title']}):\n{body}"); links.append(g["link"])
        else:
            print(f"article unreadable ({len(body)} chars) {g['source']}: {body[:120] if body.startswith('(') else g['link']}",
                  flush=True)
        if len(texts) == 3:
            break
    if not texts:
        return None, []
    notes = gemini(f"""Write research notes for an Instagram post from these articles. Give the story title, then 6-10 concrete facts with numbers
(who, what, how much, when). Then an "India angle" section: India price in rupees, India launch date, and what it means for Indian users,
ONLY if the articles say so; otherwise write "India price/launch: not announced". Only facts stated in the articles; mark company claims as
company figures, and mark every figure that comes from a leak, rumour, tipster or shop listing as (leak), never as a company figure.
Name the exact type of product the articles name (for a foldable phone: flip, book-style or wide). End with one "Source: <url>" line per article.

""" + "\n\n".join(texts) + "\n\nSources:\n" + "\n".join(links))
    return notes, links


REPEAT_SCHEMA = {"type": "object", "properties": {"repeats": {"type": "array", "items": {"type": "object", "properties": {
    "new": {"type": "integer"}, "posted": {"type": "integer"}}, "required": ["new", "posted"]}}}, "required": ["repeats"]}


def repeats(titles, covered):
    """Indexes of `titles` that retell a story in `covered`. The title check misses rewordings: WhatsApp interoperability
    ran on 25 and 26 Dec 2026 under two unrelated titles. If Gemini fails, nothing is dropped here (the title check in
    poll.check_draft still runs)."""
    if not titles or not covered:
        return set()
    try:
        got = json.loads(gemini("""Which NEW headlines are the same news event as an ALREADY POSTED one? The same event reported again,
reworded or from another angle counts. A real new step does not (a leak, then the official launch; a proposal, then the final rule),
and neither does different news about the same company or product line.

ALREADY POSTED:
""" + "\n".join(f"{i}. {t}" for i, t in enumerate(covered)) + "\n\nNEW:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(titles)),
                                schema=REPEAT_SCHEMA, temperature=0))["repeats"]
    except Exception as e:
        print(f"repeat check skipped: {str(e)[:200]}", flush=True)
        return set()
    out = set()
    for r in got:
        if 0 <= r["new"] < len(titles) and 0 <= r["posted"] < len(covered):
            out.add(r["new"])
            print(f"skipped repeat: {titles[r['new']]} (posted: {covered[r['posted']]})", flush=True)
    return out


def research_batch(avoid, today, n=5, used_links=(), covered=()):
    """Top n stories, best first: [{"title", "score", "why", "notes", "sources", "leak"}].
    Story 1 is a confirmed story when there is one; draft.choose_reels picks the reels.
    used_links: article URLs behind recent posts; a story built on one of them is a repeat and is skipped
    (Sagar, 2026-12-08: no repeated content; the title check alone missed re-worded headlines)."""
    out, used_links = [], {_norm_link(u) for u in used_links}

    def take(stories):
        same = repeats([st["title"] for st in stories], list(covered) + [x["title"] for x in out])
        stories = [st for i, st in enumerate(stories) if i not in same]
        for st in stories:
            if len(out) == n:
                return
            if any(_norm_link(g["link"]) in used_links for g in st["group"]):
                print(f"skipped repeat (same article as a recent post): {st['title']}", flush=True)
                continue
            used_links.update(_norm_link(g["link"]) for g in st["group"])
            notes, links = notes_for(st)
            if notes:
                if st["leak"]:
                    notes = LEAK_NOTE + notes
                out.append({"title": st["title"], "score": st["score"], "why": st["why"], "notes": notes, "sources": links,
                            "leak": st["leak"]})

    take(shortlist(avoid, today, n + 7))  # all ~10 scored stories, so a few unreadable sites can't sink the batch
    if len(out) < n:
        # Thin batch: the evening run skips the morning's stories and the trust rule drops single-source ones, so on
        # 10-12 Dec three of six batches came back with 1-2 stories and the 8-10 PM slots stayed empty. Look back
        # 36 h for the missing stories (same trust rule and MIN_SCORE) instead of leaving the slots empty (Claude, 2026-12-13).
        print(f"only {len(out)} of {n} stories from the last 24 h; looking back 36 h for more", flush=True)
        try:
            take(shortlist("\n".join(filter(None, [avoid] + [x["title"] for x in out])), today, n + 7, hours=36))
        except Exception as e:
            print(f"36 h top-up skipped: {e}", flush=True)
    if not out:
        raise RuntimeError("Could not read any of the shortlisted articles")
    confirmed = [x for x in out if not x["leak"]]
    if out[0]["leak"] and confirmed:
        out.remove(confirmed[0]); out.insert(0, confirmed[0])
    return out


# Weekly "AI India 2027" bulletin (Sagar, 2026-12-08: "a bulletin of AI India 2027 ... from the past 7 days", replacing the
# single daily AI post he tried first). Feeds only reach back 1-3 days, so every batch logs AI headlines in AI_LOG (8 days).
AI_WORDS = re.compile(r"\b(ai|a\.i\.|artificial intelligence|genai|generative|llms?|chatgpt|openai|gemini|claude|anthropic|"
                      r"copilot|deepseek|sarvam|krutrim|bharatgen|indiaai|nvidia|gpu|chatbot|agentic|agents?|machine learning|"
                      r"neural|robot(s|ics)?|data cent(er|re)s?)\b", re.I)
AI_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ai_news.json")


def collect_ai_news(keep_days=8):
    """Add the last 3 days' AI headlines to AI_LOG (kept 8 days). Called by every batch run."""
    try:
        log = json.load(open(AI_LOG))
    except (FileNotFoundError, ValueError):
        log = {}
    now = datetime.datetime.now(datetime.timezone.utc)
    for x in headlines(hours=72, limit=600):
        if AI_WORDS.search(x["title"] + " " + x["summary"][:200]):
            seen = (now - datetime.timedelta(hours=x["age_h"] or 0)).isoformat()
            log.setdefault(x["link"], {"title": x["title"], "source": x["source"], "official": x["official"],
                                       "summary": x["summary"][:200], "when": seen})
    cutoff = (now - datetime.timedelta(days=keep_days)).isoformat()
    log = {k: v for k, v in log.items() if v["when"] >= cutoff}
    with open(AI_LOG, "w") as f:
        json.dump(log, f, indent=1, ensure_ascii=False)
    print(f"AI news log: {len(log)} headlines")
    return log


AI_PICK_SCHEMA = {"type": "object", "properties": {"picks": {"type": "array", "items": {"type": "object", "properties": {
    "name": {"type": "string", "description": "the development in 3-8 words"},
    "index": {"type": "integer", "description": "headline that reports it best"}}, "required": ["name", "index"]}}},
    "required": ["picks"]}


def ai_bulletin(today, days=7, most=5):
    """Notes for the weekly "AI India 2027" bulletin: the week's biggest AI developments that matter for India.
    Returns (notes, links) or (None, []) when fewer than 3 articles could be read."""
    now = datetime.datetime.now(datetime.timezone.utc)
    since = (now - datetime.timedelta(days=days)).isoformat()
    log = collect_ai_news()
    items = sorted(({"link": k, **v, "age_h": round((now - datetime.datetime.fromisoformat(v["when"])).total_seconds() / 3600)}
                    for k, v in log.items() if v["when"] >= since), key=lambda x: x["when"])
    print(f"AI bulletin: {len(items)} AI headlines in {days} days")
    if len(items) < 3:
        return None, []
    listing = "\n".join(f"{i}. [{x['source']}{', official' if x.get('official') else ''}, {x['age_h']}h ago] {x['title']} | "
                        f"{x['summary'][:140]}" for i, x in enumerate(items[-150:]))
    items = items[-150:]
    picks = json.loads(gemini(f"""Today is {today} (India time). From these AI headlines of the last {days} days, pick the {most} most
important DIFFERENT AI developments for people in India heading into 2027 (list up to {most + 4}, best first, so a few
unreadable sites don't sink the bulletin). Favour, in this order: AI made in or for India (Indian AI
models and startups such as Sarvam, Krutrim, BharatGen; the IndiaAI Mission and government AI plans; AI data centres and GPUs in
India), AI coming to things Indians use daily (phones, UPI, banks, Aadhaar and government apps, schools, jobs, Indian languages), then
the biggest global AI launches that Indians can use. No leaks, rumours, stock or funding gossip, no opinion pieces. One entry per
development; give the index of the headline that reports it best (an official source or a well-known outlet).

Headlines:
{listing}""", schema=AI_PICK_SCHEMA))["picks"]
    texts, links, seen = [], [], set()
    spare = []
    for p in picks[:most + 4]:
        i = p.get("index", -1)
        if not 0 <= i < len(items) or items[i]["link"] in seen:
            continue
        seen.add(items[i]["link"])
        x = items[i]
        body = article_text(x["link"], limit=4000)
        if len(body) >= 400:
            texts.append(f"ARTICLE from {x['source']} about {p['name']} ({x['title']}):\n{body}")
            links.append(x["link"])
        else:
            print(f"AI bulletin: article unreadable ({len(body)} chars) {x['source']}: {x['link']}", flush=True)
            if len(x.get("summary", "")) >= 80:  # many sites block readers; the feed's own summary still states the facts
                spare.append((f"FEED SUMMARY from {x['source']} about {p['name']} ({x['title']}):\n{x['summary']}", x["link"]))
        if len(texts) == most:
            break
    for t, l in spare[:max(0, most - len(texts))]:
        texts.append(t); links.append(l)
    print(f"AI bulletin: {len(picks)} developments picked, {len(texts)} articles read")
    if len(texts) < 3:
        return None, []
    notes = gemini(f"""Write research notes for a weekly Instagram bulletin "AI India 2027: this week in AI" ({today}).
For each development in these articles, in order of importance for India: a one-line headline; the date it happened; 2-3 concrete
facts with numbers (who, what, how much, when); and "For India:" what it means for Indian users, students, workers or businesses,
ONLY if the article says so (India rollout, ₹ price, Indian languages, jobs, government plans), else "For India: not announced yet".
Only facts stated in the articles; mark company claims as company figures. End with one "Source: <url>" line per article.

""" + "\n\n".join(texts) + "\n\nSources:\n" + "\n".join(links))
    return "WEEKLY BULLETIN: AI India 2027, this week's AI developments for India.\n" + notes, links


def _norm_link(u):
    u = re.sub(r"[?#].*$", "", (u or "").strip().lower())
    return re.sub(r"^https?://(www\.)?|/+$", "", u)


LEAK_NOTE = ("LEAK: this story is a leak or unconfirmed report. Say clearly in the headline or first line that it is a leak, "
             "and never present the leaked details as confirmed.\n")


def research(avoid, today):
    """One story (used by /draft): the best of the shortlist."""
    b = research_batch(avoid, today, 1)[0]
    return b["notes"], b["sources"]


def write(system, prompt, schema):
    return json.loads(gemini(prompt, system=system, schema=schema))


# ---------- Weekly "phones launched in India this week" roundup (Sunday, growth plan 2026-12-05) ----------
PHONE_WORDS = re.compile(r"\b(phone|smartphone|iphone|galaxy|pixel|redmi|realme|poco|oneplus|vivo|iqoo|oppo|motorola|moto|"
                         r"nothing phone|cmf|infinix|tecno|lava|honor|xiaomi|samsung)\b", re.I)
LAUNCH_WORDS = re.compile(r"\b(launch(ed|es)?|price in india|price|goes on sale|sale|debuts?|unveil(ed|s)?)\b", re.I)

PICK_SCHEMA = {"type": "object", "properties": {"phones": {"type": "array", "items": {"type": "object", "properties": {
    "name": {"type": "string"}, "index": {"type": "integer", "description": "headline that reports its India launch or price"}},
    "required": ["name", "index"]}}}, "required": ["phones"]}


# Indian phone-launch sites, read only for the weekly roundup (they cover every India launch with its ₹ price).
PHONE_FEEDS = [
    ("Gadgets 360", "https://feeds.feedburner.com/gadgets360-latest", False),
    ("Smartprix", "https://www.smartprix.com/bytes/feed/", False),
    ("GSMArena", "https://www.gsmarena.com/rss-news-reviews.php3", False),
    ("Mint Tech", "https://www.livemint.com/rss/technology", False),
]
INDIAN_SITES = {"Gadgets 360", "Smartprix", "Mint Tech"}
# The feeds only reach back 1-3 days, so every batch run adds phone-launch headlines to this log and the Sunday post reads a week of it.
PHONE_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "phone_launches.json")


def _phone_items(items):
    return [x for x in items if PHONE_WORDS.search(x["title"]) and LAUNCH_WORDS.search(x["title"])
            and ("india" in (x["title"] + x["summary"]).lower() or x["source"] in INDIAN_SITES)]


def collect_phone_launches(keep_days=8):
    """Add the last 3 days' phone-launch headlines to PHONE_LOG (kept 8 days). Called by every batch run."""
    try:
        log = json.load(open(PHONE_LOG))
    except (FileNotFoundError, ValueError):
        log = {}
    now = datetime.datetime.now(datetime.timezone.utc)
    for x in _phone_items(headlines(hours=72, limit=600, feeds=PHONE_FEEDS)):
        seen = (now - datetime.timedelta(hours=x["age_h"] or 0)).isoformat()
        log.setdefault(x["link"], {"title": x["title"], "source": x["source"], "summary": x["summary"][:200], "when": seen})
    cutoff = (now - datetime.timedelta(days=keep_days)).isoformat()
    log = {k: v for k, v in log.items() if v["when"] >= cutoff}
    with open(PHONE_LOG, "w") as f:
        json.dump(log, f, indent=1, ensure_ascii=False)
    print(f"phone launch log: {len(log)} headlines")
    return log


def phone_roundup(today, days=7, most=6):
    """Notes for a 'new phones in India this week' post: phones LAUNCHED IN INDIA in the last week with their ₹ price,
    from the same news feeds. Returns (notes, links) or (None, []) when fewer than 3 such phones were found."""
    now = datetime.datetime.now(datetime.timezone.utc)
    since = (now - datetime.timedelta(days=days)).isoformat()
    log = collect_phone_launches()
    items = sorted(({"link": k, **v, "age_h": round((now - datetime.datetime.fromisoformat(v["when"])).total_seconds() / 3600)}
                    for k, v in log.items() if v["when"] >= since), key=lambda x: x["when"])
    print(f"phone roundup: {len(items)} phone-launch headlines in {days} days")
    if len(items) < 3:
        return None, []
    listing = "\n".join(f"{i}. [{x['source']}, {x['age_h']}h ago] {x['title']} | {x['summary'][:160]}" for i, x in enumerate(items[:80]))
    picks = json.loads(gemini(f"""Today is {today} (India time). From these headlines of the last {days} days, list the smartphones that
LAUNCHED IN INDIA in this period with an India price in rupees announced (not leaks, not global-only launches, not "expected" or
"upcoming" phones). One entry per phone model, at most {most}, cheapest first if the headlines show prices. Give the index of the
headline that best reports its India launch.

Headlines:
{listing}""", schema=PICK_SCHEMA))["phones"]
    texts, links, seen = [], [], set()
    for p in picks[:most]:
        i = p.get("index", -1)
        if not 0 <= i < len(items) or items[i]["link"] in seen:
            continue
        seen.add(items[i]["link"])
        body = article_text(items[i]["link"], limit=5000)
        if len(body) >= 400:
            texts.append(f"ARTICLE from {items[i]['source']} about {p['name']} ({items[i]['title']}):\n{body}")
            links.append(items[i]["link"])
    print(f"phone roundup: {len(picks)} phones picked, {len(texts)} articles read")
    if len(texts) < 3:
        return None, []
    notes = gemini(f"""Write research notes for a weekly Instagram post "New phones launched in India this week" ({today}).
For each phone in these articles that launched in India: name; India starting price in rupees (and other variants' prices);
first sale date and where (Amazon, Flipkart, offline); 2-3 key specs with numbers (processor, battery mAh, main camera MP,
display, charging W). Only facts stated in the articles; skip a phone whose India price the article doesn't give. List the phones
cheapest first. End with one "Source: <url>" line per article.

""" + "\n\n".join(texts) + "\n\nSources:\n" + "\n".join(links))
    return "WEEKLY ROUNDUP: new phones launched in India this week.\n" + notes, links
