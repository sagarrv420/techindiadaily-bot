#!/usr/bin/env python3
"""Turn a draft's slides into a vertical Reel (1080x1920, H.264/AAC, crossfades).

Usage: python3 make_reel.py DRAFT_DIR   -> writes DRAFT_DIR/reel.mp4
Sound (all optional, all free):
  - Narrator: if DRAFT_DIR/narration.txt exists and edge-tts is installed, an AI voice reads it
    (voice: REEL_VOICE, default en-IN-NeerjaNeural) and subtitles are burned in. Slide timing follows the voice.
  - Music: if pipeline/music/*.mp3 exists (royalty-free tracks you add), one is mixed in quietly.
  - Otherwise silent audio.
"""
import glob, json, os, random, re, subprocess, sys

FADE, BG = 0.5, "0x0B1120"
VOICE = os.environ.get("REEL_VOICE", "en-IN-NeerjaNeural")


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                         capture_output=True, text=True).stdout
    return float(json.loads(out)["format"]["duration"])


def narrate(d):
    """Return (voice.mp3, subs.srt) or (None, None)."""
    txt = os.path.join(d, "narration.txt")
    if not os.path.exists(txt) or not open(txt).read().strip():
        return None, None
    mp3, srt = os.path.join(d, "voice.mp3"), os.path.join(d, "voice.srt")
    r = subprocess.run(["edge-tts", "--voice", VOICE, "--rate", "+8%", "-f", txt,
                        "--write-media", mp3, "--write-subtitles", srt], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(mp3):
        print("narration failed, continuing without voice:", r.stderr[-300:]); return None, None
    return mp3, srt if os.path.exists(srt) else None


def vtt_to_srt(path):
    """edge-tts may write WebVTT; ffmpeg's subtitles filter reads both, but normalise to SRT."""
    s = open(path).read()
    if s.startswith("WEBVTT"):
        s = re.sub(r"^WEBVTT.*?\n\n", "", s, flags=re.S).replace(".", ",", 0)
        blocks = [b for b in s.strip().split("\n\n") if "-->" in b]
        out = []
        for i, b in enumerate(blocks, 1):
            lines = [l for l in b.splitlines() if "-->" in l or (l and not l.isdigit())]
            t = lines[0].replace(".", ",")
            out.append(f"{i}\n{t}\n" + "\n".join(lines[1:]))
        open(path, "w").write("\n\n".join(out) + "\n")
    return path


def main():
    d = sys.argv[1]
    slides = sorted(glob.glob(os.path.join(d, "slide-*.png")), key=lambda p: int(p.rsplit("-", 1)[1][:-4]))
    if not slides:
        sys.exit("no slides")
    n = len(slides)
    voice, srt = narrate(d)
    total = max(duration(voice) + 0.8, 12.0) if voice else 18.5
    per = (total + (n - 1) * FADE) / n

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for s in slides:
        cmd += ["-loop", "1", "-t", f"{per:.2f}", "-framerate", "30", "-i", s]
    music = glob.glob(os.path.join(os.path.dirname(__file__), "music", "*.mp3"))
    ins = n
    if voice:
        cmd += ["-i", voice]; vi = ins; ins += 1
    if music:
        cmd += ["-stream_loop", "-1", "-i", random.choice(music)]; mi = ins; ins += 1
    if not voice and not music:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]; si = ins; ins += 1

    f = [f"[{i}:v]scale=1080:1350,pad=1080:1920:0:285:color={BG},setsar=1,format=yuv420p[v{i}]" for i in range(n)]
    last = "v0"
    for i in range(1, n):
        f.append(f"[{last}][v{i}]xfade=transition=fade:duration={FADE}:offset={i * (per - FADE):.2f}[x{i}]")
        last = f"x{i}"
    if srt:
        style = ("FontName=Inter,Fontsize=11,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                 "BackColour=&H99000000,BorderStyle=3,Outline=6,Shadow=0,Alignment=2,MarginV=10")
        f.append(f"[{last}]subtitles='{vtt_to_srt(srt)}':force_style='{style}'[vs]"); last = "vs"
    if voice and music:
        f.append(f"[{mi}:a]volume=0.12[m];[{vi}:a]adelay=400|400,volume=1.6[vo];[vo][m]amix=inputs=2:duration=longest:normalize=0[am]")
    elif voice:
        f.append(f"[{vi}:a]adelay=400|400,volume=1.6[am]")
    elif music:
        f.append(f"[{mi}:a]volume=0.35[am]")
    else:
        f.append(f"[{si}:a]anull[am]")
    f.append(f"[am]afade=t=out:st={total - 1:.2f}:d=1[a]")
    cmd += ["-filter_complex", ";".join(f), "-map", f"[{last}]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", "30", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", os.path.join(d, "reel.mp4")]
    subprocess.run(cmd, check=True)
    print("reel:", os.path.join(d, "reel.mp4"), f"{total:.1f}s", "voice" if voice else "", "music" if music else "")


if __name__ == "__main__":
    main()
