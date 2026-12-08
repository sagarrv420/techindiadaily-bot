#!/usr/bin/env bash
# Commit drafts/state/posted.log back to the repo (the bot's memory between runs).
git config user.name "techindiadaily-bot"
git config user.email "bot@users.noreply.github.com"
# Keep the repo small: drop images/videos of drafts older than 3 days (text files stay as a record).
find drafts -mindepth 2 -maxdepth 2 -type f \( -name '*.png' -o -name '*.jpg' -o -name '*.mp4' \) -mtime +3 -delete 2>/dev/null
for d in drafts/*/; do
  day=$(basename "$d" | cut -c1-10)
  if [ -n "$day" ] && [ "$(date -d "$day" +%s 2>/dev/null || echo 9999999999)" -lt "$(date -d '-3 days' +%s)" ]; then
    find "$d" -maxdepth 1 -type f \( -name '*.png' -o -name '*.jpg' -o -name '*.mp4' \) -delete
  fi
done
# Add only paths that exist: one missing path makes git add stage nothing at all, so the bot forgot its state
# (5 Dec 2026, 10:30 PM IST: phone_launches.json did not exist yet).
for f in drafts state.json posted.log phone_launches.json ai_news.json youtube_token.enc stock_used.json; do [ -e "$f" ] && git add -A "$f"; done
git diff --cached --quiet && exit 0
git commit -qm "bot: $1 $(date -u +%FT%TZ)"
for i in 1 2 3 4; do git pull -q --rebase && git push -q && exit 0; sleep $((i*5)); done
exit 1
