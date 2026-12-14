# Bubblegum-16 Isometric Shorts Engine

A local, end-to-end pipeline that turns a topic into a finished vertical Short. It writes and
narrates the script, locks a small cast and one or two worlds, then renders every frame with
**Godot 4.8 + CC0 assets** in a strict 16-colour Bubblegum palette. Output is a
**1080×1920, 30 fps H.264** MP4 with the PMD dialogue HUD and a mixed music bed.

There are no external image APIs, no stock photos, no scraped frames and no model downloads at
render time. The legacy Python pixel-art renderer is gone: every pixel in concept cards, world
previews and the final MP4 is produced by the Godot 4.8 stage (`godot_stage/`) from the CC0
asset pack (`asset_pack.py` + `shared/assets/`), using only `BUBBLEGUM_16`.

Built with **FastAPI + Alpine.js/Tailwind**, **DeepSeek** for direction, **edge-tts** for voice,
**Godot 4.8 Movie Maker** for the stage and **FFmpeg** for encoding.

---

## What "deterministic" means here

- The palette is a closed set of 16 hex colours. Every requested colour is snapped to the
  nearest palette entry; every CC0-derived PNG in `shared/assets/` is palette-pure.
- The render canvas is **270×480**. Godot records 270×480 frames at 30 fps; FFmpeg upscales
  **4× with NEAREST** to 1080×1920, so base pixels stay perfectly square.
- Scene content is derived deterministically from the exact words of each narrator sentence
  (`stage_engine.py`): biome, actors, subjects, ground, bodies, props, particles, lighting,
  camera and transition. Seeded hashes pick tile variants and prop placement.
- DeepSeek is a director, not a painter. If the API key is missing or a pass returns unusable
  JSON, the deterministic heuristic cast, choreography and script fallbacks take over. Builds
  still complete; only the prose and staging variety change.

## Engine specification

| Property | Value |
| --- | --- |
| Palette | `BUBBLEGUM_16` (16 colours) |
| Base canvas | 270 × 480 px (HUD band y 356..474) |
| Output canvas | 1080 × 1920 px (exact 4× NEAREST) |
| Projection | 2:1 isometric, stage tiles 40 × 30 px |
| Animation | 4-frame walk cycles per direction, 8-way actor sheets |
| Delivery rate | 30 fps (`fps=30` in the encode graph) |
| Video codec | H.264 / `yuv420p`, TV range, BT.709 |
| Audio | AAC, voice + optional looped music bed, EBU R128 loudnorm |
| Concept cards | CC0 cast card (8-way sheet + 64×64 portrait) and Godot 270 × 480 world stills |
| Dialogue | Godot PMD HUD (`StageHud.gd`), `.ass` captions always disabled |

Palette:

```text
#16171a #7f0622 #d62411 #ff8426 #ffd100 #fafdff #ff80a4 #ff2674
#94216a #430067 #234975 #68aed4 #bfff3c #10d275 #007899 #002859
```

Shared vocabulary (`pixel_engine.py` — palette + taxonomy constants only):

- **Archetypes:** detective, shadow_figure, scientist, soldier, king, civilian.
- **Biomes:** cosmos, ocean (alias abyss), micro, alley, study, forest, castle, dock.
- **Props:** lamp, letter, apple, bomb, book, chest, sword, skull, coin, flask.
- **Moods:** talking, shocked, smug, deadpan.
- **Emotes:** `!`, `?`, `...` (or none).

## Pipeline

```text
topic
  └─ DeepSeek script pass (facts-grounded, human-wash rules)
       └─ Pass 1: plan_concept_art
            locked cast (1-3) + worlds (1-2), palette specs, props, seeds
            → CC0 cast cards + 64×64 portraits + Godot-rendered world stills
       └─ edge-tts voice + WordBoundary timestamps
            → timed narration beats, durations clamped to the voice
       └─ stage_engine: sentence-literal stage_script.json
            one beat per narrator sentence, dialogue.words copied verbatim
       └─ Godot 4.8 Movie Maker (windowed, 270×480 @ 30 fps)
            → MJPEG AVI
       └─ single-pass FFmpeg transcode
            NEAREST 4× upscale + narration + music → EBU loudnorm → final.mp4
```

Pass 2 is bounded by the actual voice: `_timed_lines` maps sentences to the edge-tts word
boundaries, and each sentence beat carries `start`, `end` and `duration` used by the stage
compiler. If the API returns invalid cast/world ids or tile coordinates, `_normalize_ann`
repairs them against the locked concept rather than inventing new ones.

### Beat splitting and timing

- Target beat count scales with script length and is clamped so every beat stays readable.
- In the Godot pipeline one beat == one narrator sentence; `dialogue.text` is copied verbatim
  from the script and `dialogue.words` is copied verbatim from the WordBoundary list.
- Beat durations have a floor (0.5 s) so a very short sentence still gets a visible cut.
- Beats are contiguous on exact sentence boundaries and cover the full voice duration.

## Hot reload

Beats can be edited per index through `POST /api/projects/{pid}/update_clip_beat`
(`beat_idx` or a `clip_XX` id):

- Action: `idle` / `walk`
- Facing: `left` / `right`
- Mood: `talking` / `shocked` / `smug` / `deadpan`
- Emote: `none` / `!` / `?` / `...`

The server validates values against the shared vocabulary, rewrites `stage_script.json`
(optionally re-rendering through Godot when `render: true`), rebuilds `final.mp4` and streams
progress through the normal poller. Sending `emote: null` clears it safely; unknown values are
cleared instead of reaching the stage.

## Requirements

- Python **3.10+**
- **Godot 4.8** (standard build; `GODOT_BIN`, `PATH` or the WinGet install is detected)
- **FFmpeg** and **ffprobe** on `PATH`
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Linux: `sudo apt install ffmpeg`
- Pillow, FastAPI, Uvicorn, edge-tts and the other packages in `requirements.txt`
- Optional: `DEEPSEEK_API_KEY` for AI-written scripts and choreography. Without it the
  deterministic fallbacks are used.

## Quick start

Manual:

```bash
pip install -r requirements.txt
copy .env.example .env      # cp on macOS/Linux
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. The first launch creates `.env` when missing. The DeepSeek key
can be entered in the in-app **Settings** modal; it is written to `.env` and never served back
to the browser.

## Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | no | Script, Pass 1 concept, Pass 2 choreography and the AI editor. Falls back deterministically when absent. |
| `GODOT_BIN` | no | Explicit path to the Godot 4.8 executable (otherwise PATH / WinGet is searched). |
| `EDGE_TTS_SKEW` | no | Debug-only clock skew correction for edge-tts timestamps. |
| `TTS_DEBUG_LOG` | no | Write edge-tts diagnostics to the given path. |

`.env` is git-ignored. Concept-art provider settings from older versions
(`COLAB_PIXEL_URL`, `CF_*`, `PIXEL_ART_*`) are no longer used.

## API

| Method | Route | What it does |
| --- | --- | --- |
| `GET` | `/api/health` | Engine identity: palette, projection, fps, `godot_connected`, `assets_count` |
| `GET` | `/api/bootstrap` | Projects, niches, voices, music files, key status, engine status |
| `POST` | `/api/settings` | Save the DeepSeek key and niche list |
| `GET` / `POST` | `/api/projects` | List / create projects |
| `GET` / `DELETE` | `/api/projects/{pid}` | Load / delete a project |
| `POST` | `/api/projects/{pid}/save` | Persist editable script, voice, caption and music fields |
| `POST` | `/api/projects/{pid}/generate_script` | DeepSeek script, or deterministic fallback (always replaces `project.script`) |
| `POST` | `/api/projects/{pid}/wash_or_trim` | Human-wash rewrite or word-budget trim |
| `POST` | `/api/research` | Fact snippets for a topic |
| `POST` | `/api/tts/preview` | Short voice sample |
| `GET` | `/api/projects/{pid}/progress` | Build progress, beat counts, final video revision |
| `POST` | `/api/projects/{pid}/plan_concept_art` | Pass 1: locked cast + worlds + CC0 cards + Godot world stills |
| `POST` | `/api/projects/{pid}/generate_cast` | Re-render the CC0 8-way actor/creature cards + 64×64 portraits + Godot world stills |
| `POST` | `/api/projects/{pid}/regenerate_cast` | Bump cast seed(s), re-render cast PNG(s), save `project.json`, return project |
| `POST` | `/api/projects/{pid}/regenerate_world` | Bump world seed(s), re-render the Godot world PNG, save `project.json`, return project |
| `POST` | `/api/projects/{pid}/concept_art/regenerate` | Legacy single-asset regenerate (delegates to the same renderers) |
| `POST` | `/api/projects/{pid}/build_media` | Voice → sentence beats → Godot Movie Maker → final MP4 |
| `POST` | `/api/projects/{pid}/mend_and_render` | Re-render the Godot stage and final MP4 from the locked beats |
| `POST` | `/api/projects/{pid}/upload_clip` | Replace/add a V1 clip from an uploaded image or video (legacy editor path) |
| `POST` | `/api/projects/{pid}/ai_edit` | Apply a natural-language edit and re-render |
| `POST` | `/api/projects/{pid}/update_clip_beat` | Change one beat's action/facing/mood/emote/tile; rewrites the stage script and optionally re-renders |
| `GET` | `/api/projects/{pid}/download` | Download `final.mp4` as an attachment |

## Project layout

```text
projects/<pid>/
  project.json          persisted state, beats, tracks, concept art
  concept/<char>.png    CC0 cast card (8-way sheet + 64×64 portrait)
  concept/<char>_portrait.png
  concept/<char>_sheet.png
  concept/<env>.png     Godot 4.8 world preview still (270×480)
  concept/<env>_preview.json  preview stage script
  audio/voice.mp3       narration
  stage_script.json     sentence-literal Godot stage script
  final.mp4             delivery file (1080×1920, H.264 + AAC)
shared/auto_ambient.mp3 synthesized seamless music bed (created on demand)
```

## Tests

Start the server, then run the synchronous end-to-end suite:

```bash
python -m uvicorn server:app --host 127.0.0.1 --port 8000
python tests/e2e_godot.py
```

For **Anglerfish / ocean** and **Jack the Ripper / alley**, `tests/e2e_godot.py` runs:

1. Project creation and `generate_script`, including the Script-Review overwrite check
   (a temporary user edit is replaced by the newly generated script, `.ass` captions stay off).
2. `build_media` → Godot Movie Maker → FFmpeg; `ffprobe` asserts H.264, 1080×1920, `yuv420p`,
   TV range, 30 fps, AAC and duration > 1 s.
3. `GET /download` returns the full MP4.
4. Stage-script invariants: mirror sync with `godot_stage/stage_script.json`, no `[0,0]`
   positions, sentence beats present.
5. Concept cards: cast PNGs are 200 `image/png` CC0 cards; world PNGs are 270×480 Godot
   renders (`preview_renderer == "godot-4.8"`).
6. `regenerate_cast` and `regenerate_world`: seed `+101`, revision `+1`, PNG re-rendered,
   `project.json` persisted.
7. Two frames are extracted from `final.mp4` (`_verify_ocean1.png`, … `_verify_frame2.png`).

Offline checks (no server, no Godot):

```bash
python tests/test_stage_script.py   # sentence-literal script, WordBoundary sync, palette, stage rules
python tests/smoke_beat.py          # CC0 asset palette audit + canonical world previews
```

### Godot 4 stage (sentence-literal scenes, CC0 assets, Movie Maker -> final.mp4)

`stage_engine.py` compiles a project into `stage_script.json`: one beat per narrator
sentence, `dialogue.text` copied verbatim from the script, and `dialogue.words` copied
verbatim from the TTS WordBoundary timings. Biome, actors, subjects, ground, bodies,
props, particles, lighting, camera and transition are derived from the exact words of
each sentence and every emitted colour is snapped to `BUBBLEGUM_16`.

Hard stage rules enforced by the compiler, the Director and `Ground.gd`:

- **No debug labels**: the stage never draws text labels, captions or debug overlays; the
  only text is the PMD dialogue HUD.
- **Stage safe box**: every positioned item defaults to `(135,185)` when unset and is clamped
  to `x 24..246, y 36..330`; the HUD always renders inside `y 356..474`.
- **Ocean / cosmos** beats never draw a floor and never spawn standing humans unless the
  sentence literally names humans. Ocean spawns a swimming anglerfish with a glowing
  `PointLight2D` lure plus bait fish orbiting toward it; cosmos spawns a spinning quasar with
  twin jets, black holes with accretion rings, and Earth-Moon-Sun orbits (the moon always
  orbits the planet).
- **Land biomes** (`alley`, `study`, `forest`, `castle`, `dock`) fill the floor edge-to-edge
  (`x 0..270, y 155..354`) with an extruded CC0 tile mosaic (`Ground.gd`) built from
  `shared/assets/tiles_<biome>.png`, plus an extruded slab skirt and contact shadows.
- **8-way directional actors**: `actor_<archetype>.png` sheets are 4 walk frames × 8
  direction rows (N, NE, E, SE, S, SW, W, NW); the Director auto-picks the direction from the
  movement vector `to - from`. Walk cycles ease cubically; Camera2D does cubic whip-zooms on
  reveals, target tracking, parallax drift and clean 2-frame white impact flashes.
- **Dialogue**: the PMD HUD is drawn by `StageHud.gd` with exact WordBoundary typewriter
  timing; `t1_captions.enabled` is forced to `false` everywhere so `.ass` subtitles can never
  cover the speaker name bar.

`shared/assets/` holds the downloaded CC0 packs (`cc0_dungeon`, `cc0_library`,
`cc0_landscape`, `cc0_plants`, CC0 1.0 from OpenGameArt) and the palette-pure PNGs
generated from them by `asset_pack.py`: `tiles_<biome>.png` (8×4 atlas of 40×30 tiles),
`actor_<arch>.png` (4×8 directional sheets), `creature_<kind>.png` (4-frame sheets) and
`manifest.json`. `StageAssets.gd` prefers these PNGs and falls back to procedural
`PixelArt.gd` art.

Screen 2.5 concept cards show the same sources: `generate_cast` (called by
`plan_concept_art` and every build) writes `projects/{pid}/concept/` — `<char>.png`
(the real 8-way `actor_<arch>.png` sheet + a clean 64×64 portrait, or `creature_<kind>.png`
for non-human subjects), `<char>_portrait.png`, `<char>_sheet.png`, and `<env>.png`
(Godot 4.8 Movie Maker still of the canonical world preview: edge-to-edge tile floor for
land, anglerfish + orbiting fish for ocean, quasar jets + Earth-Moon-Sun orbits for cosmos).
`regenerate_cast` / `regenerate_world` bump the seed and revision, re-render the PNG, save
`project.json` and return the project; the UI sets `activeProject = d`, refreshes
`previewCacheBust = Date.now()` and cache-busts every card with `?v=<rev>-<timestamp>`.
`reloadPlayer()` refreshes the Screen 3 `<video x-ref="player">` right after `final.mp4`
is written.

Final render pipeline (`godot_engine.py` -> `media_engine.compile_godot_timeline`):

1. `godot --path godot_stage --write-movie <abs out.avi> --fixed-fps 30 -- --script-json <abs script>`
   runs **windowed** (never `--headless`) with Forward+ / HDR 2D so gas lamps, quasar jets,
   candle flames and anglerfish lures bloom via the `WorldEnvironment` glow (plus additive
   glow sprites).
2. FFmpeg transcodes the 270×480 MJPEG AVI to `1080×1920` H.264 (`veryfast`, `crf 18`,
   `yuv420p`, TV range, `+faststart`) with loudnorm voiceover + looped `auto_ambient.mp3`
   and AAC 192k. No `.ass` overlay is ever burned.
3. World previews use the fast PNG-sequence path:
   `godot --path godot_stage --write-movie <preview.png> --fixed-fps 30 --quit-after 3 -- --script-json <preview.json>`.

```bash
python asset_pack.py                                  # rebuild CC0-derived PNGs + manifest
python godot_engine.py --status                       # locate Godot 4.8 (GODOT_BIN/PATH/WinGet)

python stage_engine.py projects/<pid>/project.json    # emit + mirror to godot_stage/
python tests/test_stage_script.py                     # offline schema/timing/palette/rule checks
python tests/e2e_godot.py                             # live API E2E: script, build, concept, regenerate

godot --path godot_stage -- --script-json res://stage_script.json
godot --headless --path godot_stage -- --script-json res://stage_script.json --quit-at-end
godot --headless --path godot_stage --script res://_test_art.gd   # bad=0 palette audit
godot --headless --path godot_stage --script res://_test_hud.gd   # WordBoundary HUD sync
```

`/api/health` and `/api/bootstrap` report `godot_connected`, the Godot version and
`assets_count`; the UI shows a `Godot 4.8 Connected` badge and the CC0 asset count.
Controls in the live stage: `SPACE`/`ENTER` pause, `R` restart, `RIGHT` next beat, `ESC` quit.

## Notes and troubleshooting

- **Godot 4.8 missing:** builds return HTTP 503 with a clear message; install Godot 4.8 or set
  `GODOT_BIN`. There is no Python fallback renderer on purpose.
- **`ffmpeg` not found:** install FFmpeg and ensure both `ffmpeg` and `ffprobe` resolve on
  `PATH`.
- **No DeepSeek key:** builds still work. You will see a concept warning in the UI and the
  deterministic cast/choreography will be used.
- **edge-tts failures:** the voice stage has a retry path and a silent fallback with estimated
  word timings, so a build can finish without network access to Microsoft's TTS endpoint.
- **Stale artifacts:** delete the project folder or use `mend_and_render` to rebuild the
  Godot stage script and final file from the locked beats.
- Renders live under `projects/` and are git-ignored. `shared/auto_ambient.mp3` is regenerated
  deterministically if missing.


