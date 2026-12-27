# techindiadaily-bot

Free daily Instagram posts for **@techindiadaily**, following the "Tech India Daily – Daily Auto News Framework": global tech news, explained for India, approved from Telegram on your phone. It runs fully in the cloud on GitHub Actions, with no laptop needed.

## How it works

**Since 27 Dec 2026 the bot makes reels only** (9:00 AM and 6:00 PM IST, plus 12:30 PM when a second strong story is left, on any tech topic;
labelled phone leaks allowed). Reels go to Instagram only; the copies on YouTube stopped on 27 Dec 2026 (`REELS_TO_YOUTUBE` in `bot/common.py`). The image posts described below are off; `IMAGE_POSTS` in `bot/common.py` turns them back on.

```
6:00 AM IST morning batch and 3:00 PM IST evening batch (GitHub schedule; the evening one skips stories already drafted that day)
   1. Collect: last-24h headlines from official newsrooms (Apple, Google, OpenAI, Samsung) + tech outlets + Indian tech sites
   2. Shortlist: score ~10 stories (big name, India impact, fresh, visual); trust rule = official source or 2+ outlets;
      keep the top 3 (quality over volume). Stories 2-3 need a score of at least 6/10 (`MIN_SCORE`), otherwise their slot stays empty. Leaks are allowed but labelled (red LEAKED tag, NOT CONFIRMED badge, LEAK line in the caption)
      and never become the reel while a confirmed story exists
   3. Write: story 1 -> reel script (under 30 s) + 5-slide carousel; stories 2-3 -> 3-slide image posts (cover, the details, what it means for India; `SINGLE_FORMAT` in bot/draft.py); captions with
      source, a question and 3-5 hashtags. Facts only from the articles.
   4. Create: AI images (upscaled), branded slides (Byte T logo), reel with the Neerja voice, word-by-word captions,
      transitions, progress bar, music and the same closing card every day
   5. Telegram: the whole batch, each post with its own buttons
        ✅ Approve                -> queued for its time slot
        ❌ Reject (use story 2)   -> (reel story) the next story becomes the reel + carousel
        ⏭ Skip                   -> (image post) dropped from the batch
        reply to a post           -> edit request ("make the headline shorter"), redrafted and re-sent
   6. Publish (IST), up to 8 posts a day, nothing between 11 PM and 7 AM:
        Morning batch (approve by 9 AM):  reel 9:00 AM · reel 12:30 PM · story 3 3:00 PM · story 4 5:00 PM
        Evening batch (approve by 6 PM):  reel 6:00 PM · story 2 8:00 PM · story 3 9:00 PM · story 4 10:00 PM
      At most one post per check and never two within 45 minutes, so late approvals don't go out in bulk.
      About 45 minutes before each deadline the bot reminds you of drafts still waiting.
```
Telegram is checked every 30 minutes from 6:30 AM to midnight IST (GitHub's schedules can run a few minutes late).
Commands: `/batch` (new batch now: morning batch before noon IST, evening batch after), `/draft` (one extra reel + carousel), `/status` (pending drafts and schedule),
`/postnow` (post everything already approved right away, ignoring the time slots). The same is available as the
"now" option when running the poll workflow by hand.
Times are in `bot/common.py` (`BATCHES`).

## Autopilot (on by default)
No tap needed: each new draft is checked by itself (`check_draft` in bot/poll.py) and approved for its usual slot.
The checks: caption present and free of placeholder text, at least one source link, every slide rendered (not blank),
carousel has 2+ slides, reel video rendered and 8-90 s long, and not the same story as anything posted or scheduled
in the last 7 days (titles in state.json and posted.log). A reel story that fails hands its slot to the best image story
(like ❌ Reject); a failed image post is dropped and its slot stays empty. Telegram then only reports: the batch,
each auto-approval, every post that goes live and every failure. ❌ / ⏭ under a draft still stops it.
A slot that already passed (late batch, late run) is posted at once, still never two posts within 45 minutes.
All safety nets stay: the 12 h pause on Instagram's "action is blocked", checking the live account before any retry,
one retry for failed uploads.

Switch: repo variable `AUTO_APPROVE` (Settings > Secrets and variables > Actions > Variables; `0` = manual approval,
unset or `1` = autopilot), or in Telegram `/manual` and `/auto` (these win over the variable).
`/pause` stops all posting until `/resume`.

Facebook (off for now, Instagram only): set `AUTO_FACEBOOK = True` in `bot/poll.py` and every Instagram post also goes
to the Tech India Daily Facebook Page right after (`pipeline/publish_fb.py`: photo, multi-photo post for carousels, Reel). Don't also turn on
Instagram's "share to Facebook" in Accounts Center, or posts appear twice.

GitHub minutes: a private repo gets 2,000 free minutes a month. This schedule needs roughly 1,600-1,900
(36 quick checks a day plus two smaller batches), so it can run short near the end of a month. If it runs short, check hourly instead of every 30 minutes, or make the repo public (secrets stay hidden).

## Secrets (Settings -> Secrets and variables -> Actions)
| Name | What |
|---|---|
| `GEMINI_API_KEY` | **free mode** (default): free key from aistudio.google.com. News comes from public RSS feeds and Gemini writes the post |
| `ANTHROPIC_API_KEY` | optional **Claude mode**: if set, Claude (with web search) does research + writing instead (paid per use) |
| `PIXABAY_API_KEY` | free key (shown at pixabay.com/api/docs after signing up): HD stock video clips for reels and photos for posts (AI images are the backup) |
| `PEXELS_API_KEY` | optional alternative to Pixabay (Pexels has paused new keys) |
| `TELEGRAM_BOT_TOKEN` | from @BotFather |
| `IG_ACCESS_TOKEN` | Meta system-user token (Selfpost-bot) |
| `TELEGRAM_CHAT_ID` | optional; otherwise the first chat that says "hi"/`/start` to the bot becomes the owner |

## Files
- `bot/draft.py`: research + write + render + send to Telegram (`--edit ID "change"` for edits)
- `bot/poll.py`: handles button taps, replies and commands
- `bot/textclean.py`: strips AI tells (em dashes, stock phrases like "game-changer", hidden characters) from every caption, voiceover line and on-screen text; word list in `bot/slop.json`
- `bot/hookscore.py`: scores the writer's 4 reel hooks and puts the best on screen (score shown in Telegram); `python bot/hookscore.py "hook"` to try one
- `pipeline/`: `render.js` (slides), `gen_images.py` (AI backgrounds), `publish.py` (Instagram)
- `state.json`, `drafts/`, `posted.log`: the bot's memory, committed by the workflows
