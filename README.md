# Slop Engine 2

Local, end-to-end **cinematic pixel-art Shorts** pipeline. Give it a topic and it writes the
script, narrates it, paints one locked-style pixel frame per spoken sentence, and renders a
**1080×1920 @ 60 fps** vertical MP4 whose scene cuts land on the narrator's exact words.

No stock photos, no scraped images, no photo fallback — every frame is AI pixel art in a
**Dead Cells / Blasphemous** direction (realistic proportions, chiaroscuro rim light,
hue-shifted shading), downsampled with LANCZOS to a **216×384** logical grid and quantized
to **48 adaptive colours with dithering off**, then nearest-upscaled ×5 to 1080×1920 so
shading stays in crisp cel-shaded clusters instead of Floyd–Steinberg noise.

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
      ──► art: Cloudflare flux-1-schnell  →  Retro-Diffusion rd-flow-64  (Dead Cells style)
      ──► LANCZOS 216×384 → 48-colour adaptive, no dither → 1080×1920 nearest ×5
      ──► FFmpeg: calm camera (≤1.06× push / 1.04× pan), dissolve|smoothleft|fadeblack,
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
- Dead Cells-style art direction baked into every provider prompt: realistic human proportions,
  dramatic chiaroscuro rim lighting, hue-shifted shading, atmospheric darkness — no chibi, no
  cartoon, no blurry gradients.
- Crisp pixel clusters: 216×384 LANCZOS downsample → adaptive 48-colour quantize with dithering
  **off** → 1080×1920 nearest upscale (5×5 cells), so anatomy and shading survive.
- Calm, modern camera language: 1.04–1.06× slow push-ins/pull-outs, 1.04× pans, and a 2px
  micro-tremor capped at 0.25 s instead of hard shake. No speed lines, no punch-ins.
- Transitions restricted to `dissolve`, `smoothleft`, `fadeblack`.
- WordBoundary-exact cut points (verified to 0.000 s drift against real edge-tts output).
- Sprite/cast storyboard library (procedural 64×64, Bubblegum-16) with regenerated scene GIF previews.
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
- Optional but recommended: free Cloudflare Workers AI credentials for `flux-1-schnell`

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
| `CF_ACCOUNT_ID` + `CF_API_TOKEN` | no | Enable Cloudflare Workers AI `flux-1-schnell` (primary art source) |
| `PIXEL_ART_DISABLE_RETRO` | no | `1` disables the Retro-Diffusion `rd-flow-64` fallback |
| `PIXEL_ART_HTTP_TIMEOUT` | no | Per-request timeout for Cloudflare (default `120`) |
| `PIXEL_ART_GRADIO_TIMEOUT` | no | Per-request timeout for the Hugging Face space (default `120`) |

`.env` is git-ignored. Nothing in this repo contains credentials.

## Art providers

Only two visual sources are wired up:

1. **Cloudflare Workers AI — `flux-1-schnell`** (needs `CF_ACCOUNT_ID` + `CF_API_TOKEN`).
2. **Retro-Diffusion — `rd-flow-64`** on Hugging Face via `gradio_client`
   (free, may queue; disable with `PIXEL_ART_DISABLE_RETRO=1`).

If both fail the build fails loudly with the provider errors — there is deliberately no
photo/stock/web-image fallback.

## API sketch

| Method | Route | What it does |
| --- | --- | --- |
| `GET` | `/api/bootstrap` | projects, niches, key status, art-stack status, pixel grid |
| `POST` | `/api/projects` | create a project |
| `POST` | `/api/projects/{pid}/generate_script` | DeepSeek script + scenes |
| `POST` | `/api/projects/{pid}/plan_concept_art` | Pass 1: locked cast + world |
| `POST` | `/api/projects/{pid}/build_media` | voice + beats + painted clips + final render |
| `POST` | `/api/projects/{pid}/ai_edit` | natural-language edit + re-render |
| `GET` | `/api/projects/{pid}/download` | finished MP4 as an attachment |
| `GET` | `/api/projects/{pid}/progress` | build progress polling |

Plus the storyboard tools (`plan_storyboard`, `redraw_sprite`, `refresh_scene_gif`,
`/api/cast/save`) which produce palette-locked pixel previews and never feed the final render.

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
| `E2E_FULL=1` | off | use real AI providers instead of the offline draft painter |
| `E2E_KEEP_PROJECT=1` | off | keep the generated project folder |
| `E2E_BASE` | `http://127.0.0.1:8000` | server under test |

Beat-timing, palette and sync validators (no server required):

```bash
python tests/check_beat_timing.py   # replays compile_timeline geometry for a 3-beat script
python tests/check_grid.py          # 1080x1920, 5x5 cells, <=48 colours, no dither noise
python tests/check_tts_sync.py      # real edge-tts WordBoundary -> cut drift (0.000s, needs network)
```

## Layout

```
server.py            FastAPI app: projects, script, concept art, beats, render, AI edit
pixel_engine.py      Dead Cells style prompts, 216x384/48-colour art grid, sprite/scene painters
media_engine.py      FFmpeg timeline: xfade clips, captions, voice, music -> final.mp4
tts_engine.py        edge-tts synthesis + WordBoundary capture (gTTS fallback)
human_wash.py        anti-clanker script rules and rhythm checks
research_facts.py    fact grounding for script generation
static/index.html    single-page studio UI (Alpine + Tailwind CDN)
shared/              ambient/whoosh audio, mascot art, cast library (runtime)
projects/            per-project outputs (git-ignored)
test_e2e.py          9-check end-to-end test
tests/               beat-timing, palette-lock and WordBoundary-sync validators
```

## Notes

- `rd-flow-64` is a public Hugging Face Space; first call can be slow or queue. Raise
  `PIXEL_ART_HTTP_TIMEOUT` / `PIXEL_ART_GRADIO_TIMEOUT` if you are on a slow link.
- Renders live in `projects/` and are never committed (they run to hundreds of MB).
- Procedural storyboard sprites (previews only) still use Aseprite's
  [Bubblegum 16](https://lospec.com/palette-list/bubblegum-16); the AI frames that reach
  `final.mp4` use the 48-colour adaptive Dead Cells-style palette.
