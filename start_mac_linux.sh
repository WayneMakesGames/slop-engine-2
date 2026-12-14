#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 &>/dev/null; then
  echo "[ERROR] python3 not found. Install Python 3.10+ first."
  exit 1
fi

if ! command -v ffmpeg &>/dev/null; then
  echo "[ERROR] ffmpeg not found. Install with: brew install ffmpeg (Mac) or sudo apt install ffmpeg (Linux)"
  exit 1
fi

if [ ! -f ".env" ]; then
  echo "DEEPSEEK_API_KEY=" > .env
fi

pip3 install -q -r requirements.txt
echo "Starting AI Video Studio V2.0 at http://127.0.0.1:8000"
(sleep 2 && (open "http://127.0.0.1:8000" 2>/dev/null || xdg-open "http://127.0.0.1:8000" 2>/dev/null || true)) &
python3 -m uvicorn server:app --host 127.0.0.1 --port 8000
