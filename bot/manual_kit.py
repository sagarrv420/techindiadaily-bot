"""Send Sagar everything to post one reel by hand: the video, the Instagram caption and the YouTube title,
description and tags, each in its own Telegram message so it copies cleanly (Sagar, 2026-12-06: Instagram's upload
server refused the 9 AM reel 10 times, "I will post manually").

  python bot/manual_kit.py DRAFT_ID
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pipeline"))
from common import load_state, owner, say, tg  # noqa: E402
import youtube  # noqa: E402

draft_id = sys.argv[1].strip().strip("/").split("/")[-1]
d = os.path.join(HERE, "..", "drafts", draft_id)
video = os.path.join(d, "reel.mp4")
if not os.path.exists(video):
    sys.exit(f"{video} not found")
chat = owner(load_state())
caption = open(os.path.join(d, "caption.txt")).read().strip()
title, desc, tags = youtube.shorts_text(d)

say(chat, "📲 Post this reel by hand. The bot won't post it, so there will be no double post.\n\n"
          "1. Save the video below to your phone.\n"
          "2. Instagram: + → Reel → pick the video → paste the INSTAGRAM CAPTION.\n"
          "3. YouTube: + → Upload a video → paste the YOUTUBE TITLE and DESCRIPTION.\n\n"
          "Each part comes in its own message: press and hold it → Copy.")
tg("sendVideo", {"chat_id": chat, "caption": "🎬 Reel video (save it: ⋮ → Save to Gallery)", "supports_streaming": "true"},
   files={"video": video}, timeout=300)
for head, text in (("⬇️ INSTAGRAM CAPTION", caption), ("⬇️ YOUTUBE TITLE", title),
                   ("⬇️ YOUTUBE DESCRIPTION", desc), ("⬇️ YOUTUBE TAGS (optional, under Show more → Tags)", ", ".join(tags))):
    say(chat, head)
    say(chat, text)
print("Manual kit sent for", draft_id)
