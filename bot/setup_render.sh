#!/usr/bin/env bash
# Install what slide rendering needs (only run when a draft is made, to keep quick polls cheap).
set -e
sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg fonts-noto-color-emoji fonts-inter >/dev/null || true
python3 -m pip install -q edge-tts pillow "opencv-contrib-python-headless==4.10.0.84" || true
npm install --no-save --silent playwright@1.49.1
npx playwright install --with-deps chromium >/dev/null
touch .render-ready
