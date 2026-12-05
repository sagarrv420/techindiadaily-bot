"""Diagnostics only: create Instagram REELS containers and upload, never publish."""
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish as p

def try_rupload(ig, path, label):
    data = open(path, "rb").read()
    r = p.call("POST", f"{ig['id']}/media", {"media_type": "REELS", "caption": "test", "share_to_feed": "false", "upload_type": "resumable"})
    time.sleep(20)
    ok, msg = p.upload_video(r["uri"], data)
    print(f"[{label}] {len(data)//1024} KB rupload: {'ok' if ok else 'failed'} {msg[:150]}", flush=True)
    if ok:
        for _ in range(40):
            st = p.call("GET", r["id"], {"fields": "status_code,status"})
            if st.get("status_code") in ("FINISHED", "ERROR"):
                break
            time.sleep(5)
        print(f"[{label}] container: {json.dumps(st)[:200]}", flush=True)
    else:
        print(f"[{label}] container: {json.dumps(p.container_status(r['id']))[:300]}", flush=True)

page = p.ids(); ig = page["instagram_business_account"]
eve = "drafts/2026-12-05-pm-1-india-pqc-encryption-alert/reel.mp4"
morning = "drafts/2026-12-05-1-iqoo-16s-india-launch/reel.mp4"
try_rupload(ig, morning, "morning reel (worked at 9 AM)")
small = "/tmp/eve-small.mp4"
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", eve, "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
                "-preset", "veryfast", "-crf", "26", "-maxrate", "3500k", "-bufsize", "7000k", "-r", "30",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart", small], check=True)
try_rupload(ig, small, "evening reel re-encoded")
try_rupload(ig, eve, "evening reel as is")
