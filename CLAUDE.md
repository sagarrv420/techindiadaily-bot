# CLAUDE.md

Guide for Claude Code working in this repository. Read it fully before changing anything: this bot posts **live** to a real Instagram account (@techindiadaily) and a real YouTube channel.

## What this is

`techindiadaily-bot` makes and publishes daily tech-news posts for **Techiee India Daily** (@techindiadaily on Instagram, @techindiadaily on YouTube Shorts). The idea, from Sagar's "Tech India Daily – Daily Auto News Framework": global tech news explained **for India** (₹ price, India launch date, what it means for Indian users).

Everything runs in the cloud on **GitHub Actions**, with no laptop. Telegram (bot @hrvs26_bot, owner chat = Sagar) is the control panel and notification feed. The owner is Sagar (GitHub `sagarrv420`).

Each batch:
1. **Collect** last-24h headlines (official newsrooms, tech outlets, Indian tech sites, MediaNama) from RSS (`bot/free_llm.py`).
2. **Shortlist**: score ~10 stories (big name, India impact, fresh, visual, shareability). Trust rule: official source or 2+ outlets. Keep the top 3. Stories 2-3 need score ≥ `MIN_SCORE` (6/10) or their slot stays empty.
3. **Write**: `draft.choose_reels` picks the reels (morning 2, evening 1): the biggest news first, whatever the topic, and different kinds of story across the day (`common.topic`; Sagar, 2026-12-27: "i dont need only phone stories"). Since 2026-12-29 (audit, Sagar agreed) every story must touch a reader's phone, everyday apps and AI, or money (`everyday` in `free_llm.SCORE_SCHEMA`); others only when nothing else is left. **Image posts are off** (Sagar, 2026-12-27: 76 of them reached 44 accounts in total; `common.IMAGE_POSTS = True` brings them back). The next best stories' notes wait in `state.spares` in case a reel is rejected. Captions name the source, ask a question, carry hashtags. Facts only from the articles.
4. **Create**: slides (`pipeline/render.js`, Playwright), stock clips/photos (Pixabay, `pipeline/stock.py`), AI images as backup (Pollinations, FSRCNN upscale), reel video (`pipeline/make_story.py`), music (`pipeline/make_music.py`).
5. **Autopilot check + queue** (`poll.check_draft`, `poll.auto_approve`), Telegram previews.
6. **Publish** at the slot times (`pipeline/publish.py`), on Instagram only (YouTube copies are off, see YouTube Shorts below).

Leaks are allowed but must be labelled (red LEAKED tag, NOT CONFIRMED badge, "🚨 LEAK / Not officially confirmed yet" in the caption, `draft.label_leak`) and only phone/gadget leaks may be reels (Sagar, 2026-12-27; all four leak reels had reached 95+). A confirmed gadget goes first. The reel shows LEAKED · NOT CONFIRMED the whole time (`make_story.is_leak`); if that version can't be made, the leak isn't posted.

## Key files

| Path | Role |
|---|---|
| `bot/common.py` | Shared config: `BATCHES` (slot times), `BATCH_SIZE`, `MIN_SCORE`, `REEL_STYLE`, `MIN_GAP_MIN`, `ONE_BATCH_UNTIL`, `QUIET_DAYS`, `AUTO_APPROVE_DEFAULT`, Telegram + state helpers, `MODEL` (Claude mode) |
| `bot/draft.py` | Research + write + render + send a batch (`--batch`, `--edit ID "change"`). `SINGLE_FORMAT`, `ROUNDUP_DAY` (Sunday phone round-up), `label_leak` |
| `bot/free_llm.py` | Free mode: RSS collection, Gemini writing/scoring (model fallback list), `phone_roundup` |
| `bot/poll.py` | Runs every 30 min: Telegram commands/buttons/replies, autopilot, batch catch-up, publishing due slots, retries, YouTube upload. Flags `AUTO_STORY`, `AUTO_FACEBOOK` (both False), `YOUTUBE_KIT` |
| `bot/hashtags.py` | Hashtag rules for Instagram and YouTube (see below) |
| `bot/proofread.py` | Gemini spelling/grammar check of every post before rendering; a fix is kept only if numbers, ₹, hashtags, emojis and line breaks stay the same; re-splits one-line captions (Sagar, 2026-12-09) |
| `bot/textclean.py` + `bot/slop.json` | Strips AI tells (em dashes, "game-changer", hidden chars) from all captions, voiceover and on-screen text |
| `bot/digits.py` | Numbers in digits for everything a viewer reads ("₹3.63 crore", "January 7"); the voice keeps them in words (2026-12-29) |
| `bot/hookscore.py` | Scores the writer's reel hooks, puts the best on screen |
| `bot/factcheck.py` | Two fact checks against the notes and the articles (Sagar, 2026-12-28: "double checks always before publishing"): when a post is written (`draft.check_facts`, corrects) and right before publishing (`poll.facts_hold`: corrects once, then the next story; waits if Gemini is down). Each reported mistake gets a second look, so false alarms do not drop a good reel (2026-12-29). Test: `test-facts.yml` |
| `bot/insights.py` | Read-only Instagram numbers dump |
| `bot/weekly.py` | Sunday 7 PM IST Telegram report (`/report`) |
| `bot/manual_kit.py` | Sends a reel + IG caption + YouTube title/description/tags to Telegram for posting by hand |
| `bot/commit.sh` | Commits `drafts/ state.json posted.log phone_launches.json youtube_token.enc` back to the repo after each run; prunes media older than 3 days |
| `pipeline/make_story.py` | Current reel maker (`REEL_STYLE=story`): ~30 s chapter explainer, `MAX_LEN = 35` |
| `pipeline/cover.py` | The cover Instagram shows in the grid (`cover.jpg`), sent by `publish.py` as `cover_url`: picture on top, navy panel with a pixel-block edge, slide 1's headline (Sagar, 2026-12-29: designed with the Social Canvas skill, which can't run here). Reels made before that keep their first frame. A `cover.jpg` in a ready-made video's folder is used too |
| `pipeline/footage.py` | Gemini looks at the stock thumbnails and picks one that shows each line, or none; lines without a match get a branded graphic (2026-12-27) |
| `pipeline/make_short.py` | Older <30 s reel maker (`REEL_STYLE=short`), also the fallback |
| `pipeline/publish.py` | Instagram Graph API publishing (images, carousels, reels; resumable upload, broken-container detection, live-account duplicate check, `--story`) |
| `pipeline/publish_fb.py` | Facebook Page posting (built, switched off) |
| `pipeline/youtube.py` | YouTube device-flow sign-in, Shorts upload, `--branding` |
| `pipeline/delete_media.py` | Delete one Instagram post (used by delete-post.yml) |
| `state.json`, `posted.log`, `drafts/`, `phone_launches.json` | The bot's memory, committed by the workflows. **Never hand-edit casually** |
| `youtube_token.enc` | Encrypted YouTube sign-in. Never decrypt, print or commit a plaintext token |
| `brand/` | Logo (pixel "Byte T": saffron #FF9933, white, green #2EB820 on #0B1120), fonts, end card, watermark, bio text, YouTube banner. The logo goes on every post |

## Workflows (`.github/workflows/`)

| File | What |
|---|---|
| `poll.yml` | The heartbeat. Inputs: `now` (post all approved immediately), `weekly`, `video_url` (public copy of a reel for IG to fetch; URL must contain the draft folder name), `fbtest` |
| `draft.yml` | Batches at 6:04 AM and 3:04 PM IST, with backups |
| `test-reel.yml` | Renders a reel from a draft's notes on pushes to `claude/**` branches. **Posts nothing.** Preview is base64 in the job log |
| `insights.yml` | "Instagram numbers (read-only)": per-post reach/views/likes/shares/saves/follows/watch time + account totals. Also runs on `claude/**` pushes touching those files |
| `manual-kit.yml` | Input `draft`: send that reel to Telegram for posting by hand |
| `delete-post.yml` | No inputs: print the token's permissions. `media_id` + `shortcode`: delete that post (shortcode must match) |
| `post-video.yml` | **Posts LIVE.** Input `name`: a `drafts/` folder with a ready `reel.mp4` + `caption.txt` made outside the news pipeline (`bot/post_video.py`). Only for a video Sagar asked to post; main only; keeps the 45-min gap for the next reel |
| `youtube-connect.yml` | (Re)connect YouTube / upload recent reels |
| `youtube-branding.yml` | Channel banner and keywords |

### The timer: cron-job.org, not GitHub cron

GitHub's own schedules almost never fire for this private repo (2 runs in ~38 h). Since 2026-12-05 an **outside timer at cron-job.org** (Sagar's free account, job "Tech India Daily check") POSTs `workflow_dispatch` for `poll.yml` on `ref: main`, crontab `*/30 6-23 * * *` in Asia/Kolkata (6:00 AM-11:30 PM IST). It authenticates with a fine-grained PAT ("cron-job.org bot timer", this repo only, Actions read/write) that **expires 2027-12-04**: remind Sagar to renew it in Nov 2027. Runs show as `workflow_dispatch` by sagarrv420.

The GitHub crons stay as a backup. `poll.py` has **catch-up**: if a batch is missing in its window (6 AM-noon, 3-8 PM IST) it makes it, so the timer alone runs everything. Posts go out within ~30 min of their slot. Each check posts what is due *before* making a missing batch (so the 3 PM post doesn't wait 10-20 min behind the evening batch), and the "batch is late" Telegram warning only appears 45+ min after 6:00/3:00. A batch with fewer than 4 stories from the last 24 h looks back 36 h for the rest (same trust rule and `MIN_SCORE`). If another app sets a webhook on the Telegram bot, getUpdates answers 409 and commands are ignored: `poll.webhook_warning` logs the host and tells Sagar once a day (2026-12-13).

## Schedule and batches (IST)

Quality over volume: 2-3 reels a day (9:00 AM, 6:00 PM IST, and 12:30 PM when a second story scores at least `MIN_SCORE`) and no image posts since 2026-12-27; the image slots below apply only when `common.IMAGE_POSTS` is on. A story posted in the last 10 days is skipped even when reworded (`free_llm.repeats`). Nothing between 11 PM and 7 AM. Never two posts within 45 min (`MIN_GAP_MIN`); at most one post per check.

| Batch | Drafted | Posts |
|---|---|---|
| Morning (`YYYY-MM-DD-am`) | 6:00 AM | reel 9:00 · reel 2 12:30 · story 3 3:00 PM · story 4 5:00 PM |
| Evening (`YYYY-MM-DD-pm`) | 3:00 PM | reel 6:00 PM · story 2 8:00 PM · story 3 9:00 PM · story 4 10:00 PM |

- **Temporary volume limit**: `ONE_BATCH_UNTIL = "2026-12-06"` (morning batch only after Instagram's anti-spam scare). Sagar lifted it on 7 Dec: both batches run daily. `/batch` from Sagar always works.
- Never plan a day of leftovers only; fresh news daily.
- **AI India 2027 weekly bulletin** (Sagar, 2026-12-08: a 7-day bulletin, not a daily single post): Saturday morning batch: a 4-slide carousel of the week's AI developments for India at 4 PM (rank 5, `draft.AI2027_EXTRA`) and the same news as a reel at 5 PM (rank 4, `draft.AI2027_REEL_EXTRA`; Sagar, 2026-12-11), so Saturday has 9 posts. Both carry `series: ai2027` in state: no repeat check, never promoted or replaced by another story (`free_llm.ai_bulletin`). Every batch logs AI headlines to `ai_news.json` (8 days). Test text with test-reel.yml input `draft=ai2027`.
- Sunday morning batch: story 3 = "New phones launched in India this week" when ≥3 India launches with ₹ price exist (`phone_launches.json` logs launches for 8 days).
- A slot that already passed is posted at once (still respecting the 45-min gap); a late batch posts its first overdue item immediately.

## Autopilot (on by default)

No tap needed. `poll.check_draft` checks each draft (caption present, no placeholder text, ≥1 source link, every slide rendered and not blank, carousel ≥2 slides, reel 8-90 s, not a repeat of anything posted/scheduled in 7 days, draft under 12 h old), then `poll.auto_approve` queues it for its slot. A failed reel story hands its slot to the best image story; a failed image post is dropped. Telegram then only reports (batch, approvals, live posts, failures); ❌/⏭ under a draft still stops it.

Switches:
- Repo variable **`AUTO_APPROVE`**: `0` = manual approval; unset or `1` = autopilot.
- Telegram **`/manual`** and **`/auto`** override the variable (`state.auto_approve`).
- **`/pause`** stops all posting until **`/resume`**. `/resume` also clears the 12 h block pause.
- Other commands: `/batch`, `/draft`, `/status`, `/postnow` (or "post now"), `/approveall`, `/report`, `/youtube` (reconnect). Replying to a draft = edit request.

## Reel style

- **About 30 s** (Sagar's choice 2026-12-06, PR 7; overrides the earlier ~50 s test). 6-7 lines, 65-75 words, 3-4 chapters, `MAX_LEN 35`, series line "INDIA TECH IN 30 SECONDS". Reels that ran 48-56 s held viewers only 2.7-5.4 s; the 29 s one held 7.6 s.
- **The 12:30 PM reel is a short one, 15-20 s** (`draft.SHORT_RANKS`, `SHORT_EXTRA`; Sagar, 2026-12-27): 5 lines, ends with "Send this to ..." instead of the follow line. A test against the ~30 s reels at 9 AM and 6 PM; compare reach, watch time and shares around 4 Jan 2027 (`short: true` in state.json). `format.txt` in the draft folder tells `make_story` the length.
- **Look since 2026-12-27: "bold"** (`make_story.TEMPLATE`; Sagar picked it from three samples): full-screen picture, a new short headline on every line of voice (last line in a saffron box), captions under it, source, logo. No fact cards or waveform. A line without footage keeps its neighbour's shot. `REEL_TEMPLATE=classic` brings the old look back; the notes below on headline, cards and waveform describe the classic look.
- **Storytelling**, not key bullets: connected lines (setup, condition, proof, twist, what's next, question). Style reference Sagar likes: AI Pulse short `youtube.com/shorts/TYnE50ECOoA` (chapter labels, big headline, fact cards with source, series label).
- **State the fact, never ask** (Sagar, 2026-12-27): 48 of the first 53 reels opened with a question and people left after ~3 s. Hooks name the product and the number ("Reno 17 may cost over ₹50,000"); `hookscore.pick` uses a question only if every option is one. The closing question stays.
- **Hook first**: the first spoken line must be the hook (`make_story.say_hook_first` reads the on-screen hook aloud when line 1 doesn't say it), and the opening scene's stock footage must show the story's subject (`make_story.fix_generic_searches`), never a generic keyboard or hall. Gemini still tends to write plain first lines; keep an eye on it.
- Backgrounds match each line's topic. Facts: ₹ price, India launch date, India impact.
- Voice `en-IN-NeerjaNeural` (Sagar's pick, ~2.2 words/s), word-by-word captions, transitions, progress bar, logo, same end card daily. Music: 12 Pixabay tracks in `pipeline/music/` (no YouTube Content ID, -14 LUFS; Sagar found the old synth beds dull, 2026-12-09), mixed at 0.16 under the voice and 0.45 on the end card (`make_story.MUSIC_VOL`).
- **Follow conversion** (Sagar, 2026-12-09: "people are not following back"; 7 days: 428 reached, 12 profile visits): the series line shows "DAY N" (days since 2026-12-04); a "+ FOLLOW for India prices & launch dates" pill shows for 3 s mid-reel; the spoken last line starts "Follow Techiee India Daily" with a reason tied to the story's next step (`make_story.ensure_follow_line` adds the generic one if missing); the writer's `next_up` (draft folder `next.txt`) goes on the end card as "NEXT UP: ..." ("A new India tech story / every day" when empty); the line after the hook opens a loop answered in the middle chapter. Reel captions use the same follow reason.

## Hashtag rules (`bot/hashtags.py`)

- **Instagram: max 5 per post** (Instagram's limit since Dec 2025): 3 topic tags + `#TechNews #TechNewsIndia`.
- **YouTube Shorts: up to 10** (YouTube ignores all tags if >15): topic, `#TechNews #Shorts #TechNewsIndia`, topics, `#IndiaTech #TechShorts`.
- Drop `#viral #trending #fyp` and own-name tags (no search value). Hashtags don't make posts go viral; watch time and shares do.
- Captions: 2-3 lines, source named, a question, a "Send this to a friend who ... 📲" line before the Follow line.

## Secrets and variables (names only, never values)

Never print, log, echo or commit a secret value. Set them in GitHub: Settings > Secrets and variables > Actions.

- `GEMINI_API_KEY`: free mode writer (default)
- `ANTHROPIC_API_KEY`: optional Claude mode (paid; not set by design)
- `PIXABAY_API_KEY`: stock clips/photos
- `PEXELS_API_KEY`: optional alternative
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (optional)
- `IG_ACCESS_TOKEN`: Meta system-user token (system user "Selfpost-bot"), includes `instagram_manage_contents` and `instagram_manage_insights`. `publish.py` strips stray spaces/quotes/`NAME=` from it
- `YT_CLIENT_ID`, `YT_CLIENT_SECRET`: Google OAuth client (TVs and Limited Input devices)
- Variable `AUTO_APPROVE`

## Instagram publishing lessons (read before touching publish code or retrying anything)

1. **Check the live account before any retry.** `media_publish` returned 403 code 4 / subcode **2207051 "action is blocked"** three times on 2026-12-05, yet every one of those posts **went live**. Retrying posted a duplicate carousel that had to be deleted. `publish_container()` now checks the account's latest media for a matching caption (first 60 chars, only posts from the last 2 min) after any publish error and treats a match as published. Do the same by hand: `GET {ig-user}/media` first.
2. If 2207051 happens and the post is **not** live, `poll.py` pauses posting for 12 h (`state.pause_until`; `/resume` clears it).
3. **Dead containers**: a reel container can show `status_code IN_PROGRESS` forever while `video_status` says uploading/processing_phase `error` (FILE_NOT_FOUND). Check `video_status`, not just `status_code`. `publish.py broken()` detects this and re-uploads.
4. rupload.facebook.com sometimes refuses uploads for hours (400 ProcessingFailedError, OIL FILE_NOT_FOUND / FILE_DELETED). This is Meta-side. Current handling: 5 upload tries; slow processing goes to PENDING_CONTAINER and is re-checked every ~10 min up to 3 h; after the first failed upload Instagram is given a public `video_url` copy; a failed item gets one retry 20 min later. Last resort: `manual-kit.yml` so Sagar posts by hand, and mark it `manual` in `posted.log` so the bot never posts it again.
5. Never bulk-post; keep the 45-min gap. Never post the same story twice. Deleting a post needs Sagar's explicit OK (use `delete-post.yml`).
6. Story auto-posting (`AUTO_STORY`) and Facebook (`AUTO_FACEBOOK`) are off by Sagar's choice. If Facebook is turned on, don't also enable Instagram's "share to Facebook" in Accounts Center (double posts).
7. Profile picture and bio can't be changed through the API.

## YouTube Shorts

- Channel "Techiee India Daily" @techindiadaily (id `UCIIhacNWpigXjJmqqmVXihw`) on the **hrvs26** Google account. Not Sagar's personal channel.
- Google Cloud project "techindiadaily-bot" (YouTube Data API v3), published "In production", so sign-ins don't expire. Homepage/privacy site: https://sagarrv420.github.io/ (repo `sagarrv420.github.io`).
- Sign-in is device flow: the code goes to Telegram, Sagar enters it at google.com/device as hrvs26. Token in `youtube_token.enc`. `/youtube` reconnects. Only the broad `youtube` scope works with device flow.
- **Instagram's reels are not uploaded to YouTube** (`common.REELS_TO_YOUTUBE = False`; Sagar, 2026-12-27: "stop the youtube reels same content from instagram"). No Telegram upload kit either, and `/youtube` and the catch-up upload nothing. True brings back uploads of every reel but the recap; the points below apply then. Titles come from the writer's `yt_title` (draft folder `yt_title.txt`): exact product and feature name first, because 73% of views came from YouTube search.
- After each such reel goes live on Instagram, `poll` uploads it as a **public** Short and sends the link; falls back to the Telegram kit. Skips a same-title video already on the channel. Quota ~100 uploads/day.

## Growth findings (Dec 2026)

- ~4 followers, 23 posts on 2026-12-06. 7-day reach 279, all non-followers. **Reels drive all discovery** (25-107 reach each); carousels/image posts reach 0-2 at this size.
- 2026-12-08: hardware reels (Starlink, Huawei, OPPO, iQOO) reached 85-107; app/policy/recap reels 1-38, so the reel slot preferred gadget stories until 2026-12-27, when Sagar chose all tech news over reach from phones alone.
- Shorter reels with the subject on screen and a strong opening hold viewers longest (see Reel style).
- Use `insights.yml` to read numbers; don't guess.
- Ideas not built yet: replace an image post with a second daily reel; 125-char caption feed-window check; a brand voice file for the writer. Instagram trial reels not useful yet.
- Earning: no Amazon affiliate yet (wait until ~1,000 followers and Sagar checks his employer's policy). Don't repost others' reels.

## Sagar's preferences

- **Free mode**: RSS + Gemini + Pixabay. Don't add paid services or set `ANTHROPIC_API_KEY` without asking.
- **Quality over volume.** Fewer, better posts.
- Phone-first: everything must work from Telegram, no laptop needed.
- When opening YouTube in a browser, use Sagar's own Google account (address kept out of the repo, which is public since 2026-12-20). YouTube/Google Cloud work is preferably done in the Claude app's built-in browser. Sagar types passwords and accepts Google/YouTube terms himself.
- Keep personal email addresses off public pages (website, channel About). The repo is public (Sagar, 2026-12-20, for free Actions minutes): never commit secrets, tokens or personal addresses.
- Plain, simple explanations; ask before anything that can't be undone (deleting posts, posting outside the schedule, changing volume).

## Working on the code

- **The bot commits to `main` every ~30 min** (`bot: poll ...` commits touching `state.json`, `drafts/`, `posted.log`). Always `git pull --rebase` before starting and before pushing. Don't commit local changes to the state files.
- Work on a branch and open a PR; Sagar merges. Pushes to `claude/**` run `test-reel.yml` (safe, posts nothing). Never push untested publishing changes straight to `main`.
- Never run `bot/poll.py`, `bot/draft.py` or `pipeline/publish.py` locally with real tokens: they post live and change `state.json`. Test with `python -m unittest discover tests` (no network), `test-reel.yml`, `insights.yml` (read-only), or `python bot/hookscore.py "hook"`.
- Local render setup mirrors `bot/setup_render.sh`: ffmpeg, Noto emoji + Inter fonts, `edge-tts pillow opencv-contrib-python-headless==4.10.0.84`, `playwright@1.49.1` + Chromium. Python 3.12, Node 20.
- Gemini models: fallback list in `free_llm.py` (gemini-3.5-flash, -lite, flash-latest); 2.5 Flash is retired for new keys.
- GitHub minutes: private repo has 2,000 free min/month; the schedule uses ~1,600-1,900. If short, poll hourly or make the repo public.
- Keep comments in the existing style: a short reason plus who decided and when (e.g. "Sagar, 2026-12-06").
