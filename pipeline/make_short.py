#!/usr/bin/env python3
"""Build a faceless short (Reel / YouTube Short) from DRAFT_DIR/scenes.json.

scenes.json: [{"line": "one narration sentence", "prompt": "image prompt for this sentence"}, ...]  (6-8 scenes)
Per scene: AI voice line (edge-tts) -> full-screen AI image (Pollinations, 1080x1920) with slow zoom ->
big centred captions in 2-3 word chunks. Varied transitions, word-by-word highlighted captions (Montserrat/Anton),
hook title, progress bar, music bed under the voice, logo watermark.
Writes DRAFT_DIR/reel.mp4. Falls back to the slide images if an AI image can't be made.

Usage: python3 make_short.py DRAFT_DIR
Env: REEL_VOICE (default en-IN-NeerjaNeural), IMAGE_PROVIDER (pollinations|none)
"""
import glob, json, os, random, re, subprocess, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(HERE, "..", "bot"))
import digits  # noqa: E402
VOICE = os.environ.get("REEL_VOICE", "en-IN-NeerjaNeural")
RATE = os.environ.get("REEL_RATE", "+18%")  # brisk news-reader pace: fits ~65-75 words in under 30 s
FPS = 30
STYLE_PRE = "Wide angle documentary photo shot at f/11 in bright natural light, everything sharp and in focus: "
STYLE = (". Deep depth of field, crisp fine detail, realistic, rich colours, vertical 9:16. No bokeh, no blur. "
         "Absolutely no text, no writing, no letters, no numbers, no signs, no paper documents, no logos, no watermarks.")


def sh(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(" ".join(cmd[:3]) + ": " + r.stderr[-400:])
    return r.stdout


def duration(p):
    return float(json.loads(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", p]))["format"]["duration"])


def tts(text, out):
    """Free neural voice (edge-tts). Retries, then falls back to another Indian-English voice."""
    proxy = ["--proxy", os.environ["HTTPS_PROXY"]] if os.environ.get("HTTPS_PROXY") else []
    for voice in [VOICE, VOICE, VOICE, "en-IN-NeerjaExpressiveNeural", "en-IN-NeerjaNeural"]:
        if os.path.exists(out):
            os.remove(out)
        r = subprocess.run(["edge-tts", *proxy, "--voice", voice, "--rate", RATE, "--text", text, "--write-media", out],
                           capture_output=True, text=True)
        try:
            if r.returncode == 0 and duration(out) > 0.3:
                trim_silence(out)
                return
        except Exception:
            pass
        time.sleep(3)
    raise RuntimeError("voice failed: " + r.stderr[-300:])


def trim_silence(path):
    """Cut the dead air edge-tts leaves at both ends (~0.2-0.4 s per line), so more facts fit in 30 s."""
    tmp = path + ".trim.mp3"
    try:
        sh(["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-af",
            "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
            "silenceremove=start_periods=1:start_threshold=-45dB,areverse,adelay=60:all=1", tmp])
        if duration(tmp) > 0.3:
            os.replace(tmp, path)
    except Exception as e:
        print("  trim skipped:", e)


def ai_image(prompt, out, tries=8):
    if os.environ.get("IMAGE_PROVIDER", "pollinations") == "none":
        return False
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(STYLE_PRE + prompt.rstrip(". ") + STYLE)
           + f"?width=1080&height=1920&nologo=true&model=flux&seed={random.randint(1, 99999)}")
    for t in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "techindiadaily-bot"}), timeout=180) as r:
                data = r.read()
            if len(data) > 10000:
                open(out, "wb").write(data); return True
        except Exception as e:
            print("  image error:", e)
        time.sleep(10 + 6 * t)  # the free tier asks for ~10 s between requests when busy
    return False


def upscale(path):
    """AI 2x upscale (FSRCNN via OpenCV, ~1 s per image on CPU) + light sharpening. Free images come in at
    576x1024, so without this they look soft once stretched to 1080x1920."""
    try:
        import cv2
        img = cv2.imread(path)
        if img is None or img.shape[1] >= 1080:
            return
        sr = cv2.dnn_superres.DnnSuperResImpl_create()
        sr.readModel(os.path.join(HERE, "models", "FSRCNN_x2.pb"))
        sr.setModel("fsrcnn", 2)
        up = sr.upsample(img)
        blur = cv2.GaussianBlur(up, (0, 0), 1.2)
        up = cv2.addWeighted(up, 1.45, blur, -0.45, 0)  # unsharp mask
        cv2.imwrite(path, up, [cv2.IMWRITE_JPEG_QUALITY, 95])
    except Exception as e:
        print("  upscale skipped:", e)


def chunks(line, size=3):
    words = line.split()
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= size or re.search(r"[,.!?;:]$", w):
            out.append(" ".join(cur)); cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def caption_parts(line):
    """The caption chunks of one line of voice, [[(word, letters spoken)]]: numbers in digits, timed by how long they take to say."""
    words = [(w, n) for w, n in ((ass_esc(w).upper(), n) for w, n in digits.timed_words(line)) if w]
    out = []
    for p in chunks(" ".join(w for w, _ in words)):
        out.append(words[:len(p.split())])
        words = words[len(p.split()):]
    return out


def ass_time(t):
    h, rem = divmod(t, 3600); m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


HL = "&H0033D2FF"   # highlight colour (yellow-orange, BGR)
FONTS = os.path.join(HERE, "..", "brand", "fonts")
T = 0.35                 # transition length (s)
MAX_LEN = 29.5           # reels stay under 30 s (framework rule)
END = 1.6                # closing card length (s)
ENDCARD = os.path.join(HERE, "..", "brand", "endcard.png")
TRANSITIONS = ["slideleft", "zoomin", "smoothup", "circleopen", "wiperight", "slideup", "radial", "fadeblack"]


def ass_esc(t):
    """Safe for ASS text; drops emojis/symbols the brand fonts can't draw (they show as boxes), keeps ₹."""
    t = "".join(c for c in t if c == "₹" or ord(c) < 0x2000 or 0x2010 <= ord(c) <= 0x2027)
    return " ".join(t.replace("{", "(").replace("}", ")").replace("\\", "/").replace("\n", " ").split())


def highlight(txt):
    """Upper-case fact line; numbers / ₹ / % words in the highlight colour (or the second half if there are none)."""
    words = ass_esc(txt).upper().split()
    hot = [bool(re.search(r"[0-9₹%$]", w)) for w in words]
    if not any(hot):
        hot = [i >= (len(words) + 1) // 2 for i in range(len(words))] if len(words) > 2 else [False] * len(words)
    return " ".join(("{\\c" + HL + "&}" + w + "{\\c&H00FFFFFF&}") if h else w for w, h in zip(words, hot))


def cards(scenes, hook):
    """On-screen fact card per scene (top third, under the logo): ALL-CAPS kicker pill + big fact line (numbers
    highlighted) + one detail line that adds information the voice doesn't say. Scene 1 shows the hook from frame 1."""
    ev, t0 = [], 0.0
    n = len(scenes)
    mid = [i for i in range(1, n - 1) if scenes[i].get("fact")]  # numbered fact scenes ("2/5 INDIA PRICE")
    for i, s in enumerate(scenes):
        fact = hook if (i == 0 and hook) else s.get("fact", "")  # the hook always opens the reel
        if fact:
            kick = ass_esc(s.get("kicker") or ("BREAKING" if i == 0 else "")).upper()
            if kick in ("THE HOOK", "HOOK"):  # the writer sometimes labels the hook literally
                kick = "BREAKING"
            if i in mid and len(mid) > 2:
                kick = f"{mid.index(i) + 1}/{len(mid)}  {kick}".strip()
            start = t0 if i == 0 else t0 + 0.12
            end = t0 + s["dur"]
            big = i == 0
            # the hook is fully on screen from frame 1 (no fade or zoom-in); later cards pop in
            pop = "" if big else "{\\fad(160,0)\\fscx90\\fscy90\\t(0,160,\\fscx100\\fscy100)}"
            if kick:
                ev.append(f"Dialogue: 2,{ass_time(start)},{ass_time(end)},Kick,,0,0,0,,{{\\pos(540,305)\\fad({0 if big else 160},0)}}{kick}")
            txt = highlight(fact)
            if not big and len(fact) > 22:  # long fact lines: a bit smaller so they stay on 2 lines
                txt = "{\\fs" + str(104 if len(fact) <= 32 else 92) + "}" + txt
            det = ass_esc(s.get("detail", ""))
            if det:
                txt += "\\N{\\fs24}\\N{\\fnMontserrat ExtraBold\\fs60\\bord6\\shad3\\fsp0\\c&H00FFFFFF&}" + det
            ev.append(f"Dialogue: 1,{ass_time(start)},{ass_time(end)},{'Hook' if big else 'Fact'},,0,0,0,,{{\\pos(540,390)}}{pop}{txt}")
        t0 += s["dur"]
    return ev


def captions(scenes, path, hook=""):
    """Fact cards (top) + word-by-word 'karaoke' captions (lower middle): 3-word chunks, spoken word highlighted + pop."""
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Montserrat Black,92,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,8,4,5,90,90,0,1
Style: Kick,Montserrat Black,44,&H00101010,&H00101010,&H0033D2FF,&H0033D2FF,0,0,0,0,100,100,3,0,3,14,0,8,80,80,0,1
Style: Hook,Anton,156,&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,0,0,0,0,100,100,1,0,1,9,6,8,60,60,0,1
Style: Fact,Anton,128,&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,0,0,0,0,100,100,1,0,1,8,5,8,70,70,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev, t0 = cards(scenes, hook), 0.0
    for i, s in enumerate(scenes):
        parts = caption_parts(s["line"])
        total_chars = sum(n for p in parts for _, n in p) or 1
        t = t0 + 0.06
        speak = s.get("voice", s["dur"] - 0.2) - 0.06
        for p in parts:
            cd = speak * sum(n for _, n in p) / total_chars
            words = [w for w, _ in p]
            wt = t
            for k, (_, n) in enumerate(p):
                wd = speak * n / total_chars
                shown = " ".join(("{\\c" + HL + "&}" + x + "{\\c&H00FFFFFF&}") if j == k else x for j, x in enumerate(words))
                pop = "{\\pos(540,1300)\\fscx88\\fscy88\\t(0,90,\\fscx104\\fscy104)\\t(90,160,\\fscx100\\fscy100)}" if k == 0 \
                    else "{\\pos(540,1300)}"
                ev.append(f"Dialogue: 0,{ass_time(wt)},{ass_time(wt + wd)},Cap,,0,0,0,,{pop}{shown}")
                wt += wd
            t += cd
        t0 += s["dur"]
    open(path, "w").write(head + "\n".join(ev) + "\n")


def shade(path):
    """Full-frame dark gradient (top third for the fact card, soft band behind the captions) so the text
    stays readable over bright footage. Returns False if Pillow is missing."""
    try:
        from PIL import Image
    except ImportError:
        return False
    col = []
    for y in range(1920):  # light touch: the footage stays bright and colourful, the text has its own outline
        a = 120 * (1 - max(0, y - 200) / 600) ** 1.6 if y < 800 else 0.0
        a = max(a, 70 * max(0.0, 1 - abs(y - 1300) / 200))
        col.append(int(a))
    alpha = Image.new("L", (1, 1920))
    alpha.putdata(col)
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 255))
    img.putalpha(alpha.resize((1080, 1920)))
    img.save(path)
    return True


HOOK = ""


def main():
    global HOOK
    d = sys.argv[1]
    scenes = json.load(open(os.path.join(d, "scenes.json")))
    hook_file = os.path.join(d, "hook.txt")
    HOOK = open(hook_file).read().strip() if os.path.exists(hook_file) else ""
    spec_file = os.path.join(d, "spec.json")
    if not HOOK and os.path.exists(spec_file):  # fall back to the post title, max 6 words
        HOOK = " ".join(json.load(open(spec_file)).get("title", "").split()[:6])
    work = os.path.join(d, "short")
    os.makedirs(work, exist_ok=True)
    slides = sorted(glob.glob(os.path.join(d, "slide-*.png")) + glob.glob(os.path.join(d, "bg-*.png")))

    # 1. voice per scene (exact timing); speed up slightly if the reel would run past MAX_LEN
    for i, s in enumerate(scenes):
        tts(s["line"], os.path.join(work, f"a{i}.mp3"))
    raw = [duration(os.path.join(work, f"a{i}.mp3")) for i in range(len(scenes))]
    budget = MAX_LEN - (END if os.path.exists(ENDCARD) else 0) - 0.25 * len(scenes)
    if sum(raw) > budget:
        f = min(sum(raw) / budget, 1.2)
        print(f"  voice {sum(raw):.1f}s > {budget:.1f}s budget, speeding up x{f:.2f}")
        for i in range(len(scenes)):
            a = os.path.join(work, f"a{i}.mp3")
            sh(["ffmpeg", "-y", "-loglevel", "error", "-i", a, "-af", f"atempo={f:.3f}", a + ".tmp.mp3"])
            os.replace(a + ".tmp.mp3", a)
    raw = [duration(os.path.join(work, f"a{i}.mp3")) for i in range(len(scenes))]
    end_len = END if os.path.exists(ENDCARD) else 0
    # still too long (script over ~65 words)? tighten the pauses, then shorten the closing card (min 1 s)
    pad = max(0.06, min(0.25, (MAX_LEN - end_len - sum(raw)) / len(scenes)))
    if end_len and sum(raw) + pad * len(scenes) + end_len > MAX_LEN:
        end_len = max(1.0, MAX_LEN - sum(raw) - pad * len(scenes))
    for i, s in enumerate(scenes):
        s["dur"], s["voice"] = round(raw[i] + pad, 2), raw[i]
    # 2. visual per scene: stock HD video clip -> stock HD photo -> AI image -> slide (stock = Pixabay/Pexels)
    sys.path.insert(0, HERE)
    import stock
    used = set()
    for i, s in enumerate(scenes):
        clip, img = os.path.join(work, f"v{i}.mp4"), os.path.join(work, f"i{i}.jpg")
        q = s.get("search", "")
        q = re.sub(r"\bsatellite dish\b", "satellite antenna", q, flags=re.I)  # "dish" returns food clips
        if os.path.exists(clip) or (not os.path.exists(img) and stock.video(q, s["dur"] + T, clip, used)):
            s["clip"] = clip; continue
        if not os.path.exists(img) and stock.photo(q, img, used):
            upscale(img); s["img"] = img; s["stock"] = True; continue
        if not (os.path.exists(img) or ai_image(s.get("prompt") or s["line"], img)):
            src = slides[i % len(slides)] if slides else None
            if not src:
                raise RuntimeError("no image for scene %d" % i)
            sh(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vf",
                "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920", img])
        upscale(img)
        s["img"] = img
    # 3. video per scene: slow zoom (alternating in/out); each but the last is T longer for the transition.
    #    The same branded closing card (brand/endcard.png) is added at the end.
    vids = scenes + ([{"img": ENDCARD, "dur": round(end_len, 2), "end": True}] if end_len else [])
    N = len(vids)
    for i, s in enumerate(vids):
        frames = int((s["dur"] + (T if i < N - 1 else 0)) * FPS)
        out = os.path.join(work, f"s{i}.mp4")
        if s.get("clip"):  # real footage: fill 9:16, loop if the clip is shorter than the scene
            sh(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", s["clip"], "-an", "-vf",
                f"scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,fps={FPS},"
                f"eq=contrast=1.04:saturation=1.1,format=yuv420p", "-frames:v", str(frames),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out])
            continue
        if s.get("end"):
            vf = f"scale=1080:1920,zoompan=z='min(1+0.0008*on,1.05)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={FPS},format=yuv420p"
        else:
            z = "min(1+0.0006*on,1.12)" if i % 2 == 0 else "max(1.12-0.0006*on,1.0)"
            crop = "" if s.get("stock") else "crop=iw:ih*0.94:0:0,"  # AI images: cut the provider's bottom watermark strip
            vf = (f"{crop}scale=2160:3840:force_original_aspect_ratio=increase:flags=lanczos,crop=2160:3840,"
                  f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={FPS},"
                  f"eq=contrast=1.06:saturation=1.15,unsharp=5:5:0.6,format=yuv420p")
        sh(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", s["img"], "-vf", vf, "-frames:v", str(frames),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", os.path.join(work, f"s{i}.mp4")])
    # 4. voice track (scene lines padded to exact scene lengths)
    spoken = sum(s["dur"] for s in scenes)
    total = sum(s["dur"] for s in vids)
    with open(os.path.join(work, "alist.txt"), "w") as f:
        for i, s in enumerate(scenes):
            padded = os.path.join(work, f"p{i}.wav")
            sh(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(work, f"a{i}.mp3"), "-af", f"apad=whole_dur={s['dur']}",
                "-ar", "48000", "-ac", "2", padded])
            f.write(f"file '{os.path.abspath(padded)}'\n")
    sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(work, "alist.txt"), os.path.join(work, "voice.wav")])
    ass = os.path.join(work, "caps.ass")
    captions(scenes, ass, hook=HOOK)
    # 5. one pass: transitions, logo, progress bar, captions, voice + music
    music = glob.glob(os.path.join(HERE, "music", "*.mp3"))
    logo = os.path.join(HERE, "..", "brand", "watermark.png")
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for i in range(N):
        cmd += ["-i", os.path.join(work, f"s{i}.mp4")]
    cmd += ["-i", os.path.join(work, "voice.wav"), "-i", logo]
    vi, li = N, N + 1
    shade_png = os.path.join(work, "shade.png")
    has_shade = shade(shade_png)
    if has_shade:
        cmd += ["-loop", "1", "-i", shade_png]
    mi = N + 2 + (1 if has_shade else 0)  # music input index
    fc, last, off = [], "0:v", 0.0
    for i in range(1, N):
        off += vids[i - 1]["dur"]
        tr = "fade" if vids[i].get("end") else TRANSITIONS[(i - 1) % len(TRANSITIONS)]
        fc.append(f"[{last}][{i}:v]xfade=transition={tr}:duration={T}:offset={off:.2f}[x{i}]")
        last = f"x{i}"
    # small logo top-left (Instagram's buttons and caption cover the bottom-right), hidden on the closing card
    if has_shade:  # darken behind the text while it is on screen (not on the closing card)
        fc.append(f"[{N + 2}:v]format=rgba[sh];[{last}][sh]overlay=0:0:shortest=1:enable='lt(t,{spoken:.2f})'[xs]")
        last = "xs"
    fc.append(f"[{li}:v]scale=120:-1,format=rgba,colorchannelmixer=aa=0.9[lg];[{last}][lg]overlay=40:60:enable='lt(t,{spoken:.2f})'[vl]")
    fc.append(f"color=c=0xFFD233:s=1080x14:r={FPS}[bar];[vl][bar]overlay=x='-W+W*t/{total:.2f}':y=H-14:shortest=1[vb]")
    fc.append(f"[vb]subtitles='{ass}':fontsdir='{FONTS}'[v]")
    if music:
        bed, start = stock.pick_music(sorted(music))  # rotate beds + random start (Sagar, 2026-12-08: no repeats)
        cmd += ["-stream_loop", "-1", "-ss", str(start), "-i", bed]
        fc.append(f"[{vi}:a]apad=whole_dur={total:.2f},volume=1.5[vo];[{mi}:a]volume=0.16,afade=t=out:st={total - 0.8:.2f}:d=0.8[m];"
                  "[vo][m]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        fc.append(f"[{vi}:a]apad=whole_dur={total:.2f},volume=1.5[a]")
    cmd += ["-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(FPS), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", os.path.join(d, "reel.mp4")]
    sh(cmd)
    json.dump([{k: v for k, v in s.items() if k not in ("img", "clip", "stock", "voice")} for s in scenes], open(os.path.join(d, "scenes.json"), "w"), indent=1)
    print(f"short: {os.path.join(d, 'reel.mp4')} {total:.1f}s, {len(scenes)} scenes + closing card")


if __name__ == "__main__":
    main()
