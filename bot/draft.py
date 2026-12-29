"""Make Instagram drafts and send them to Telegram for approval (Daily Auto News Framework).

Usage:
  python bot/draft.py --batch              # batch (morning before noon IST, evening after): best stories -> 2 reels (1 in the evening)
  python bot/draft.py                      # one extra reel draft (the /draft command)
  python bot/draft.py --promote DRAFT_ID   # turn a single-image story into the reel (reel story was rejected)
  python bot/draft.py --edit DRAFT_ID "change request"
Env: GEMINI_API_KEY (free mode) or ANTHROPIC_API_KEY (Claude mode), TELEGRAM_BOT_TOKEN, (TELEGRAM_CHAT_ID optional), IMAGE_PROVIDER.
"""
import argparse, datetime, json, os, re, sys

sys.path.insert(0, os.path.dirname(__file__))
from common import (auto_mode, ROOT, MODEL, BATCHES, claude, load_state, save_state, owner, say, send_draft, render, fmt_slot,
                    batch_id, period_of, schedule_lines, reel_ranks, BATCH_SIZE, IMAGE_POSTS, REEL_POOL, MIN_SCORE, has_batch, batch_scheduled, in_batch_window, is_recap,
                    RECAP_SLOT, topic)

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
FALLBACK = dict(betas=["server-side-fallback-2026-07-01"], fallbacks="default")

SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "slug": {"type": "string", "description": "short lowercase-hyphen id, e.g. farmart-series-c"},
        "title": {"type": "string", "description": "one-line story title for the log"},
        "slides": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "cover": {"type": "boolean"},
                "theme": {"type": "string", "enum": ["space", "agri", "ai", "fintech", "ev", "default"]},
                "tag": {"type": "string"}, "big": {"type": "string"}, "mid": {"type": "string"},
                "small": {"type": "string"}, "foot": {"type": "string"}, "icon": {"type": "string"},
                "prompt": {"type": "string"},
                "search": {"type": "string", "description": "2-4 plain words for a stock photo search"},
            },
            "required": ["cover", "theme", "tag", "big", "mid", "small", "foot", "icon", "prompt", "search"],
            "additionalProperties": False}},
        "caption": {"type": "string"},
        "reel_hook": {"type": "string", "description": "on-screen hook for the first 2 seconds of the reel, 3-7 words, "
                      "that states the news as a fact: product or company name plus the most striking number, ₹ price or date; never a question"},
        "hook_options": {"type": "array", "items": {"type": "string"},
                         "description": "3 OTHER candidate hooks for the same story, each 3-7 words and a different angle "
                                        "(a number/₹ lead, the surprising consequence, what changes for Indians); same rules as reel_hook, never a question"},
        "scenes": {"type": "array", "description": "explainer reel of about 30 seconds told as a story in 3-4 chapters: 6-7 lines, each leads into the next and carries a fact", "items": {
            "type": "object",
            "properties": {"line": {"type": "string", "description": "spoken story line, 8-13 words, carries a fact and flows from the previous line"},
                           "kicker": {"type": "string", "description": "chapter label, 1-3 word ALL-CAPS (HOOK, THE NEWS, THE PRICE, WHAT'S NEXT, OUR TAKE); consecutive lines of one chapter share it"},
                           "fact": {"type": "string", "description": "this line's headline, 3-6 words, lead with the number/₹/date; a different one for every line"},
                           "detail": {"type": "string", "description": "small extra fact under the headline that the voice does NOT say, under 45 characters; the same for every line of a chapter"},
                           "card": {"type": "string", "description": "fact card shown on this line instead of the headline: 1-2 plain sentences, 80-150 characters, paraphrasing the source; empty string for most lines"},
                           "card_source": {"type": "string", "description": "publication or body behind the card, e.g. 'Livemint' or 'Telecom ministry'; empty when card is empty"},
                           "prompt": {"type": "string"},
                           "search": {"type": "string", "description": "2-4 plain words for a stock video search of the physical thing in THIS line"}},
            "required": ["line", "kicker", "fact", "detail", "card", "card_source", "prompt", "search"], "additionalProperties": False}},
        "yt_title": {"type": "string", "description": "YouTube title of 25-55 characters that starts with the exact product and feature name "
                     "people type into search, e.g. 'OPPO Reno 17 India price and launch date'; no emoji, hashtag or question"},
        "next_up": {"type": "string", "description": "reel end-card teaser under 40 characters: the story's next concrete date or "
                    "reveal Indians are waiting for (e.g. 'India price reveal: 10 Dec'); empty string if the notes have none"},
        "sources": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["slug", "title", "slides", "caption", "reel_hook", "hook_options", "scenes", "yt_title", "next_up", "sources"],
    "additionalProperties": False,
}

SINGLE_SCHEMA = {
    "type": "object",
    "properties": {
        "slug": {"type": "string"}, "title": {"type": "string"},
        "slide": SPEC_SCHEMA["properties"]["slides"]["items"],
        "caption": {"type": "string"},
        "sources": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["slug", "title", "slide", "caption", "sources"],
    "additionalProperties": False,
}

STYLE = """You write posts for the Instagram page @techindiadaily ("Techiee India Daily"): global tech news, explained for India. Every post gives the India angle when the notes have it: India price in ₹, India launch date, what it means for Indian users.

Format: ONE story per post, a 5-slide carousel (3-5 allowed):
1. cover (cover=true): big = the hook headline (under 45 characters), mid = a short punchy line with one emoji, small = "Swipe to see ...".
2-4. one fact per slide: big = a number or very short figure (under 8 characters, e.g. "₹79,900", "4.2M", "-45%"), mid = what the number means (under 40 characters), small = 1-2 short sentences of context (under 200 characters), foot = "Source: <publication>". One of them should be the India angle (price, launch date or impact) when the notes have it.
5. cover=true closing slide: big = a question to the reader, mid = "Yes or no? Comment below 👇" style line, small = "Follow @techindiadaily for India's tech news, simplified.", foot = "Save this post 🔖".
tag = short ALL-CAPS label ("THE LAUNCH", "INDIA PRICE", "WHY IT MATTERS"). icon = "" or one emoji. prompt = a vivid photo-style image prompt for the background (no text in the image). theme = closest of space|agri|ai|fintech|ev|default, same for all slides.
Caption: 2-3 short lines (first line = headline with searchable keywords such as company, product, "India", "price", plus one emoji), then "Source: <publication names>", then a question to get comments, then one line asking readers to send it to the person who needs it, naming who (e.g. "Send this to a friend who pays with UPI every day 📲"; never generic like "share this post"), then a Follow line with the same reason as the reel's last line (e.g. "Follow @techindiadaily, we'll post the India price on launch day 🔔"; if the story has no next step: "Follow @techindiadaily so you never miss the India price and launch date 🔔"), then one line of 3-4 specific topic hashtags: company, product or topic people search for (e.g. #iPhone17 #Apple #Smartphones); the bot adds #TechNews and #TechNewsIndia itself (Instagram allows at most 5).
Reel (reel_hook + scenes): a faceless explainer of about 30 seconds (27-33 s; viewers leave longer reels early) told as a STORY in 3-4 chapters, read aloud by a calm Indian-English news presenter (style: a "tech news in 60 seconds" explainer). Not a list of bullet points: the narration flows like a friend telling you what happened, each line leading into the next ("But first...", "So...", "Then...", "Here's the catch...", "That's why..."). Yet it must be packed with information: by the end the viewer has learned 4-5 concrete facts (numbers, ₹, dates, names, places), never one idea stretched out. Keep only the facts that matter most to Indian viewers.
- reel_hook: the headline of the first chapter, on screen from frame 1 (3-7 words). State the news as a fact, never as a question: name the product or company and give the most striking number, ₹ price or date (style examples from other stories, never copy them: "iPhone price cut by ₹10,000", "1 crore users. 1 bad update."). Viewers leave after 3 seconds, so the hook itself must tell them something. Unconfirmed news keeps its doubt as a statement ("may cost ₹50,000", "leaked: 4 new iPhones"). No vague hooks like "Big news!" or "X moves closer".
- hook_options: 3 more candidate hooks for the same story, each a different angle (lead with the number/₹, the surprising consequence, what changes for Indians), same rules, never a question. The bot scores all four and puts the strongest on screen, so make each one usable on its own and true to the notes (a leak must still read as a leak).
- scenes: 6-7 lines, 65-75 spoken words in total (more will not fit in 30 seconds); each line is one short spoken sentence of 8-13 words. Group them into 3-4 chapters with kicker = chapter label, 1-2 lines each:
  1. HOOK: viewers decide to stay or swipe in under 2 seconds, so the FIRST spoken line (under 12 words) states the most surprising number, ₹ amount or consequence for Indians as a fact; never open with a question or with a plain background sentence like "Huawei is taking its phone global" or "X just revealed details". The next line sets up the story (what happened, who, when) and opens a loop: it promises a payoff later ("...but there's a catch", "and the India price is the surprise"), and that answer only comes in the middle chapter, so viewers stay to hear it.
     The first scene's search must show the story's subject itself (e.g. "foldable smartphone", "rocket launch", "person paying smartphone"), never a building, hall, room, desk, keyboard or someone typing.
  2-3. One or two middle chapters, labelled by what they explain (e.g. THE CONDITION, THE PRICE, THE SPECS, THE DEAL): the key details and numbers as a chain of cause and effect, including the India angle: India price in ₹ / launch date / what changes for Indian users (say "not announced yet" only once if unknown).
     Put the next step or date in the last middle line if the notes have one (no separate WHAT'S NEXT chapter).
  Last chapter, OUR TAKE: one line with an honest opinion on what it means for Indians ending in a short question to the viewer, then the last line is the follow line: it starts "Follow Techiee India Daily" and gives a concrete reason tied to THIS story's next step from the notes, under 16 words (e.g. "Follow Techiee India Daily, we'll post the India price on launch day." or "Follow Techiee India Daily to know the day it reaches India."). Viewers follow for a payoff they still want, not for "daily news". Only if the story has no next step: "Follow Techiee India Daily for tomorrow's big tech story."
  yt_title: the title on YouTube, where most viewers find the page by searching. Start with the exact product and feature name people type, then what the video answers, 25-55 characters ("Android Auto Cielo update: what's new", "OPPO Reno 17 India price and launch date"). No emoji, hashtag, question or clickbait, and only what the notes support; a leaked story has "leak" or "leaked" in it.
  next_up: the same next step as an on-screen teaser for the end card, under 40 characters, digits and ₹ ("India price reveal: 10 Dec", "Sale starts 12 Dec", "India launch date: soon"); a coming event, never a status like "pending"; "" if the notes have no next step.
  No filler that adds no fact ("Let's find out", "Stay tuned"), no repeating.
  Flow example (an INVENTED story, only to show how lines connect; never reuse its facts): "Apple just cut iPhone prices in India this morning." / "But why now? The answer is in Chennai." / "Apple now builds the iPhone there, skipping a 20 percent import tax." / "So the base model drops to 69,900 rupees." / "Here's the catch: only the 128 GB version is cheaper." ...
  Bad (bullet style, don't do this): "SpaceX showed compliance to officials." / "It accepted all DoT conditions." / "Hundreds of antennas are installed." (each line stands alone, no story).
- On-screen text, read in 2 seconds: kicker = chapter label (ALL-CAPS, 1-3 words; same value on every line of that chapter; first chapter HOOK, last OUR TAKE); fact = this line's own headline of 3-6 short words, sentence case, leading with the number/₹/date in digits ("₹8,600 a month", "Launch date: not yet", "Your data stays in India"), telling that line's key fact and different on every line; the first line's fact = reel_hook, the OUR TAKE lines' fact = the question; detail = a short line under 45 characters with an EXTRA fact the voice does NOT say (same on every line of the chapter; empty for OUR TAKE).
- Fact cards: on 1-2 lines (never the first or last line, never two in a row), card = 1-2 plain sentences (80-150 characters) stating the key fact behind that line, written like a quote from the source but in your own words, and card_source = the publication or body it comes from ("Livemint", "Telecom ministry", "Company statement"). All other lines: card = "" and card_source = "". Never put emojis in on-screen text.
- Say numbers the way people speak ("79,900 rupees", "35 million dollars, that's about 325 crore rupees"); on-screen text uses digits and ₹. No emojis, hashtags or URLs in lines or on-screen text.
- Photo prompts (prompt): real people, places, products or objects (Indian context when relevant); never money, documents, screens with text, signs or charts, because image models garble text. Describe wide or medium shots of a whole scene with lots of detail (people with Indian features in Indian places when relevant); never close-ups, bokeh, blur, night or shallow depth of field.
Stock search (search, on every scene and slide): 2-4 plain English words naming the PHYSICAL thing to show for that line (the object, place or action, e.g. "satellite dish roof", "server room", "rocket launch"), never abstract words like "security", "news", "compliance" or "future", which return random footage, and never "keyboard", "typing" or "office desk" unless the story is about one. Each scene's search must match THAT scene and the story's topic (a phone story shows phones, a space story shows rockets and satellites, a payments story shows people paying in shops), prefer bright daytime scenes, and vary the searches across scenes; generic, with no brand, product or person names (illustrations only, never copy them: "person paying smartphone", "rocket launch", "electric car charging"). Avoid the plain "person holding smartphone" type of search unless the line is about holding a phone: name what is special in THIS story (e.g. "foldable phone unfolding", "tablet stylus drawing", "stock market chart screen").
Tone: human, conversational, Indian-English friendly. Use ONLY facts from the research notes; mark company claims as company figures. Never invent numbers, prices or dates; if the India price or launch date is not in the notes, don't guess it."""

SINGLE_STYLE = """You write single-image posts for the Instagram page @techindiadaily ("Techiee India Daily"): global tech news, explained for India.
One 1080x1350 image (slide) with: cover=true, tag = short ALL-CAPS topic label ("AI", "SMARTPHONES", "SPACE"), big = the headline (UNDER 8 words), mid = "" , small = 2-3 key facts, each on its own line starting with "• " (each under 45 characters; include the India price/launch/impact if the notes have it), foot = "Source: <publication>", icon = "" or one emoji, theme = closest of space|agri|ai|fintech|ev|default, prompt = a photo prompt for the background (wide or medium shot, sharp, daylight, no text, no money, no screens with text), search = 2-4 plain words for a matching stock photo, generic, no brand or person names (e.g. "smartphone in hand", "rocket launch").
Caption: 2-3 short lines (first line = headline with searchable keywords and one emoji), then "Source: <publication names>", then a question to get comments, then one line asking readers to send it to the person who needs it, naming who (e.g. "Send this to a friend who pays with UPI every day 📲"; never generic like "share this post"), then "Follow @techindiadaily so you never miss the India price and launch date 🔔", then one line of 3-4 specific topic hashtags: company, product or topic people search for (e.g. #iPhone17 #Apple #Smartphones); the bot adds #TechNews and #TechNewsIndia itself (Instagram allows at most 5).
Use ONLY facts from the research notes. Never invent numbers, prices or dates. If the notes start with "LEAK:", the headline must say it is a leak (e.g. "Xiaomi 18 leaks on Geekbench") and the facts must read as leaked or reported, not confirmed."""


# Image posts (stories 2-3). Sagar asked for more complete information in them (2026-12-05):
#   "slides3" = 3-slide mini carousel (cover, the details, what it means for India)   <- default
#   "dense"   = one image with a headline and 5-6 facts
#   "short"   = one image with a headline and 3 short facts (the first version)
SINGLE_FORMAT = os.environ.get("SINGLE_FORMAT", "slides3")

SINGLE3_SCHEMA = {
    "type": "object",
    "properties": {
        "slug": {"type": "string"}, "title": {"type": "string"},
        "slides": {"type": "array", "description": "3 or 4 slides: cover, details, (only for detail-rich stories) more details, India last", "items": SPEC_SCHEMA["properties"]["slides"]["items"]},
        "caption": {"type": "string"},
        "sources": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["slug", "title", "slides", "caption", "sources"],
    "additionalProperties": False,
}

_COMMON_SINGLE = """Caption: first line = the headline with searchable keywords (company, product, "India", "price") and one emoji; then 2-3 short lines with EXTRA facts that are not on the slides (numbers, names, dates, ₹; Instagram search reads captions); then "Source: <publication names>", then a question to get comments, then one line asking readers to send it to the person who needs it, naming who (e.g. "Send this to a friend who pays with UPI every day 📲"; never generic like "share this post"), then "Follow @techindiadaily so you never miss the India price and launch date 🔔", then one line of 3-4 specific topic hashtags: company, product or topic people search for (e.g. #iPhone17 #Apple #Smartphones); the bot adds #TechNews and #TechNewsIndia itself (Instagram allows at most 5).
Use ONLY facts from the research notes. Never invent numbers, prices or dates; if the India price or launch date is not in the notes, say it is not announced yet. If the notes start with "LEAK:", the headline must say it is a leak (e.g. "Xiaomi 18 leaks on Geekbench") and the facts must read as leaked or reported, not confirmed."""

SINGLE3_STYLE = """You write image posts (a mini carousel of 3 or 4 slides) for the Instagram page @techindiadaily ("Techiee India Daily"): global tech news, explained for India. The reader must get the COMPLETE story from the slides: what it is, the key details with numbers, and what it means for India. More information is good, but every slide must be readable in 3 seconds: never more than 5 bullets on a slide; when the notes have more facts than fit, add the optional extra slide instead of cramming.
Use 3 slides normally. Use 4 slides only when the notes have at least 10 concrete facts (numbers, specs, dates, names, ₹), so the extra slide is full of new facts; then the order is cover, details, more details, India.
All slides: cover=true, mid may be "", foot = "Source: <publication names>", theme = closest of space|agri|ai|fintech|ev|default (same on all slides). Bullet lines start with "• ", one per line, each UNDER 48 characters, each a concrete fact (numbers, specs, dates, names), no filler.
Slide 1 (cover): tag = short ALL-CAPS topic ("AI", "SMARTPHONES", "SPACE"), big = the headline (under 45 characters, the news itself, e.g. "Google's new AI makes games for you"), mid = one short line with the key hook and one emoji (under 35 characters), small = a teaser "Swipe for ..." (under 50 characters), icon = "" or one emoji, prompt = a photo prompt for the background (wide or medium shot, sharp, daylight, no text, no money, no screens with text), search = 2-4 plain words for a matching stock photo, generic, no brand or person names.
Slide 2 (details): tag = "WHAT'S NEW", "HOW IT WORKS", "THE SPECS" or "THE DETAILS" (whichever fits), big = a punchy summary under 30 characters (e.g. "Type it. Sketch it. Play it."), mid = "", small = 4-5 bullet facts: who, what, how, key numbers or specs, when. icon = "", prompt = "", search = "".
Every bullet must carry something the reader didn't know: a number, a name, a spec, a date or a ₹ amount. Never use empty words like "major", "significant", "innovative", "game-changer" or "revolutionary". No bullet repeats the headline.
Optional extra slide (only with 4 slides, before India): tag = "KEY NUMBERS", "MORE DETAILS", "WHAT'S NEXT" or "THE RIVALS" (whichever fits), big = a punchy summary under 30 characters, mid = "", small = 3-5 bullet facts that are NOT on slide 2. icon = "", prompt = "", search = "".
Last slide (India): tag = "FOR INDIA" (or "WHY IT MATTERS" when the notes have no India detail), big = the India price, launch date or impact in under 30 characters (e.g. "Free till 14 December", "₹79,999 from 10 Dec"), mid = a short question to readers ending with 👇 (under 40 characters), small = 3-4 bullet facts: India price in ₹, launch/sale date, availability, what changes for Indian users. icon = "", prompt = "", search = "".
""" + _COMMON_SINGLE

DENSE_STYLE = SINGLE_STYLE.replace(
    "big = the headline (UNDER 8 words), mid = \"\" , small = 2-3 key facts, each on its own line starting with \"• \" (each under 45 characters;",
    "big = the headline (under 40 characters), mid = \"\" , small = 5-6 key facts (who, what, how, numbers, when, India), each on its own line starting with \"• \" (each under 50 characters;")


def shape_single(post):
    """Fixed layout for image posts: 3-4 slide posts get a photo on the cover only (text slides stay clean)."""
    if post.get("slides"):
        post["slides"] = post["slides"][:4]
        for i, s in enumerate(post["slides"]):
            s["cover"] = True
            if i:
                s.update(icon="", prompt="", search="", image="none.png")
    elif post.get("slide") and SINGLE_FORMAT == "dense":
        post["slide"]["dense"] = True
    return post


def ask_claude(**kw):
    """Streaming call with server-side refusal fallback; resumes pause_turn for server tools."""
    c = claude()
    msgs = kw.pop("messages")
    for _ in range(6):
        with c.beta.messages.stream(model=MODEL, messages=msgs, **FALLBACK, **kw) as s:
            m = s.get_final_message()
        if m.stop_reason == "pause_turn":
            msgs = msgs + [{"role": "assistant", "content": m.content}]
            continue
        if m.stop_reason == "refusal":
            sys.exit("Claude declined this request.")
        return m
    return m


def text_of(m):
    return "".join(b.text for b in m.content if getattr(b, "type", "") == "text")


def recent_titles(state):
    titles = [d.get("title", "") for d in state["drafts"].values()][-40:]
    log = os.path.join(ROOT, "posted.log")
    if os.path.exists(log):
        titles += [l.strip() for l in open(log)][-40:]
    return "\n".join(t for t in titles if t)


USE_CLAUDE = bool(os.environ.get("ANTHROPIC_API_KEY"))  # otherwise free: RSS feeds + Gemini free tier


def strip_ap(x):
    if isinstance(x, dict):
        return {k: strip_ap(v) for k, v in x.items() if k != "additionalProperties"}
    if isinstance(x, list):
        return [strip_ap(v) for v in x]
    return x


BATCH_SCHEMA = {"type": "object", "properties": {"stories": {"type": "array", "items": {"type": "object", "properties": {
    "title": {"type": "string"}, "score": {"type": "integer"}, "why": {"type": "string"},
    "notes": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}}},
    "required": ["title", "score", "why", "notes", "sources"], "additionalProperties": False}}},
    "required": ["stories"], "additionalProperties": False}


def recent_links(days=7):
    """Article URLs behind the drafts of the last `days` days (their sources.txt), so the same article is never reused."""
    root, out = os.path.join(ROOT, "drafts"), []
    cut = (datetime.datetime.now(IST) - datetime.timedelta(days=days)).date().isoformat()
    for x in (os.listdir(root) if os.path.isdir(root) else []):
        f = os.path.join(root, x, "sources.txt")
        if x[:10] >= cut and os.path.exists(f):
            out += re.findall(r"https?://\S+", open(f).read())
    return out


def recent_covered(state, days=10):
    """Titles of the stories posted or queued in the last `days` days, for the reworded-repeat check."""
    cut = (datetime.datetime.now(IST) - datetime.timedelta(days=days)).isoformat()
    return [v["title"] for v in state["drafts"].values()
            if v.get("title") and v.get("created", "") >= cut and not v.get("series") and v.get("kind") != "recap"
            and v.get("status") in ("pending", "approved", "published")]


def research_batch(avoid, n=5, covered=()):
    """Framework steps 1-2: collect last-24h news, score, keep the top n (best first)."""
    today = datetime.datetime.now(IST).strftime("%d %B %Y")
    if not USE_CLAUDE:
        import free_llm
        return free_llm.research_batch(avoid, today, n, used_links=recent_links(), covered=covered)
    m = ask_claude(
        max_tokens=32000, output_config={"effort": "medium", "format": {"type": "json_schema", "schema": BATCH_SCHEMA}},
        tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 15,
                "user_location": {"type": "approximate", "country": "IN", "timezone": "Asia/Kolkata"}}],
        messages=[{"role": "user", "content": f"""Today is {today} (India time). You are the ideation agent for @techindiadaily, an Instagram page that explains global tech news for India.
1. Collect: search for technology news from the last 24 hours (official newsrooms such as Apple, Google, OpenAI, Samsung, ISRO, plus established tech outlets; Indian tech sites for India prices and launch dates).
   Trust rule: keep a story only if it has an official source or at least 2 trusted outlets. Drop rumours, leaks and single-source claims.
2. Score about 10 different stories: big name (0-3), India impact: India launch, price in rupees, Indian users affected (0-3), freshness: broke in the last 12 hours (0-2), visual: something real to show, such as a product, app, rocket, car or place (0-2), share: would Indian readers send it to family or friends (0-3; 3 = a scam or security warning, a money saver such as a price cut or deal, a free tool with steps, or a rule change in daily life like UPI, SIM or telecom). Give the total scaled to 10 (total x 10 / 13, rounded). The page is new and grows when people forward posts, so favour stories people send on.
3. Return the top {n}, best first. Skip anything that repeats these already-covered stories:
{avoid or '(none yet)'}
For each: title, score, why (one line), notes = 6-10 concrete facts with numbers plus an "India angle" line (India price/launch/impact, or "not announced"), and the source URLs."""}])
    return json.loads(text_of(m))["stories"][:n]


def recent_reels_note(n=8):
    """What the last n reels already said and showed, so the writer doesn't repeat it. Sagar (2026-12-08): "Don't use the
    same content again and again for creating reels". Reels kept opening the same way and searching the same stock words
    ("person holding smartphone"), so different stories looked and sounded alike."""
    root = os.path.join(ROOT, "drafts")
    try:
        dirs = sorted(x for x in os.listdir(root) if os.path.exists(os.path.join(root, x, "narration.txt")))[-n:]
    except OSError:
        return ""
    opens, hooks, searches = [], [], []
    for x in dirs:
        try:
            first = re.split(r"(?<=[.?!])\s", open(os.path.join(root, x, "narration.txt")).read().strip(), 1)[0]
            opens.append(first[:120])
            if os.path.exists(os.path.join(root, x, "hook.txt")):
                hooks.append(open(os.path.join(root, x, "hook.txt")).read().strip()[:60])
            if os.path.exists(os.path.join(root, x, "scenes.json")):
                searches += [sc.get("search", "").strip().lower() for sc in json.load(open(os.path.join(root, x, "scenes.json")))]
        except (OSError, ValueError):
            continue
    if not opens:
        return ""
    common = sorted({q for q in searches if q and searches.count(q) >= 2})
    return ("\nRecent reels on the page (never reuse their wording, structure or opening style; viewers notice repeats):\n"
            + "\n".join(f"- opened: \"{o}\"" for o in opens)
            + ("\n- on-screen hooks used: " + "; ".join(f'"{h}"' for h in hooks if h) if hooks else "")
            + ("\nStock searches used again and again lately (pick other, more specific footage for this story): "
               + ", ".join(common[:15]) if common else "")
            + "\nOpen with a different kind of hook than the recent ones (vary between a ₹/number lead, a "
              "consequence for Indians, a surprising contrast; never a question) and use searches that show THIS story's own subject.\n")


def write(notes, extra="", single=False):
    if single:
        prompt = f"""Research notes for this post:
{notes}
{extra}
Write the image post as JSON. Put every source URL from the notes in "sources"."""
        system, schema = {"slides3": (SINGLE3_STYLE, SINGLE3_SCHEMA), "dense": (DENSE_STYLE, SINGLE_SCHEMA)}.get(
            SINGLE_FORMAT, (SINGLE_STYLE, SINGLE_SCHEMA))
    else:
        ex_spec = open(os.path.join(os.path.dirname(__file__), "example_spec.json")).read()
        ex_cap = open(os.path.join(os.path.dirname(__file__), "example_caption.txt")).read()
        prompt = f"""Example post (style reference only):
SPEC: {ex_spec}
CAPTION: {ex_cap}

Research notes for today's post:
{notes}
{extra}{recent_reels_note()}
Write the post as JSON. Put every source URL from the notes in "sources"."""
        system, schema = STYLE, SPEC_SCHEMA
    if not USE_CLAUDE:
        import free_llm
        post = free_llm.write(system, prompt, strip_ap(schema))
    else:
        m = ask_claude(
            max_tokens=16000, output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            system=system, messages=[{"role": "user", "content": prompt}])
        post = json.loads(text_of(m))
    post = shape_single(post) if single else post
    import textclean
    textclean.clean_post(post)  # strip AI tells (em dashes, stock phrases, hidden characters); never fails
    import proofread
    proofread.check(post)  # spelling/grammar fixes that never touch numbers, ₹, hashtags or emojis (Sagar, 2026-12-09)
    return post


def save(post, d):
    os.makedirs(d, exist_ok=True)
    spec = {"handle": "@techindiadaily", "slides": []}
    slides = post["slides"] if "slides" in post else [dict(post["slide"], cover=True)]
    for s in slides[:5]:
        spec["slides"].append({k: v for k, v in s.items() if v not in ("", None) or k == "cover"})
    json.dump(spec, open(os.path.join(d, "spec.json"), "w"), indent=1, ensure_ascii=False)
    caption = post["caption"].strip()
    try:
        import hashtags
        caption = hashtags.instagram(caption)  # 3 topic tags + #TechNews #TechNewsIndia (Instagram's max is 5)
    except Exception as e:  # never block a draft over hashtags
        print(f"hashtags skipped: {e}")
    open(os.path.join(d, "caption.txt"), "w").write(caption + "\n")
    if "scenes" in post:
        scenes = [s for s in post["scenes"] if s.get("line", "").strip()]
        json.dump(scenes, open(os.path.join(d, "scenes.json"), "w"), indent=1, ensure_ascii=False)
        open(os.path.join(d, "narration.txt"), "w").write(" ".join(s["line"] for s in scenes) + "\n")
        if (post.get("yt_title") or "").strip():
            open(os.path.join(d, "yt_title.txt"), "w").write(" ".join(post["yt_title"].split()) + "\n")
    open(os.path.join(d, "sources.txt"), "w").write("\n".join(post["sources"]) + "\n")
    open(os.path.join(d, "notes.md"), "w").write(post.get("_notes", ""))


def label_leak(d):
    """Leaked / unconfirmed stories are allowed but labelled (Sagar, 2026-12-04): red LEAKED tag and a
    "NOT CONFIRMED" badge on the image(s), and a LEAK line at the top of the caption."""
    p = os.path.join(d, "spec.json")
    spec = json.load(open(p))
    for i, s in enumerate(spec["slides"]):
        s["theme"], s["leak"] = "leak", True
        tag = s.get("tag", "")
        if i == 0 and "LEAK" not in tag.upper():
            s["tag"] = ("LEAKED · " + tag)[:24].rstrip(" ·") if tag else "LEAKED"
    json.dump(spec, open(p, "w"), indent=1, ensure_ascii=False)
    c = os.path.join(d, "caption.txt")
    cap = open(c).read().strip()
    if not cap.startswith("🚨 LEAK"):
        first, _, rest = cap.partition("\n")
        first = re.sub(r"^\W*leak(ed)?\s*:\s*", "", first, flags=re.I)  # the writer often adds its own: "LEAK: LEAK: ..."
        cap = f"🚨 LEAK: {first}\n⚠️ Not officially confirmed yet.\n{rest}"
    open(c, "w").write(cap.strip() + "\n")


def reel_hook(post):
    """On-screen hook for the reel's first 2 seconds: the best-scoring of reel_hook + hook_options
    (bot/hookscore.py), else the written reel_hook, else the cover headline."""
    hook = (post.get("reel_hook") or "").strip() or post["slides"][0].get("big", "")
    post["_hook_note"] = ""
    try:
        import hookscore
        options = [hook] + [h for h in (post.get("hook_options") or []) if isinstance(h, str)]
        # a longer hook would be cut off in mid-sentence ("... rupees starts Nothing's", 28 Dec 2026)
        options = [h for h in options if len(h.split()) <= 8] or options
        best, best_score, ranked = hookscore.pick(options)
        if best:
            if len(ranked) > 1:
                post["_hook_note"] = f"🪝 Reel hook: best of {len(ranked)}, score {best_score:.0f}/100"
                print("hooks:", "; ".join(f"{s:.0f} {h}" for s, h in ranked))
            hook = best
    except Exception as e:  # scorer trouble never blocks a draft
        print(f"hook scoring skipped: {e}")
    return " ".join(hook.split()[:8])


def write_hook(post, d):
    open(os.path.join(d, "hook.txt"), "w").write(reel_hook(post) + "\n")
    # End-card teaser naming the story's next step (open loop that a follow closes; Sagar, 2026-12-09)
    nxt = os.path.join(d, "next.txt")
    if (post.get("next_up") or "").strip():
        open(nxt, "w").write(" ".join(post["next_up"].split())[:48] + "\n")
    elif os.path.exists(nxt):
        os.remove(nxt)
    note = os.path.join(d, "hook_note.txt")
    if post.get("_hook_note"):
        open(note, "w").write(post["_hook_note"] + "\n")
    elif os.path.exists(note):
        os.remove(note)


def clean(d):
    import shutil
    shutil.rmtree(os.path.join(d, "short"), ignore_errors=True)
    for f in os.listdir(d):
        if f.startswith(("slide-", "bg-", "reel", "cover.")) or f in ("scenes.json", "narration.txt", "hook.txt", "hook_note.txt", "next.txt", "yt_title.txt"):
            os.remove(os.path.join(d, f))


# The 12:30 PM reel is a short one (Sagar said yes, 2026-12-27): people watched 3.4 s of ~32 s reels. A test against the 9 AM and
# 6 PM reels, to compare around 4 Jan 2027. An empty dict makes every reel ~30 s again.
SHORT_RANKS = {"am": (2,)}
SHORT_EXTRA = """
This reel is a SHORT one: 15-20 seconds. These rules replace the reel length, line count, chapters and last line above.
- scenes: exactly 5 lines, 34-40 spoken words in total, one short sentence each (6-9 words). Only the facts a viewer would repeat
  to a friend; leave the rest for the caption.
  1. kicker HOOK: says reel_hook out loud, with the same number, ₹ price or date.
  2-3. kicker = what they explain: the two facts that matter most, one per line.
  4. kicker FOR INDIA: what changes, or stays the same, for ordinary people in India, from the notes ("Paying by UPI stays free for
     you"). Only a story about a product on sale talks about its India price or launch date.
  5. kicker SEND THIS: starts "Send this to" and names who needs this news, in under 11 words ("Send this to someone who pays with
     UPI daily."). fact = the same in 3-6 words ("Send to a UPI user"). No follow line and no question.
- Everyday words a school student knows; say what a term means instead of using it ("the fee shops pay on UPI", never "the MDR
  framework").
- card and card_source = "" on every line except card_source on line 2 (the publication). hook_options = [].
"""


def is_short(batch, rank, kind="main", series=None):
    return kind == "main" and not series and rank in SHORT_RANKS.get(period_of(batch), ())


def mark_short(d, short):
    """format.txt tells pipeline/make_story.py which length to make."""
    f = os.path.join(d, "format.txt")
    if short:
        open(f, "w").write("short\n")
    elif os.path.exists(f):
        os.remove(f)


def check_facts(post, notes):
    """First of the two fact checks (bot/factcheck.py): correct wrong text before the post is rendered. The second runs
    right before publishing (poll.facts_hold). Returns what to remember in state.json."""
    import factcheck
    try:
        wrong = factcheck.fix(post, factcheck.sources(notes, post.get("sources") or ()))
    except factcheck.Unavailable as e:
        print(f"{e}; the check before publishing runs twice instead", flush=True)
        return {"facts": "unchecked"}
    import textclean
    textclean.clean_post(post)  # a corrected line gets the same clean-up as a written one
    return {"facts": "wrong", "facts_wrong": wrong[:3]} if wrong else {"facts": "ok"}


def make_post(state, notes, kind, rank, batch, extra="", leak=False, series=None):
    """Write + render one post. kind: main (reel; its slides are no longer posted as a carousel), single (image post) or recap (weekly recap reel)."""
    short = is_short(batch, rank, kind, series)
    post = write(notes, extra + (SHORT_EXTRA if short else ""), single=(kind == "single"))
    if short:
        post["hook_options"] = []  # line 1 says reel_hook, so another hook would have to be read out on top
    post["_notes"] = notes
    facts = check_facts(post, notes)
    slug = re.sub(r"[^a-z0-9]+", "-", post["slug"].lower()).strip("-")[:40] or "post"
    draft_id = f"{batch}-{rank}-{slug}"
    while draft_id in state["drafts"]:
        draft_id += "x"
    d = os.path.join(ROOT, "drafts", draft_id)
    save(post, d)
    if leak:
        label_leak(d)
    if kind != "single":
        write_hook(post, d)
    mark_short(d, short)
    render(d, reel=(kind != "single"))
    state["drafts"][draft_id] = {"status": "pending", "title": post["title"], "kind": kind, "rank": rank,
                                 "batch": batch, "created": datetime.datetime.now(IST).isoformat(), "leak": bool(leak), **facts}
    if short:
        state["drafts"][draft_id]["short"] = True
    if series:  # a weekly series post (AI India 2027): never handed to another story, never blocked as a repeat of its twin
        state["drafts"][draft_id]["series"] = series
    save_state(state)
    return draft_id


# Weekly "AI India 2027" bulletin (Sagar, 2026-12-08: a 7-day bulletin, not a single AI story a day): Saturday's morning
# batch, last image slot (5 PM). Sunday already has the phone round-up and the recap reel. Other days are normal stories.
AI2027_DAY = 5  # Saturday (Monday = 0); None switches the bulletin off
AI2027_REEL_RANK, AI2027_CAROUSEL_RANK = 4, 5  # reel at 5 PM (rank 4's slot), carousel at 4 PM (common.BATCHES am slot 5)
AI2027_EXTRA = """
This is the weekly series post "AI India 2027: this week in AI" (the week's AI developments and what India gets as 2027 begins).
Use 4 slides (3 if the notes have only 3 developments). Cover: tag = "AI INDIA 2027", big = e.g. "This week in AI, for India",
mid = the biggest development in a short line with one emoji, small = "Swipe for the week's AI news".
Middle slide(s): tag = "THIS WEEK", one bullet per development, "• <what happened> (<day>)" under 48 characters, most important first.
Last slide: tag = "FOR INDIA IN 2027", big = the one change Indians will feel most, small = 3-4 bullets of plain "For India" facts
from the notes (rollout, ₹ price, languages, jobs, government plans). Only what the notes say; never guess the future, and write
"India plans: not announced yet" where the notes say so.
Caption: first line "🤖 AI India 2027: this week in AI (<dates>)", then each development on its own short line, then the usual
Source line, question, a "Send this to a friend who follows AI 📲" line, the Follow line and hashtags (one topic tag is #AIIndia).
"""


# The same bulletin as a reel (Sagar, 2026-12-11): reels reach new people, carousels reach almost nobody at our size.
AI2027_REEL_EXTRA = """
This is the weekly series reel "AI India 2027: this week in AI" (the week's AI developments and what India gets as 2027 begins).
The notes hold this week's AI developments, most important first. Never add a development or a fact that is not in the notes.
Reel (scenes): still about 30 seconds, 7-8 lines, at most 80 spoken words in total.
- HOOK (1 line): the week's most striking AI number, ₹ amount or consequence for Indians, said out loud. reel_hook = a 3-7 word
  on-screen hook stating that number as a fact, never a question; hook_options in the same style.
- Then one chapter per development (3-4 of them, in the order of the notes), 1 line each (8-12 words, one fact with its number,
  ₹ or date and what it means for Indians). kicker = a short ALL-CAPS label naming the company or topic ("OPENAI", "GOOGLE",
  "INDIA AI"); fact = that development in 3-6 words; detail = an extra fact from the notes; search = the physical subject
  (e.g. "robot arm factory", "person using phone app", "server room"), never abstract words.
  Lines link the developments ("Then...", "Meanwhile...", "And the big one for India...") so it sounds like one story of the week.
- OUR TAKE: one line asking which AI change matters most to the viewer, then the follow line "Follow Techiee India Daily for
  next week's AI India 2027 update." next_up = "AI India 2027: next Saturday".
Slides: the usual 5 (they are not posted). Caption: first line "🤖 AI India 2027: this week in AI (<dates>)", then each
development on its own short line, then the usual Source line, question, a "Send this to a friend who follows AI 📲" line,
"Follow @techindiadaily for the AI India 2027 update every Saturday 🔔" and hashtags (one topic tag is #AIIndia).
"""


def ai2027_due(batch):
    try:
        day = datetime.date.fromisoformat(str(batch)[:10])
    except ValueError:
        return False
    return AI2027_DAY is not None and day.weekday() == AI2027_DAY and period_of(batch) == "am" and not USE_CLAUDE


ROUNDUP_DAY = 6  # Sunday morning batch: story 3 becomes "new phones launched in India this week" (Sagar said ok, 2026-12-05)
ROUNDUP_EXTRA = """
This is the weekly series post "New phones in India this week" (a money post people forward to friends who are buying a phone).
Use 4 slides when the notes have 4 or more phones, else 3. Cover: tag = "PHONES THIS WEEK", big = e.g. "5 new phones in India this week",
mid = the price range with one emoji (e.g. "From ₹9,999 to ₹79,999 📱"), small = "Swipe for prices and specs".
Detail slides: one bullet per phone, "• <phone>: ₹<starting price>, <one key spec>" (under 48 characters), cheapest first; the extra
slide (4 slides) carries the remaining phones or the sale dates. Last slide: tag = "WHICH ONE?", big = a short line such as
"Cheapest: <phone> at ₹<price>", mid = "Which one would you buy? 👇", small = 3-4 bullets of plain facts from the notes
(cheapest, biggest battery, fastest charging, first sale date); never "best" or recommendations the notes don't state.
Caption: first line "New phones launched in India this week 📱 (<dates>)", then each phone with its ₹ price on its own line,
then the usual Source line, question, a "Send this to a friend who is buying a new phone 📲" line, the Follow line and hashtags.
"""


def roundup_due(batch):
    try:
        day = datetime.date.fromisoformat(str(batch)[:10])
    except ValueError:
        return False
    return ROUNDUP_DAY is not None and day.weekday() == ROUNDUP_DAY and period_of(batch) == "am" and not USE_CLAUDE


# ---------- Weekly recap (Sagar, 2026-12-06: "a weekly post with all what we have learnt in the week") ----------
RECAP_MIN, RECAP_MAX = 3, 4  # stories (4 fit in ~30 s; test 2026-12-06) in the recap; fewer than 3 posted stories in the week = no recap that week
RECAP_EXTRA = """
This is the WEEKLY RECAP post "This week in tech: what India needs to know". The notes hold this week's stories that were
already posted on the page, best first. Recap them; never add a story or a fact that is not in the notes.
Reel (scenes): still about 30 seconds, 7-8 lines, at most 80 spoken words in total.
- HOOK (1 line): open with the most striking number, ₹ amount or consequence from the week, e.g. "One phone under 75,000 rupees, one leak, one AI scare: your week in tech." (invented example). reel_hook = a 3-7 word on-screen hook such as "Your week in tech, in 30 seconds" or one leading with a number.
- Then one chapter PER STORY, in the order of the notes, 1 line each (8-12 words, one fact with its number, ₹ or date and what it means for Indians). Every story in the notes gets its own chapter; never put two stories in one chapter and never skip one. kicker = a short ALL-CAPS label naming the company or topic (e.g. "IQOO", "UPI", "SPACE"); fact = that story's headline in 3-6 words leading with the number/₹/date; detail = an extra fact from the notes; search = the physical subject of that story (first story's search drives the opening scene).
  Lines link the stories ("Then...", "Meanwhile...", "And the big one...") so it still sounds like one story of the week.
- A story marked LEAK must be said as a leak ("leaked", "reportedly"), never as confirmed.
- Any count you say ("four stories") must equal the number of stories in the notes. The hook names only facts from the notes; no vague claims like "price drops" unless a story says so.
- OUR TAKE: one line asking which story matters most to the viewer, then the last line exactly "Follow Techiee India Daily for tomorrow's big tech story."
- No fact cards except at most one, on a middle line.
Carousel (slides, 5): cover: tag "THIS WEEK", big "This week in tech for India" (or similar, under 45 characters), mid = the week's dates with one emoji, small "Swipe for the stories that matter"; slides 2-4: one story each, big = its key number/₹, mid = what it is (under 40 characters), small = 1-2 sentences on the India angle, foot = "Source: <publication>"; last slide: the "which one matters most?" question.
Caption: first line "This week in tech: what India needs to know 🗓" with the dates; then one short line per story with its key number or ₹ (start each with an emoji); then "Source: <publication names>"; a question asking which story matters most; "Send this to a friend who missed this week's tech news 📲"; the Follow line; one line of 3-4 topic hashtags from the week's stories.
"""


def recap_stories(state, days=7):
    """This week's posted stories, best first: reel stories, then image posts; confirmed before leaks; no repeats."""
    import poll
    cutoff = datetime.datetime.now(IST) - datetime.timedelta(days=days)
    picked = []
    for k, v in state["drafts"].items():
        if v.get("status") != "published" or v.get("kind") not in ("main", "single") or is_recap(v.get("batch")):
            continue
        try:
            if datetime.datetime.fromisoformat(v.get("created", "")) < cutoff:
                continue
        except ValueError:
            continue
        notes = os.path.join(ROOT, "drafts", k, "notes.md")
        if not os.path.exists(notes) or any(poll._similar(v.get("title", ""), p[1].get("title", "")) for p in picked):
            continue
        picked.append((k, v))
    picked.sort(key=lambda p: (bool(p[1].get("leak")), p[1].get("kind") != "main", p[1].get("created", "")))
    return picked[:RECAP_MAX]


def recap_notes(state, days=7):
    """Research notes for the weekly recap, built only from the notes of stories the page already posted."""
    out, links = [], []
    for i, (k, v) in enumerate(recap_stories(state, days), 1):
        d = os.path.join(ROOT, "drafts", k)
        notes = open(os.path.join(d, "notes.md")).read().strip()
        src = open(os.path.join(d, "sources.txt")).read().split() if os.path.exists(os.path.join(d, "sources.txt")) else []
        links += [u for u in src if u.startswith("http") and u not in links]
        when = v.get("created", "")[:10]
        out.append(f"STORY {i}{' (LEAK: not officially confirmed)' if v.get('leak') else ''}, posted {when}: {v.get('title', '')}\n"
                   f"{notes[:1500]}\nSources: {' '.join(src)}")
    if len(out) < RECAP_MIN:
        return None, links
    end = datetime.datetime.now(IST).date()
    head = f"WEEKLY RECAP, {end - datetime.timedelta(days=days - 1):%d %b} to {end:%d %b %Y}: {len(out)} stories."
    return head + "\n\n" + "\n\n".join(out), links


def new_recap(state, chat):
    """Sunday: one recap reel of the week's stories, posted at RECAP_SLOT (poll.weekly_recap starts this)."""
    batch = datetime.datetime.now(IST).strftime("%Y-%m-%d") + "-recap"
    if any(v.get("batch") == batch for v in state["drafts"].values()):
        print(f"Recap {batch} was already made; nothing to do."); return None
    notes, _ = recap_notes(state)
    if not notes:
        say(chat, f"🗓 No weekly recap this week: fewer than {RECAP_MIN} stories were posted in the last 7 days.")
        return None
    draft_id = make_post(state, notes, "recap", 1, batch, extra=RECAP_EXTRA)
    say(chat, f"🗓 Weekly recap: this week's top stories in one reel, posted at {fmt_slot(RECAP_SLOT)} IST. "
              "It is the one extra post of the week.")
    send_draft(chat, draft_id, os.path.join(ROOT, "drafts", draft_id), state["drafts"][draft_id])
    save_state(state)
    print("RECAP", draft_id)
    return draft_id


TOPIC_STOP = {"india", "indian", "launch", "launched", "launches", "launching", "price", "new", "with", "from", "after", "will",
              "2026", "2027", "users", "update", "first", "says", "this", "that", "your", "leak", "leaks", "leaked", "date",
              "series", "phone", "phones", "smartphone", "specs", "battery", "camera", "design", "global", "teased", "tipped"}


def _topic_words(t):
    return {w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if len(w) > 3 and w not in TOPIC_STOP}


# Leaks may be reels only when they are about a product (Sagar, 2026-12-27; all four phone-leak reels reached 95+ accounts).
GADGET = re.compile(r"\b(phones?|smartphones?|iphone|galaxy|pixel|oneplus|redmi|xiaomi|oppo|vivo|iqoo|realme|poco|"
                    r"motorola|lava|cmf|infinix|tecno|razr|reno|honor|huawei|foldable|fold|tablets?|ipad|pad|laptops?|macbook|chromebook|"
                    r"smartwatch|watch|earbuds|buds|airpods|headphones?|tv|console|playstation|xbox|camera|gpu|"
                    r"chipsets?|snapdragon|dimensity|exynos|processor|satellite|starlink|rocket|drone|robot|ev|scooter|"
                    r"gadgets?|wearables?|glasses|headset)\b", re.I)


# A gadget word isn't enough: "Meta Smart Glasses Banned" reached 18, the DJI ban 20 and the ColorOS update 10 (Dec 2026).
# These are policy or software stories, so they don't count as a product to show.
NOT_PRODUCT = re.compile(r"\b(ban(s|ned)?|court|lawsuit|sued?|fine[sd]?|regulator|privacy|antitrust|probe|settle[sd]?|settlement|"
                         r"outage|patch(es)?|ios|ipados|coloros|one ui|hyperos|oxygenos|beta)\b", re.I)


def is_gadget(story):
    title = story.get("title") or ""
    return bool(GADGET.search(title)) and not NOT_PRODUCT.search(title)


def recent_reel_titles(state, last):
    return [t for _, t in sorted((v.get("created", ""), v.get("title", "")) for v in state["drafts"].values()
                                 if v.get("kind") == "main" and v.get("status") in ("approved", "published"))[-last:]]


def recent_reel_topics(state, last=3):
    return set().union(*[_topic_words(t) for t in recent_reel_titles(state, last)])


def recent_reel_kinds(state, last=2):
    return {topic(t) for t in recent_reel_titles(state, last)} - {None}


def choose_reels(state, stories, count):
    """(reel stories, the other stories in their old order). The biggest news goes first, whatever it is about, and the
    day is mixed: a story of the same kind (common.topic) as the last two reels, or as one already picked, needs 2 more
    points to win, and so does a leak (Sagar, 2026-12-27: all the latest tech news, not only phones). Only product leaks
    may be reels, always labelled. A company from the last few reels waits its turn unless nothing else is strong enough."""
    left, reels, seen, kinds = list(stories), [], recent_reel_topics(state), recent_reel_kinds(state)
    while left and len(reels) < count:
        ok = [st for st in left if st.get("score", 0) >= MIN_SCORE and (not st.get("leak") or is_gadget(st))]
        if not ok:
            if reels:
                break
            ok = [st for st in left if not st.get("leak")] or left  # a weak day still gets its main reel
        pick = min(ok, key=lambda st: (bool(_topic_words(st.get("title")) & seen),
                                       2 * (topic(st.get("title")) in kinds) + 2 * bool(st.get("leak")) - st.get("score", 0),
                                       left.index(st)))
        print(f"reel {len(reels) + 1} ({topic(pick.get('title')) or 'other'}): {pick.get('title')}")
        left.remove(pick)
        reels.append(pick)
        seen |= _topic_words(pick.get("title"))
        kinds |= {topic(pick.get("title"))} - {None}
    return reels, left


def new_batch(state, chat):
    """Morning (6 AM) or evening (3 PM) run: the best stories become the batch's reels, each sent with its own buttons
    (plus image posts from the rest when common.IMAGE_POSTS is on).
    The evening run skips every story already drafted today (recent_titles), so it brings fresh news."""
    batch = batch_id()
    if not USE_CLAUDE:
        try:  # feeds only reach back 1-3 days: log phone launches every batch for the Sunday "new phones" post
            import free_llm
            free_llm.collect_phone_launches()
        except Exception as e:
            print(f"phone launch log skipped: {e}")
        try:  # same for Saturday's AI India 2027 bulletin
            import free_llm
            free_llm.collect_ai_news()
        except Exception as e:
            print(f"AI news log skipped: {e}")
    stories = research_batch(recent_titles(state), BATCH_SIZE if IMAGE_POSTS else REEL_POOL, recent_covered(state))
    picked, rest = choose_reels(state, stories, len(reel_ranks(batch)))
    weak = [s for s in rest if s.get("score", 10) < MIN_SCORE]
    rest = [s for s in rest if s not in weak]  # quality over volume: skip weak stories
    for s in weak:
        print(f"skipped weak story (score {s.get('score')}): {s.get('title')}")
    reels = tuple(range(1, len(picked) + 1))
    # Without image posts there is no second draft to turn into a reel when one is rejected, so the other stories' notes wait here
    state["spares"] = {"batch": batch, "stories": [
        {k: s.get(k) for k in ("title", "notes", "leak")} for s in rest if not s.get("leak") or is_gadget(s)][:3]}
    save_state(state)
    stories = picked + (rest if IMAGE_POSTS else [])
    roundup = None
    if IMAGE_POSTS and roundup_due(batch):
        try:
            import free_llm
            notes, links = free_llm.phone_roundup(datetime.datetime.now(IST).strftime("%d %B %Y"))
            if notes:
                roundup = notes
                stories = stories[:BATCH_SIZE - 1]  # the roundup takes the last story's slot, so the day's post count stays the same
        except Exception as e:
            print(f"phone roundup skipped: {e}")
    ai = None
    if ai2027_due(batch):
        try:  # the weekly AI India 2027 bulletin takes the last image slot, so the post count stays the same
            import free_llm
            ai, _ = free_llm.ai_bulletin(datetime.datetime.now(IST).strftime("%d %B %Y"))
            if ai and IMAGE_POSTS:
                stories = stories[:max(1, BATCH_SIZE - 1 - (1 if roundup else 0))]
        except Exception as e:
            print(f"AI India 2027 bulletin skipped: {e}")
    ids = []
    for rank, st in enumerate(stories, 1):
        try:
            ids.append(make_post(state, st["notes"], "main" if rank in reels else "single", rank, batch, leak=st.get("leak", False)))
        except Exception as e:
            print(f"story {rank} failed: {e}")
            if rank == 1:
                raise
    if ai:
        if IMAGE_POSTS:
            try:
                ids.append(make_post(state, ai, "single", AI2027_CAROUSEL_RANK, batch, extra=AI2027_EXTRA, series="ai2027"))
            except Exception as e:
                print(f"AI India 2027 bulletin failed: {e}")
        try:  # the same week's AI news as a reel at 5 PM (Sagar, 2026-12-11)
            ids.append(make_post(state, ai, "main", AI2027_REEL_RANK, batch, extra=AI2027_REEL_EXTRA, series="ai2027"))
            reels = tuple(reels) + (AI2027_REEL_RANK,)
        except Exception as e:
            print(f"AI India 2027 reel failed: {e}")
    roundup_id = None
    if roundup:
        try:
            roundup_id = make_post(state, roundup, "single", len(stories) + 1, batch, extra=ROUNDUP_EXTRA)
            ids.append(roundup_id)
        except Exception as e:
            print(f"phone roundup failed: {e}")
    b = BATCHES[period_of(batch)]
    if auto_mode(state):
        head = (f"{b['icon']} {b['name']} batch: {len(ids)} stories. 🤖 Autopilot: each one is checked and posted by itself "
                "at these times (IST), no tap needed:")
    else:
        head = (f"{b['icon']} {b['name']} batch: {len(ids)} stories. Please approve by {fmt_slot(b['approve_by'])} IST; "
                "approved posts go out at these times (IST):")
    lines = [head] + schedule_lines(batch, max([len(ids)] + [state["drafts"][i].get("rank", 0) for i in ids]), reels)
    if weak and IMAGE_POSTS:
        lines.append(f"Only {len(ids)} strong stories this time, so {len(weak)} image slot(s) stay empty.")
    if roundup_id:
        lines.append("📱 Sunday special: the last post is this week's new phones in India with prices. Check each price against the sources.")
    if ai:
        lines.append("🤖 AI India 2027: this week's AI bulletin goes out as a reel at 5 PM."
                     + (" Its carousel goes out at 4 PM." if IMAGE_POSTS else ""))
    lines.append("If you reject a reel story (or it fails a check), the next best story becomes that reel.")
    say(chat, "\n".join(lines))
    for draft_id in ids:
        send_draft(chat, draft_id, os.path.join(ROOT, "drafts", draft_id), state["drafts"][draft_id])
        save_state(state)
    print("BATCH", ids)


def new_draft(state, chat):
    """/draft: one extra reel from the best fresh story."""
    st = research_batch(recent_titles(state), 1)[0]
    draft_id = make_post(state, st["notes"], "main", 1, batch_id(), leak=st.get("leak", False))
    send_draft(chat, draft_id, os.path.join(ROOT, "drafts", draft_id), state["drafts"][draft_id])
    save_state(state)
    print("DRAFT", draft_id)


def promote(state, chat, spare_id, rank=1):
    """The reel story was rejected: the given single-image story becomes the reel. rank = the rejected reel's rank, so a
    failed 12:30 PM reel is replaced in its own slot, not the 9 AM one."""
    info = state["drafts"][spare_id]
    notes = open(os.path.join(ROOT, "drafts", spare_id, "notes.md")).read()
    info["status"] = "promoted"
    save_state(state)
    draft_id = make_post(state, notes, "main", rank, info.get("batch") or batch_id(),
                         leak=info.get("leak", False))
    say(chat, f"🔁 Story {info.get('rank', 2)} (\"{info['title'][:80]}\") is now the reel. Here it is:")
    send_draft(chat, draft_id, os.path.join(ROOT, "drafts", draft_id), state["drafts"][draft_id])
    save_state(state)


def promote_spare(state, chat, batch, rank=1):
    """A reel was rejected or failed its checks: make the next story of that batch (kept by new_batch) into the reel."""
    sp = state.get("spares") or {}
    if sp.get("batch") != batch or not sp.get("stories"):
        say(chat, "No other story left in this batch, so this reel slot stays empty."); return
    st = sp["stories"].pop(0)
    save_state(state)  # used up first, so a story that fails is never tried twice
    draft_id = make_post(state, st["notes"], "main", rank, batch, leak=st.get("leak", False))
    say(chat, f"🔁 \"{st['title'][:80]}\" is now the reel. Here it is:")
    send_draft(chat, draft_id, os.path.join(ROOT, "drafts", draft_id), state["drafts"][draft_id])
    save_state(state)


def edit_draft(state, chat, draft_id, request, by_owner=True):
    d = os.path.join(ROOT, "drafts", draft_id)
    info = state["drafts"][draft_id]
    single, asked = info.get("kind") == "single", request
    if info.get("kind") == "recap":
        request += "\n" + RECAP_EXTRA
    if info.get("short"):
        request += "\n" + SHORT_EXTRA
    if info.get("series") == "ai2027":
        request += "\n" + (AI2027_EXTRA if single else AI2027_REEL_EXTRA)
    notes = open(os.path.join(d, "notes.md")).read() if os.path.exists(os.path.join(d, "notes.md")) else ""
    current = {"spec": open(os.path.join(d, "spec.json")).read(), "caption": open(os.path.join(d, "caption.txt")).read()}
    post = write(notes, f"\nCurrent draft:\n{json.dumps(current, ensure_ascii=False)}\n\nThe page owner asked for this change: {request}\n"
                        "Apply the change and keep everything else the same unless the change requires it.", single=single)
    if by_owner:  # Sagar may add a fact the articles don't have; the fact checks must not undo it
        notes += f"\n\nThe page owner's own instruction for this post (true even if no article says it): {asked}\n"
    post["_notes"] = notes
    facts = check_facts(post, notes)
    clean(d)
    save(post, d)
    if info.get("leak"):
        label_leak(d)
    if not single:
        post["hook_options"] = []  # an edit keeps the hook as written, so a requested hook is never swapped out
        write_hook(post, d)
    render(d, reel=not single)
    for k in ("facts_wrong", "facts_checked"):
        info.pop(k, None)
    info.update(status="pending", title=post["title"], **facts)
    save_state(state)
    send_draft(chat, draft_id, d, info)
    save_state(state)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="store_true")
    ap.add_argument("--if-missing", action="store_true",
                    help="with --batch: do nothing if this morning's/evening's batch was already made (GitHub's schedule can run late or twice)")
    ap.add_argument("--promote", metavar="DRAFT_ID")
    ap.add_argument("--promote-spare", metavar="BATCH", help="make the batch's next spare story into a reel")
    ap.add_argument("--rank", type=int, default=1, help="with --promote: the reel slot (rank) it takes over")
    ap.add_argument("--edit", nargs=2, metavar=("DRAFT_ID", "REQUEST"))
    ap.add_argument("--fix-facts", nargs=2, metavar=("DRAFT_ID", "PROBLEMS"), help="correct what the check before publishing found")
    ap.add_argument("--recap", action="store_true", help="Sunday: the weekly recap reel of the week's posted stories")
    a = ap.parse_args()
    state = load_state()
    chat = owner(state)
    if not chat:
        sys.exit("No Telegram chat linked yet: send /start to the bot first.")
    try:
        if a.edit:
            edit_draft(state, chat, *a.edit)
        elif a.fix_facts:
            edit_draft(state, chat, a.fix_facts[0], "Correct these factual mistakes, using only the research notes: " + a.fix_facts[1],
                       by_owner=False)
        elif a.promote:
            promote(state, chat, a.promote, a.rank)
        elif a.promote_spare:
            promote_spare(state, chat, a.promote_spare, a.rank)
        elif a.recap:
            new_recap(state, chat)
        elif a.batch:
            if a.if_missing and has_batch(state, batch_id()):
                print(f"Batch {batch_id()} was already made; nothing to do."); return
            if a.if_missing and not in_batch_window():
                print(f"Outside the batch window ({datetime.datetime.now(IST):%H:%M} IST): a late scheduled run, nothing to do."); return
            if a.if_missing and not batch_scheduled(batch_id()):
                print(f"Batch {batch_id()} is skipped (reduced posting after Instagram's block, common.batch_scheduled)."); return
            new_batch(state, chat)
        else:
            new_draft(state, chat)
    except Exception as e:
        retry = " I'll try again at the next check (every 30 min) until noon/8 PM, or send /batch now." if (
            a.batch and in_batch_window()) else " Send /batch or /draft to try again."
        say(chat, f"⚠️ The draft run failed: {str(e)[:300]}\n{retry.strip()}")
        raise
    if auto_mode(load_state()):  # autopilot: check and approve the new drafts right away, not at the next poll
        import poll
        poll.auto_approve(load_state(), chat)
        # Catch-up (Sagar, 6 Dec: "missing reel or post at 9 am should be posted immediately"): a batch that was made late
        # has slots that already passed, so post the first overdue one now instead of waiting for the next check.
        poll.publish_due(load_state(), chat)


if __name__ == "__main__":
    main()
