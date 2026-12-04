#!/usr/bin/env python3
"""Generate an AI background image for each slide that has a "prompt" in spec.json.

Usage: python3 gen_images.py DRAFT_DIR/spec.json DRAFT_DIR
Providers (IMAGE_PROVIDER = gemini | pollinations | auto, default auto):
  gemini       needs env GEMINI_API_KEY (billing on).
  pollinations free, no key; needs host image.pollinations.ai allowed in the network settings.
  auto         gemini if GEMINI_API_KEY is set, else pollinations.
If a provider fails, render.js falls back to the built-in gradient + icon design.
Writes DRAFT_DIR/bg-N.png, which render.js picks up automatically. Never prints the key.
"""
import base64, json, os, sys, urllib.parse, urllib.request, urllib.error

KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
STYLE = (" Vertical 4:5 composition, cinematic lighting, rich saturated colours, high detail, "
         "editorial magazine look, leave the lower half darker and uncluttered for text overlay. "
         "No text, no letters, no logos, no watermarks.")

def gen(prompt, path):
    body = {"contents": [{"parts": [{"text": prompt + STYLE}]}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "4:5"}}}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        print(f"  image API error {e.code}: {e.read().decode(errors='replace')[:300]}"); return False
    for part in data.get("candidates", [{}])[0].get("content", {}).get("parts", []):
        inline = part.get("inlineData") or part.get("inline_data")
        if inline:
            open(path, "wb").write(base64.b64decode(inline["data"])); return True
    print("  no image in response"); return False

def gen_pollinations(prompt, path, tries=6):
    import time
    for t in range(tries):
        if _poll_once(prompt, path): return True
        time.sleep(15 * (t + 1))
    return False

def _poll_once(prompt, path):
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt + STYLE)
           + "?width=1080&height=1350&nologo=true&model=flux&seed=" + str(abs(hash(prompt)) % 100000))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "selfpost"}), timeout=180) as r:
            data = r.read()
    except Exception as e:
        print(f"  pollinations error: {e}"); return False
    if len(data) < 10000: print("  pollinations returned no image"); return False
    open(path, "wb").write(data); return True

def main():
    spec_path, out = sys.argv[1], sys.argv[2]
    prov = os.environ.get("IMAGE_PROVIDER", "auto")
    if prov == "auto": prov = "gemini" if KEY else "pollinations"
    if prov == "none":
        print("IMAGE_PROVIDER=none: no AI backgrounds."); return
    if prov == "gemini" and not KEY:
        print("GEMINI_API_KEY not set: skipping AI images."); return
    fn = gen if prov == "gemini" else gen_pollinations
    print(f"image provider: {prov}")
    slides = json.load(open(spec_path))["slides"]
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import stock
    used = set()
    for i, s in enumerate(slides, 1):
        p = os.path.join(out, f"bg-{i}.png")
        if s.get("search") and stock.photo(s["search"], p + ".jpg", used, 1080, 1350):  # HD stock photo first
            from PIL import Image
            Image.open(p + ".jpg").convert("RGB").save(p); os.remove(p + ".jpg")
            try:
                from make_short import upscale
                upscale(p)
            except Exception as e:
                print("  upscale skipped:", e)
            print(f"slide {i}: stock photo"); continue
        if s.get("prompt"):
            p = os.path.join(out, f"bg-{i}.png")
            print(f"slide {i}: generating..."); ok = fn(s["prompt"], p)
            print(f"  {'saved ' + p if ok else 'skipped'}")
            if ok:
                try:  # free images are small: AI 2x upscale + sharpen (same as the reels)
                    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                    from make_short import upscale
                    upscale(p)
                except Exception as e:
                    print("  upscale skipped:", e)

if __name__ == "__main__":
    main()
