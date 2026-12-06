#!/usr/bin/env python3
"""TEST ONLY (test-ai-visuals.yml): make reel pictures with a free, local open model instead of stock footage.

Open-Generative-AI (github.com/Anil-matcha/Open-Generative-AI) is a studio UI: its cloud models run on the paid
MuAPI service, and its free "Local" mode runs stable-diffusion.cpp (sd-cli) with open weights such as Z-Image-Turbo.
This script uses that same free engine on the GitHub Actions CPU, so it costs nothing but Actions minutes.
Nothing in the live bot imports it (Sagar asked for a test version first, 2026-12-06).

Usage: python pipeline/ai_local_test.py SCENES_JSON OUT_DIR
Env: SD_CLI (path to sd-cli), AI_MODEL (z-image | sdxl-turbo), MODELS (folder with the weights),
     BUDGET_MIN (stop making new pictures after this many minutes; the rest of the reel keeps stock footage).
Writes OUT_DIR/i{N}.jpg per scene (the names make_story.py looks for) and OUT_DIR/ai_times.json.
"""
import json, os, subprocess, sys, time

STYLE_PRE = "Wide angle documentary photo in bright natural light, everything sharp and in focus: "
STYLE = (". Realistic, crisp fine detail, rich colours, vertical 9:16 composition. "
         "No text, no letters, no logos, no watermarks.")
W, H = 512, 896  # generated small (CPU), then make_story's FSRCNN 2x upscale + lanczos takes it to 1080x1920


def cmd(model, prompt, out, seed):
    m, sd = os.environ.get("MODELS", "models"), os.environ.get("SD_CLI", "sd-cli")
    common = ["-p", prompt, "-o", out, "-W", str(W), "-H", str(H), "--seed", str(seed), "-t", str(os.cpu_count() or 4)]
    if model == "z-image":
        return [sd, "--diffusion-model", f"{m}/z_image_turbo.gguf", "--vae", f"{m}/ae.safetensors",
                "--llm", f"{m}/qwen3_4b.gguf", "--cfg-scale", "1.0", "--steps", "8"] + common
    if model == "sdxl-turbo":
        return [sd, "-m", f"{m}/sdxl_turbo.safetensors", "--vae", f"{m}/sdxl_vae.safetensors",
                "--cfg-scale", "1.0", "--steps", "4", "--sampling-method", "euler_a"] + common
    raise SystemExit("unknown AI_MODEL " + model)


def main():
    scenes = [s for s in json.load(open(sys.argv[1])) if s.get("line", "").strip()]
    out = sys.argv[2]
    os.makedirs(out, exist_ok=True)
    model = os.environ.get("AI_MODEL", "z-image")
    budget = float(os.environ.get("BUDGET_MIN", "40")) * 60
    start, times = time.time(), []
    for i, s in enumerate(scenes):
        if time.time() - start > budget:
            print(f"  time budget used: scenes {i}+ keep stock footage"); break
        prompt = STYLE_PRE + (s.get("prompt") or s["line"]).rstrip(". ") + STYLE
        png, jpg = os.path.join(out, f"ai{i}.png"), os.path.join(out, f"i{i}.jpg")
        t = time.time()
        r = subprocess.run(cmd(model, prompt, png, 1000 + i), capture_output=True, text=True)
        took = round(time.time() - t, 1)
        if r.returncode or not os.path.exists(png):
            print(f"  scene {i}: sd-cli failed ({r.returncode})\n{(r.stdout + r.stderr)[-1500:]}"); continue
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", png, "-q:v", "2", jpg], check=True)
        times.append({"scene": i, "seconds": took, "prompt": s.get("prompt")})
        print(f"  scene {i}: {took}s  {s.get('prompt', '')[:70]}", flush=True)
    json.dump({"model": model, "size": f"{W}x{H}", "images": times}, open(os.path.join(out, "ai_times.json"), "w"), indent=1)
    if not times:
        raise SystemExit("no AI pictures were made")


if __name__ == "__main__":
    main()
