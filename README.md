# Slop Engine 2

Local, end-to-end **cinematic pixel-art Shorts** pipeline. Give it a topic and it writes the
script, narrates it, paints one locked-style pixel frame per spoken sentence, and renders a
**1080×1920 @ 60 fps** vertical MP4 whose scene cuts land on the narrator's exact words.

No stock photos, no scraped images, and **no procedural code-drawn fallback** — every frame is
real AI pixel art in a **Dead Cells / Octopath Traveler** direction (realistic human anatomy,
expressive faces, detailed clothing folds, chiaroscuro rim light, hue-shifted shading),
downsampled with LANCZOS to a **432×768** logical grid (128×128 for isolated sprites) and
quantized to **64 adaptive colours with dithering off**, then nearest-upscaled to 1080×1920 so
shading stays in crisp cel-shaded clusters instead of Floyd–Steinberg speckles.

Built with FastAPI + a single-page Alpine/Tailwind studio UI, DeepSeek for text, edge-tts for
voice, FFmpeg for the render.

---

## Pipeline

```
topic ──► DeepSeek script (facts-grounded, anti-clanker wash)
      ──► Pass 1  plan_concept_art : locked cast + environment "visual DNA" + seeds
      ──► literal per-sentence beats (one filmable frame per spoken sentence)
      ──► edge-tts voice  +  WordBoundary timestamps (absolute, ms-precise)
      ──► beat durations solved so each xfade ENDS on that sentence's first word
      ──► art tiers: Colab GPU (optional) → pixel-art HF Space
      │               → Cloudflare flux-1-schnell (steps 6)
      │               → keyless Pollinations flux 540×960
      ──► LANCZOS 432×768 → 64-colour adaptive, no dither → 1080×1920 nearest
      ──► FFmpeg: calm camera (≤1.04× push / 1.04× pan), dissolve|smoothleft|fadeblack|wipeleft,
          h264 yuv420p tv-range, 60 fps, AAC narration, captions, music
```

**Cut timing.** With an xfade overlap of `XFADE_DUR`, the transition into beat *i* runs
`[starts[i] − xfade, starts[i]]`. Solving for every transition to *end* on `starts[i]` gives
`d0 = starts[1]`, `d_i = starts[i+1] − starts[i] + xfade`, and the last clip runs to the true
voice end — so the stitched timeline is exactly as long as the narration and no scene ever
drifts early. WordBoundary stamps are absolute in the mp3 and the voice is mixed at `t=0`, so
the stamps are used verbatim (never rebased).

**Short scripts.** Scripts under 80 words get exactly one literal beat per spoken sentence
(the model's staging is re-applied with `_restage`), which keeps 1 sentence = 1 frame = 1 cut.

## Features

- 2-pass director with a locked cast/environment bible so every frame looks like the same world.
- Dead Cells / Octopath Traveler art direction baked into every prompt: high-detail 32-bit pixel
  art, realistic human anatomy and expressive faces, clothing folds, dramatic chiaroscuro rim
  lighting, hue-shifted shading — explicitly **not** minecraft, voxel, blocky or chibi.
- Crisp pixel clusters: 432×768 LANCZOS downsample → adaptive 64-colour quantize with dithering
  **off** → 1080×1920 nearest upscale, so anatomy and shading survive.
- Calm, modern camera language: 1.04× slow push-ins/pull-outs/pans, and a 2px `micro_shake`
  capped at 0.2 s instead of hard shake. No speed lines, no punch-ins.
- Transitions restricted to `dissolve`, `smoothleft`, `fadeblack`, `wipeleft`.
- WordBoundary-exact cut points (verified to 0.000 s drift against real edge-tts output).
- Four real art tiers (optional Colab GPU, pixel-art HF Space, Cloudflare, Pollinations) with a
  hard failure when all are unavailable — no procedural placeholder, no cast/storyboard sprite
  library, no stock/photo scraping.
- AI editor: natural-language edits ("bigger captions", "quieter music", "restyle captions")
  are applied and the video is re-rendered.
- Voice picking, caption styling, music/ambience mixing, per-project state in `projects/`.
- 9-check end-to-end test that renders and probes a real MP4.

## Requirements

- Python **3.10+**
- **FFmpeg** (with `ffprobe`) on `PATH`
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Linux: `sudo apt install ffmpeg`
- A DeepSeek API key
- Optional: a Colab GPU share URL for the SDXL + pixel-art-xl LoRA notebook (Tier 0)
- Optional: free Cloudflare Workers AI credentials for `flux-1-schnell` (Tier 2)

## Quick start

### Windows

```bat
START_WINDOWS.bat
```

### macOS / Linux

```bash
chmod +x start_mac_linux.sh
./start_mac_linux.sh
```

### Manual

```bash
pip install -r requirements.txt
copy .env.example .env      # cp on macOS/Linux, then fill in DEEPSEEK_API_KEY
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. The first launch creates `.env` if missing; keys can also be
entered in the in-app **Settings** modal.

## Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | yes | Script, beats, concept bible, AI editor |
| `COLAB_PIXEL_URL` | no | Enable Tier 0: Colab GPU SDXL + pixel-art-xl LoRA Gradio share URL |
| `CF_ACCOUNT_ID` + `CF_API_TOKEN` | no | Enable Cloudflare `flux-1-schnell` (Tier 2, `steps: 6`) |
| `PIXEL_ART_HF_SPACES` | no | Comma-separated Tier 1 Space ids (default: requested ids first, then `primerz/pixel-art` and mirrors) |
| `PIXEL_ART_DISABLE_HF` | no | `1` disables the Tier 1 pixel-art Space (`PIXEL_ART_DISABLE_RETRO` also works) |
| `PIXEL_ART_HTTP_TIMEOUT` | no | Per-request read timeout for Cloudflare/Pollinations (default `120`) |
| `PIXEL_ART_GRADIO_TIMEOUT` | no | Total Tier 0/1 budget per image (default `25`) |
| `PIXEL_ART_TIER0_COOLDOWN` | no | Skip a dead Colab URL for N seconds (default `300`) |
| `PIXEL_ART_TIER1_COOLDOWN` | no | Skip Tier 1 for N seconds after a full failure (default `300`) |
| `PIXEL_ART_HF_STEPS` | no | Tier 1 sampler steps (default `20`, measured at 18.8 s inside the 25 s cap) |
| `PIXEL_ART_POLL_INTERVAL` | no | Tier 3 spacing in seconds (default `45`; the anonymous limit) |

`.env` is git-ignored. Nothing in this repo contains credentials.

## Art providers

Frames come only from real image models, in this order:

1. **Tier 0 — optional Colab GPU** (`COLAB_PIXEL_URL`): the notebook is the SDXL base model
   plus the `nerijs/pixel-art-xl` LoRA at 22 steps, exposed through `gr.Interface` with
   `share=True`. The engine calls `predict(prompt, seed, 768, 1344)` under the same 25 s cap.
   A dead share URL is suspended for `PIXEL_ART_TIER0_COOLDOWN` seconds.
2. **Tier 1 — pixel-art-trained Hugging Face Space** via `gradio_client`, hard-bounded to 25 s.
   The originally requested `Retro-Diffusion/rd-flow-64` and `nerijs/pixel-art-xl` repos are no
   longer public (HTTP 401/RUNTIME_ERROR), so they are tried first but fall through quickly to the
   live `primerz/pixel-art` Space and its mirrors. Override the order with `PIXEL_ART_HF_SPACES`.
   Anonymous ZeroGPU quota is finite; add an HF token to the environment for heavier use.
3. **Tier 2 — Cloudflare Workers AI `flux-1-schnell`** (needs `CF_ACCOUNT_ID` + `CF_API_TOKEN`)
   with `steps: 6` for cleaner anatomy.
4. **Tier 3 — keyless Pollinations flux** at 540×960 with `nologo=true`. The anonymous tier allows
   roughly one image per 45 s per IP, so Tier 3 is globally rate-limited and honours the provider's
   `Retry after Ns` hint.

If every available tier fails the build fails loudly with every provider error. There is deliberately no
procedural Pillow character/scene painter, no local draft renderer, no stock/photo/web-image
fallback, and no DDG/Openverse/Wikipedia **image** scraping. (`research_facts.py` still uses
Wikipedia/DuckDuckGo for *text* facts only.)

## API sketch

| Method | Route | What it does |
| --- | --- | --- |
| `GET` | `/api/bootstrap` | projects, niches, key status, art-stack status/flags, pixel grid |
| `POST` | `/api/settings` | save DeepSeek key, Colab URL, Cloudflare credentials, niches |
| `POST` | `/api/projects` | create a project |
| `POST` | `/api/projects/{pid}/generate_script` | DeepSeek script + scenes |
| `POST` | `/api/projects/{pid}/plan_concept_art` | Pass 1: locked cast + world |
| `POST` | `/api/projects/{pid}/build_media` | voice + beats + painted clips + final render |
| `POST` | `/api/projects/{pid}/ai_edit` | natural-language edit + re-render |
| `GET` | `/api/projects/{pid}/download` | finished MP4 as an attachment |
| `GET` | `/api/projects/{pid}/progress` | build progress polling |

There are no storyboard/sprite endpoints anymore: `generate_cast`, `redraw_sprite`,
`refresh_scene_gif`, `render_pixel_video` and `/api/cast/save` were deleted with the
procedural painter. Only AI-painted concept/beat frames feed the final render.

## Tests

```bash
python -m uvicorn server:app --host 127.0.0.1 --port 8000   # terminal 1
python test_e2e.py                                          # terminal 2
```

`test_e2e.py` runs 9 checks end to end: compile, bootstrap, create project, script + beats,
concept art, build, `ffprobe` of `final.mp4` (1080×1920 / h264 / yuv420p / tv / 60 fps / AAC),
AI edit + re-render, download. Useful env flags:

| Flag | Default | Meaning |
| --- | --- | --- |
| `E2E_POLL_S` | `10` | progress polling interval |
| `E2E_STALL_S` | `120` | "still working" heartbeat |
| `E2E_FULL=1` | off | full AI-written 8-12 beat run instead of the 1-sentence smoke |
| `E2E_KEEP_PROJECT=1` | off | keep the generated project folder |
| `E2E_BASE` | `http://127.0.0.1:8000` | server under test |

Beat-timing, art-grid and sync validators (no server required):

```bash
python tests/check_beat_timing.py   # replays compile_timeline geometry for a 3-beat script
python tests/check_grid.py          # 432x768/128x128, <=64 colours, no dither, no procedural painters
python tests/check_tts_sync.py      # real edge-tts WordBoundary -> cut drift (0.000s, needs network)
```

## Layout

```
server.py            FastAPI app: projects, script, concept art, beats, render, AI edit
pixel_engine.py      4-tier AI art factory, 432x768/64-colour grid, camera clips
media_engine.py      FFmpeg timeline: xfade clips, captions, voice, music -> final.mp4
tts_engine.py        edge-tts synthesis + WordBoundary capture (gTTS fallback)
human_wash.py        anti-clanker script rules and rhythm checks
research_facts.py    fact grounding for script generation (text only)
static/index.html    single-page studio UI (Alpine + Tailwind CDN)
shared/              ambient/whoosh audio (runtime)
projects/            per-project outputs (git-ignored)
test_e2e.py          9-check end-to-end test
tests/               beat-timing, art-grid and WordBoundary-sync validators
```

## Notes

- Tier 0 (Colab) and Tier 1 (HF Space) can queue or sleep; each attempt is capped at 25 s.
  A dead Colab URL is suspended for `PIXEL_ART_TIER0_COOLDOWN`, and Tier 1 for
  `PIXEL_ART_TIER1_COOLDOWN`, after a full failure. Add an HF token for more ZeroGPU quota, or
  Cloudflare credentials for the reliable Tier 2 path.
- Pollinations' anonymous Tier 3 enforces ~1 image per 45 s per IP; the engine serialises Tier 3
  and honours its retry hint. A full 8-12 beat build on Tier 3 alone can take 10+ minutes.
- Renders live in `projects/` and are never committed (they run to hundreds of MB).
- AI frames that reach `final.mp4` use a per-image 64-colour adaptive palette with dithering off;
  the legacy Bubblegum-16 constants remain only for old project metadata.
