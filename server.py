import asyncio
import json
import os
import random
import re
import shutil
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from dotenv import load_dotenv, set_key
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel

import human_wash
import media_engine
import pixel_engine
import research_facts
import tts_engine

load_dotenv()

os.makedirs("projects", exist_ok=True)
os.makedirs("shared", exist_ok=True)
os.makedirs("static", exist_ok=True)

NICHES_FILE = os.path.join("projects", "niches.json")
DEFAULT_NICHES = [
    "Mystery & Suspense",
    "Weird Science & Animal Facts",
    "Stoicism & Dark Psychology",
    "Movie Breakdowns",
    "History What-Ifs",
]

app = FastAPI(title="AI Video Studio V4.0")


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request, exc: Exception):
    """Never let an edit/render die as a bare 'Internal Server Error': the UI shows this detail."""
    traceback.print_exc()
    return JSONResponse(status_code=500, content={"detail": traceback.format_exc()})


app.mount("/projects", StaticFiles(directory="projects"), name="projects")
app.mount("/shared", StaticFiles(directory="shared"), name="shared")

PROGRESS: dict[str, dict] = {}
_PROGRESS_LOCK = threading.Lock()
_RENDER_LOCKS: dict[str, asyncio.Lock] = {}


def render_lock(pid: str) -> asyncio.Lock:
    """One render at a time per project: voice.mp3 / subs.ass / final.mp4 are shared files,
    and two concurrent renders used to overwrite voice.mp3 while the other was probing it."""
    lock = _RENDER_LOCKS.get(pid)
    if lock is None:
        lock = asyncio.Lock()
        _RENDER_LOCKS[pid] = lock
    return lock


def set_progress(pid: str, pct: int, step: str):
    with _PROGRESS_LOCK:
        PROGRESS[pid] = {"pct": pct, "step": step}


def get_client() -> OpenAI:
    load_dotenv(override=True)
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="DEEPSEEK_API_KEY is missing. Add it in Settings.")
    return OpenAI(api_key=key, base_url="https://api.deepseek.com")


async def _render_voice(script: str, voice: str, out_dir: str, font_size: int = 78,
                        color_hex: str = "#FFFF00", margin_v: int = 340) -> dict:
    """Synthesize voice + ASS captions, never letting a stalled websocket hang a render.

    1. edge-tts in a killable child process (150s watchdog, child-level 2x120s attempts,
       parent cap 180s per try) — retried once from the parent.
    2. gTTS over plain HTTPS if edge-tts keeps failing.
    """
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(
                    tts_engine.synthesize_to_disk, script, voice, out_dir, font_size, color_hex, margin_v,
                ),
                timeout=180.0,
            )
        except Exception as e:
            last_err = e
            traceback.print_exc()
    try:
        return await asyncio.to_thread(
            tts_engine.synthesize_fallback, script, out_dir, font_size, color_hex, margin_v,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Voiceover synthesis failed (edge-tts: {last_err!r}; fallback: {e!r})",
        )


# --------------------------------------------------------------------------- #
# 2-Pass AI Director: locked concept bible -> literal per-sentence scenes
#
# Pass 1 (`plan_concept_art`) has DeepSeek read the whole script and return a
# visual bible - characters + environments with exact visual DNA and a seed -
# which `pixel_engine.generate_pixel_art` paints once into concept/{id}.png.
# Pass 2 rereads the script WITH that bible and splits it into 8-12 sentence
# beats (or one beat per sentence for a short script): character_id /
# environment_id / scene_prompt / camera / transition. `scene_prompt` is the
# literal physical scene acting out that exact sentence - no metaphors.
# Each beat is painted from the locked DNA + seed, then animated with an FFmpeg
# camera move. Beat lengths are read straight from edge-tts WordBoundary stamps:
# the 0.22s crossfade into a beat finishes exactly on its first spoken word.
# --------------------------------------------------------------------------- #
XFADE_DUR = media_engine.XFADE_DUR
BEAT_MIN, BEAT_MAX = 8, 12
SHORT_SCRIPT_WORDS = 80
CAMERAS = pixel_engine.CAMERAS

_ACTION_HINTS = (
    (("bomb", "timer", "explode", "explosion", "blast", "detonate"),
     "plants a ticking bomb and checks the timer as the red digits count down"),
    (("sneak", "quiet", "creep", "hide", "stealth"),
     "creeps through the shadows, hugging the wall to stay out of sight"),
    (("run", "escape", "chase", "flee", "hunt"),
     "sprints flat out as the scene erupts behind them"),
    (("hack", "code", "computer", "data", "cyber"),
     "hacks a glowing terminal, fingers flying across the keys"),
    (("gold", "treasure", "rich", "diamond", "valuable", "fortune"),
     "wrenches open the vault and stares into a blinding pile of gold"),
    (("fight", "punch", "attack", "battle", "war"),
     "swings hard at the attacker in a burst of sparks"),
    (("map", "search", "find", "discover", "explore"),
     "traces the route across a glowing paper map"),
    (("fall", "drop", "trip", "sink", "plunge"),
     "loses their footing and plunges into the dark"),
    (("rocket", "launch", "orbit", "space", "nasa"),
     "straps in as the rocket engines ignite beneath them"),
    (("celebrate", "win", "success", "victory", "record"),
     "throws both arms up in victory as confetti bursts"),
    (("shock", "surprise", "crazy", "weird", "never", "unbelievable"),
     "freezes mid-step as the truth finally lands"),
    (("science", "chemical", "lab", "dna", "experiment"),
     "holds up a bubbling flask under the lab lights"),
)

_ACTION_CYCLE = (
    "turns straight to the viewer and talks fast, hands moving",
    "leans in close, eyes locked on the lens",
    "steps forward into the light and gestures at the scene",
    "grabs the nearest object and holds it up to the camera",
    "spins around to face what is coming",
)



def _norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def _pick_vocab(value, allowed: tuple, fallback: str) -> str:
    v = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    return v if v in allowed else fallback


def _guess_action(line: str, idx: int) -> str:
    low = line.lower()
    for keys, action in _ACTION_HINTS:
        if any(k in low for k in keys):
            return action
    return _ACTION_CYCLE[idx % len(_ACTION_CYCLE)]


def _normalize_concept(concept) -> dict:
    """Coerce a stored (possibly empty) concept bible into usable assets."""
    concept = concept if isinstance(concept, dict) else {}
    chars = [c for c in (concept.get("characters") or [])
             if isinstance(c, dict) and str(c.get("id") or "").strip()]
    envs = [e for e in (concept.get("environments") or [])
            if isinstance(e, dict) and str(e.get("id") or "").strip()]
    if not chars:
        chars = [{"id": "char_1", "name": "the protagonist",
                  "visual_dna": ("the recurring protagonist: consistent face, hair, build, "
                                 "clothing and colours in every shot"),
                  "seed": 1001}]
    if not envs:
        envs = [{"id": "env_1", "name": "the recurring world",
                 "visual_dna": ("the recurring environment: consistent lighting, architecture, "
                                "weather and colour palette in every shot"),
                 "seed": 2001}]
    out = dict(concept)
    out["characters"] = chars
    out["environments"] = envs
    return out


def _pick_id(value, assets: list[dict], fallback: str) -> str:
    v = str(value or "").strip()
    ids = [str(a.get("id")) for a in assets]
    if v in ids:
        return v
    low = v.lower().replace(" ", "_")
    for asset_id in ids:
        if asset_id.lower() == low:
            return asset_id
    return fallback


def _literal_scene_prompt(line: str, character: dict, environment: dict, action: str = "") -> str:
    """Deterministic literal frame used when a beat arrives without a usable scene_prompt."""
    who = str(character.get("name") or "the protagonist").strip()
    where = str(environment.get("name") or "the scene").strip()
    moment = " ".join(str(line or "").split()).rstrip(".")
    parts = [f"{who} in {where}."]
    if moment:
        parts.append(f"The exact moment on screen: {moment}.")
    if action:
        parts.append(f"{who} {str(action).strip().rstrip('.')}.")
    dna = str(character.get("visual_dna") or "").strip()
    if dna:
        parts.append(f"{dna}.")
    return " ".join(parts)[:600]


def _sanitize_beat(raw: dict, idx: int, concept: dict) -> dict:
    """Force one model/UI beat onto the locked concept ids + engine vocabularies."""
    chars = concept["characters"]
    envs = concept["environments"]
    char_id = _pick_id(raw.get("character_id") or raw.get("character"),
                       chars, chars[idx % len(chars)]["id"])
    env_id = _pick_id(raw.get("environment_id") or raw.get("environment") or raw.get("setting"),
                      envs, envs[idx % len(envs)]["id"])
    char = next((c for c in chars if str(c.get("id")) == char_id), chars[idx % len(chars)])
    env = next((e for e in envs if str(e.get("id")) == env_id), envs[idx % len(envs)])
    line = " ".join(str(raw.get("narration_line") or "").split())
    action = " ".join(str(raw.get("action") or "").split())
    if len(action) < 4:
        action = _guess_action(line, idx)
    scene = " ".join(str(raw.get("scene_prompt") or raw.get("visual_prompt")
                         or raw.get("scene") or "").split())
    if len(scene) < 24:
        scene = _literal_scene_prompt(line, char, env, action)
    return {
        "character_id": char_id,
        "environment_id": env_id,
        "action": action[:240],
        "scene_prompt": scene[:600],
        "camera": _pick_vocab(raw.get("camera"), CAMERAS, CAMERAS[idx % len(CAMERAS)]),
        "transition": _pick_vocab(raw.get("transition"), media_engine.XFADE_TRANSITIONS,
                                  media_engine.XFADE_TRANSITIONS[idx % len(media_engine.XFADE_TRANSITIONS)]),
    }


def _deterministic_beats(script: str, concept: dict) -> list[dict]:
    """Offline fallback: verbatim sentence split + literal staging.

    Wordy scripts (80+ words) are rebalanced to 8-12 beats; a short script keeps
    exactly one beat per sentence so every scene maps 1:1 to what is spoken.
    """
    concept = _normalize_concept(concept)
    sentences = _split_sentences(script)
    if not sentences:
        return []
    word_total = len(_norm_words(script))
    target_min = BEAT_MIN if word_total >= SHORT_SCRIPT_WORDS else min(BEAT_MIN, len(sentences))
    while len(sentences) < target_min:
        longest = max(range(len(sentences)), key=lambda i: len(sentences[i].split()))
        words = sentences[longest].split()
        if len(words) < 6:
            break
        # Split at the comma nearest the middle so both halves stay readable.
        mid = len(words) // 2
        cut = next((i for i in sorted(range(1, len(words)), key=lambda i: abs(i - mid))
                    if words[i - 1].endswith(",")), mid)
        cut = max(3, min(cut, len(words) - 3))
        sentences[longest:longest + 1] = [" ".join(words[:cut]), " ".join(words[cut:])]
    while len(sentences) > BEAT_MAX:
        pairs = [(len(sentences[i].split()) + len(sentences[i + 1].split()), i)
                 for i in range(len(sentences) - 1)]
        _, i = min(pairs)
        sentences[i:i + 2] = [f"{sentences[i]} {sentences[i + 1]}"]
    beats = []
    for idx, line in enumerate(sentences):
        beats.append({
            "narration_line": line,
            **_sanitize_beat({"narration_line": line, "action": _guess_action(line, idx)},
                             idx, concept),
        })
    return beats


def _word_coverage(beats: list[dict], script: str) -> float:
    """1.0 when the beat lines reproduce the script word for word (in order)."""
    import difflib

    target = _norm_words(script)
    got = _norm_words(" ".join(str(b.get("narration_line", "")) for b in beats))
    if not target:
        return 0.0
    return difflib.SequenceMatcher(None, target, got, autojunk=False).ratio()


def _restage(lines: list[dict], styled: list[dict]) -> list[dict]:
    """Keep the script-verbatim beat lines, adopt the model's choreography proportionally."""
    out = []
    for idx, beat in enumerate(lines):
        style = styled[int(idx * len(styled) / max(1, len(lines)))] if styled else beat
        out.append({
            **beat,
            "character_id": style.get("character_id", beat["character_id"]),
            "environment_id": style.get("environment_id", beat["environment_id"]),
            "action": style.get("action", beat["action"]),
            "scene_prompt": style.get("scene_prompt", beat["scene_prompt"]),
            "camera": style.get("camera", beat["camera"]),
            "transition": style.get("transition", beat["transition"]),
        })
    return out


BEAT_PROMPT = """You are a Shorts director storyboarding a dark, cinematic pixel-art video
(Dead Cells / Blasphemous look: realistic proportions, chiaroscuro rim light, crisp hand-pixeled
frames - never chibi or cartoon).
PASS 2: reread the spoken script below together with the LOCKED concept bible (already painted).
Split the script into narration beats. A beat is EXACTLY ONE sentence (or one clause) copied
verbatim from the script, in order: joining every narration_line with a space must reproduce the
script word for word (do not paraphrase, merge or drop words).
- Scripts of 80+ words: return 8-12 beats.
- Shorter scripts: return exactly one beat per sentence, minimum 1 beat, maximum 12.

LOCKED characters (use their ids exactly):
{characters}

LOCKED environments (use their ids exactly):
{environments}

For every beat choose:
- character_id: the on-screen character's id from the locked list
- environment_id: the location's id from the locked list
- scene_prompt: MANDATORY. A literal, concrete, physical frame that acts out that exact
  sentence right now: who is visible, what their body is doing, which objects are visible,
  the shot size. No metaphors, no mood words, no narration, no titles, no on-screen text.
  Read the sentence and depict the event it states.
  Examples:
  * narration "Isaac Newton slept under an apple tree." ->
    scene_prompt "17th-century Isaac Newton in a long coat slumped asleep against the trunk of
    a heavy apple tree, dappled daylight, wide shot"
  * narration "An apple fell and hit his head." ->
    scene_prompt "a red apple dropping from a branch and striking sleeping Newton on the head,
    leaves shaking, medium shot"
  * narration "He invented calculus by candlelight." ->
    scene_prompt "Newton awake at a wooden desk at night, quill scratching equations onto
    parchment beside a burning candle, close shot"
  Never repeat the same scene_prompt for two beats; each one must show its own sentence.
- action: a short physical verb phrase for that beat (animator shorthand)
- camera: one of {cameras}   (the camera move while the sentence is spoken)
- transition: one of {transitions}   (how this beat hands off to the next; last beat ignored)

Stage every sentence literally on screen and vary the shots so consecutive beats never look
identical. Keep the camera calm: slow push-ins, slow pull-outs and slow pans only, and reserve
"shake" for a single genuine impact beat. The art carries the drama - no speed lines, no
punch-ins, no stacked effects.

Script:
\"\"\"{script}\"\"\"

Return ONLY valid JSON:
{{"beats": [{{"narration_line": "...", "character_id": "...", "environment_id": "...", "scene_prompt": "...", "action": "...", "camera": "...", "transition": "..."}}]}}"""


def _beats_are_locked(beats, script: str) -> bool:
    """True when stored beats cover the script verbatim and carry a full literal shot list."""
    if not isinstance(beats, list) or not beats:
        return False
    if _word_coverage([b for b in beats if isinstance(b, dict)], script) < 0.995:
        return False
    for b in beats:
        if not isinstance(b, dict):
            return False
        if not (b.get("character_id") and b.get("environment_id")):
            return False
        if len(" ".join(str(b.get("scene_prompt") or "").split())) < 24:
            return False
        if b.get("camera") not in CAMERAS:
            return False
        if b.get("transition") not in media_engine.XFADE_TRANSITIONS:
            return False
    return True


def _request_beats(client: OpenAI, script: str, concept: dict) -> list[dict]:
    """One DeepSeek call rereading the script against the locked concept bible."""
    prompt = BEAT_PROMPT.format(
        characters=json.dumps(concept["characters"], ensure_ascii=False),
        environments=json.dumps(concept["environments"], ensure_ascii=False),
        cameras="|".join(CAMERAS),
        transitions="|".join(media_engine.XFADE_TRANSITIONS),
        script=script,
    )
    res = client.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    data = json.loads(res.choices[0].message.content)
    raw = data.get("beats") if isinstance(data, dict) else None
    return raw if isinstance(raw, list) else []


def _plan_beats(script: str, raw_beats=None, concept=None) -> list[dict]:
    """Validate raw beats into narration-synced, concept-locked, literal-scene beats.

    Short scripts keep one beat per sentence (minimum 1); scripts of 80+ words are
    required to land on 8-12 beats. A paraphrased model answer is re-staged onto
    the verbatim sentence lines instead of being accepted.
    """
    script = (script or "").strip()
    if not script:
        return []
    concept = _normalize_concept(concept)
    fallback = _deterministic_beats(script, concept)
    raw = raw_beats if isinstance(raw_beats, list) else []
    cleaned = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        line = str(item.get("narration_line", "")).strip()
        if not line:
            continue
        cleaned.append({"narration_line": line, **_sanitize_beat(item, idx, concept)})
    word_total = len(_norm_words(script))
    if not (1 <= len(cleaned) <= BEAT_MAX):
        return fallback
    if len(cleaned) < BEAT_MIN and word_total >= SHORT_SCRIPT_WORDS:
        # A full-length narration needs the 8-12 shot cadence; the sentence split is richer.
        return fallback
    if word_total < SHORT_SCRIPT_WORDS and len(cleaned) != len(fallback):
        # Short script: exactly one literal beat per spoken sentence, so every scene maps
        # 1:1 to a whole sentence. Keep the model's staging on the verbatim lines.
        return _restage(fallback, cleaned) or fallback
    if _word_coverage(cleaned, script) < 0.995:
        # The model paraphrased: keep its choreography but restore the verbatim script lines.
        return _restage(fallback, cleaned) or fallback
    return cleaned


CONCEPT_PROMPT = """You are the art director of a dark, cinematic pixel-art Shorts channel
(Dead Cells / Blasphemous look). Read the ENTIRE spoken script once and design the persistent
cast and world so every shot of the video looks like the same production.

Art direction for every visual_dna: realistic human proportions, dramatic chiaroscuro rim
lighting, rich hue-shifted shading, atmospheric dark environments, crisp hand-pixeled look.
No chibi, no cartoon proportions, no flat pastel palette.

Title: {title}
Niche: {niche}

Rules:
- 2-4 characters. visual_dna must be a locked, reusable description: exact age/build, hair,
  face, outfit, colours, props. Never write camera or action here.
- 1-3 environments. visual_dna must be a locked, reusable description: exact architecture,
  lighting, weather, time of day and colour palette.
- Give each asset a unique integer seed (1001, 1002... for characters; 2001, 2002... for
  environments).

Script:
\"\"\"{script}\"\"\"

Return ONLY valid JSON:
{{"characters": [{{"id": "char_1", "name": "...", "visual_dna": "...", "seed": 1001}}],
  "environments": [{{"id": "env_1", "name": "...", "visual_dna": "...", "seed": 2001}}]}}"""

_ENV_HINTS = (
    (("ocean", "sea", "fish", "angler", "shark", "reef", "underwater", "marine"),
     "the deep-sea trench", "abyssal darkness pierced by bioluminescent teal glow, "
     "coral towers, drifting particles, no surface light"),
    (("space", "nasa", "planet", "orbit", "rocket", "asteroid", "moon"),
     "the orbital station", "scuffed white NASA panels, hard vacuum black and starfield, "
     "cold blue instrument glow, warning orange accents"),
    (("bank", "vault", "heist", "gold", "robbery", "safe", "money"),
     "the bank vault", "steel walls, stacked gold bars, one swinging pendant lamp, "
     "deep navy shadow with amber highlights"),
    (("lab", "scientist", "experiment", "dna", "chemical", "research"),
     "the underground lab", "stainless benches, bubbling glassware, magenta and cyan "
     "liquid glow, humming fluorescent tubes"),
    (("castle", "king", "queen", "knight", "medieval", "dragon", "throne"),
     "the castle hall", "torchlit stone, banners, heavy oak throne, warm firelight "
     "against cold blue shadows"),
    (("desert", "sand", "dune", "pyramid", "egypt", "camel"),
     "the desert ruin", "bleached sandstone, heat haze, blazing gold sky, long violet shadows"),
    (("city", "street", "neon", "cyber", "alley", "rooftop"),
     "the neon alley", "rain-slick concrete, vertical holographic signs, pink and cyan "
     "rim light, steam from grates"),
    (("forest", "jungle", "cave", "island", "tree"),
     "the overgrown forest", "mossy ruins, root tangles, dappled emerald light, "
     "faint golden fireflies"),
)


def _heuristic_concept(project: dict, script: str) -> dict:
    """Offline Pass 1 fallback when DeepSeek is unavailable: keyword-derived bible."""
    low = f"{project.get('title', '')} {project.get('topic', '')} {script}".lower()
    env_name, env_dna = "the recurring world", (
        "consistent lighting, architecture, weather and colour palette in every shot")
    for keys, name, dna in _ENV_HINTS:
        if any(k in low for k in keys):
            env_name, env_dna = name, dna
            break
    return {
        "characters": [{
            "id": "char_1", "name": "the narrator",
            "visual_dna": ("a sharp-eyed narrator in their late twenties wearing a weathered "
                           "hooded teal coat over a cream shirt, short dark hair, haggard "
                           "expressive face, chiaroscuro rim light, realistic proportions"),
            "seed": 1001,
        }],
        "environments": [{"id": "env_1", "name": env_name, "visual_dna": env_dna, "seed": 2001}],
    }



def _beat_durations(beats: list[dict], words, voice_dur: float, xfade: float = XFADE_DUR) -> list[float]:
    """Clip lengths that land every scene cut on the narrator's exact words.

    Beat narration is aligned token-by-token against edge-tts WordBoundary stamps
    (punctuation/case-insensitive, difflib sequence match), so `starts[i]` is the
    real spoken start of beat i. With an xfade overlap of XFADE_DUR, the transition
    into beat i runs [starts[i] - xfade, starts[i]]: it finishes exactly as the
    first word of that sentence is spoken. The final clip is extended to the true
    voiceover end, so the stitched timeline is exactly as long as the narration.
    """
    n = len(beats)
    if n == 0:
        return []
    voice_dur = max(1.0, float(voice_dur))
    xfade = max(0.0, float(xfade))
    beat_tokens = [_norm_words(str(b.get("narration_line", ""))) for b in beats]
    flat = [tok for toks in beat_tokens for tok in toks]

    stamps: list[tuple[str, float, float]] = []
    for w in words if isinstance(words, list) else []:
        try:
            start = float(w[0])
            end = float(w[1])
            text = str(w[2]) if len(w) > 2 else ""
        except (TypeError, ValueError, IndexError):
            continue
        for tok in (_norm_words(text) or ["_"]):
            stamps.append((tok, start, max(start, end)))

    starts: list[float | None] = []
    if flat and stamps:
        import difflib

        matcher = difflib.SequenceMatcher(None, flat, [s[0] for s in stamps], autojunk=False)
        matched: dict[int, int] = {}
        for a, b, size in matcher.get_matching_blocks():
            for k in range(size):
                matched[a + k] = b + k
        if len(matched) >= max(1, int(0.6 * len(flat))):
            cursor = 0
            for toks in beat_tokens:
                hits = [matched[cursor + k] for k in range(len(toks)) if (cursor + k) in matched]
                cursor += len(toks)
                starts.append(stamps[min(hits)][1] if hits else None)
            if any(s is not None for s in starts):
                # WordBoundary stamps are absolute in the mp3, and the voice is mixed at
                # output t=0, so the cut times are too - never subtract the first stamp
                # or every scene change drifts early by that lead-in silence.
                starts = [None if s is None else max(0.0, float(s)) for s in starts]
                starts[0] = 0.0
                for i in range(1, n):
                    if starts[i] is None:
                        remaining = sum(len(t) for t in beat_tokens[i:]) or 1
                        share = len(beat_tokens[i]) / float(remaining)
                        starts[i] = starts[i - 1] + max(0.2, (voice_dur - starts[i - 1]) * share)
                starts = [min(float(s), max(0.0, voice_dur - 0.05)) for s in starts]
                for i in range(1, n):
                    starts[i] = max(starts[i], starts[i - 1] + 0.05)
            else:
                starts = []
    if not starts:
        # No usable WordBoundary stamps: fall back to proportional word timing.
        counts = [max(1, len(toks)) for toks in beat_tokens]
        total = sum(counts) or 1
        starts = []
        acc = 0
        for cnt in counts:
            starts.append(voice_dur * acc / total)
            acc += cnt
        starts[0] = 0.0

    if n == 1:
        return [round(max(0.9, voice_dur), 3)]
    # xfade geometry (see media_engine.compile_timeline): the transition into clip i
    # starts at S(i-1) - i*xfade and lasts xfade, where S(k)=d0+...+dk. For that
    # transition to END exactly on starts[i] we need S(i-1) = starts[i] + (i-1)*xfade,
    # which gives d0 = starts[1] and d_i = starts[i+1] - starts[i] + xfade (i >= 1).
    durs = [round(max(0.9, float(starts[1])), 3)]
    for i in range(1, n - 1):
        durs.append(round(max(0.9, float(starts[i + 1]) - float(starts[i]) + xfade), 3))
    # The last clip must carry the overlap into the final scene AND run to voice end.
    prev_out = max(0.0, float(starts[-1]) - xfade)
    durs.append(round(max(0.9, voice_dur - prev_out), 3))
    return durs


def _concept_dir(pid: str) -> str:
    d = os.path.join("projects", pid, "concept")
    os.makedirs(d, exist_ok=True)
    return d


def _art_seed(value, offset: int = 0) -> int:
    """Stable, positive seed: the locked character seed keeps the cast looking identical."""
    try:
        return abs(int(value) + int(offset) * 7) % 2147483646 + 1
    except (TypeError, ValueError):
        return random.randint(1, 2147483646)


def _concept_prompt(character: dict | None, environment: dict | None, scene: str = "",
                    extra: str = "") -> str:
    """Compose one AI prompt from the locked visual DNA + the beat's literal scene."""
    parts = []
    if character:
        parts.append(f"The character: {character.get('visual_dna') or character.get('name')}.")
    if environment:
        parts.append(f"Location: {environment.get('visual_dna') or environment.get('name')}.")
    if scene:
        parts.append(f"The scene to paint exactly: {str(scene).strip().rstrip('.')}.")
    if extra:
        parts.append(extra)
    parts.append("One cinematic 9:16 frame, character fully visible, no lettering.")
    parts.append(pixel_engine.ART_STYLE + ".")
    return " ".join(parts)


def _paint_concept_asset(pid: str, asset: dict, kind: str, draft: bool = False) -> dict:
    """Paint one locked reference frame into projects/{pid}/concept/{id}.png."""
    out_png = os.path.join(_concept_dir(pid), f"{asset['id']}.png")
    is_char = kind == "character"
    prompt = _concept_prompt(
        asset if is_char else None,
        None if is_char else asset,
        extra=("Full-body character turnaround reference, faces the camera, plain backdrop."
               if is_char else
               "Wide establishing shot of the empty location, no people, no characters."),
    )
    res = pixel_engine.generate_pixel_art(prompt, _art_seed(asset.get("seed")), out_png,
                                         prefer_local=draft, sprite=is_char)
    if not res.get("ok"):
        # One retry with a nudged seed: the locked DNA keeps the design identical.
        res = pixel_engine.generate_pixel_art(prompt, _art_seed(asset.get("seed"), 3), out_png,
                                              prefer_local=draft, sprite=is_char)
    asset["rev"] = int(asset.get("rev") or 0) + 1
    if res.get("ok") and os.path.exists(out_png):
        asset["image_src"] = f"/projects/{pid}/concept/{asset['id']}.png?v={asset['rev']}"
        asset["art_error"] = ""
    else:
        asset["art_error"] = res.get("error", "pixel art failed")
    asset["art_provider"] = res.get("provider", "")
    return asset


def _render_beat_clips(pid: str, beats: list[dict], durs: list[float], media_dir: str,
                       concept: dict, hero_frames: dict | None = None,
                       pct_base: int = 20, pct_span: int = 65,
                       draft: bool = False) -> list[dict]:
    """Threaded: paint each beat from the locked DNA, then add the camera move.

    Beat frame = character.visual_dna + environment.visual_dna + that sentence's
    literal scene_prompt, painted with the character's seed so the cast stays
    visually identical for the whole video.
    """
    total = len(beats)
    ordered: list[dict | None] = [None] * total
    done_count = 0
    hero_frames = hero_frames or {}
    chars = {c["id"]: c for c in concept["characters"]}
    envs = {e["id"]: e for e in concept["environments"]}
    beat_dir = os.path.join("projects", pid, "beats")
    os.makedirs(beat_dir, exist_ok=True)

    def _worker(idx: int, beat: dict):
        char = chars.get(beat.get("character_id")) or concept["characters"][0]
        env = envs.get(beat.get("environment_id")) or concept["environments"][0]
        scene = beat.get("scene_prompt") or beat.get("action", "")
        prompt = _concept_prompt(char, env, scene)
        art_png = os.path.join(beat_dir, f"art_{idx}.png")
        art = pixel_engine.generate_pixel_art(prompt, _art_seed(char.get("seed"), idx), art_png,
                                              prefer_local=draft)
        if not art.get("ok"):
            # Keep the video renderable if every provider hiccups: reuse the locked concept art.
            hero = hero_frames.get(char["id"])
            if hero and os.path.exists(hero):
                shutil.copyfile(hero, art_png)
                art = {"ok": True, "provider": "concept-fallback", "path": art_png}
            else:
                raise HTTPException(status_code=502, detail=art.get("error") or "pixel art failed")
        clip = pixel_engine.render_beat_clip_from_art(
            art_png, beat.get("camera"), durs[idx],
            os.path.join(media_dir, f"clip_{idx}.mp4"), idx, fast=draft,
        )
        if not clip["ok"]:
            raise HTTPException(status_code=500, detail=clip["error"])
        return idx, beat, char, env, art, clip

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(_worker, idx, beat) for idx, beat in enumerate(beats)]
        for fut in as_completed(futures):
            idx, beat, char, env, art, clip = fut.result()
            ordered[idx] = {
                "id": f"clip_{idx + 1}",
                "role": "flow_hero" if idx == 0 else "filler",
                "prompt": (f"{beat.get('action', '')} | {char.get('name', char['id'])} in "
                           f"{env.get('name', env['id'])} | {beat['narration_line'][:90]}"),
                "type": "video",
                "src": f"/projects/{pid}/media/clip_{idx}.mp4",
                "keyframe_src": f"/projects/{pid}/media/keyframe_{idx}.jpg",
                "duration": durs[idx],
                "trim_in": 0.0,
                "transition": beat["transition"],
                "narration_line": beat["narration_line"],
                "scene_prompt": beat.get("scene_prompt", ""),
                "camera": beat.get("camera", "zoom_in"),
                "character_id": char["id"],
                "environment_id": env["id"],
                "art_provider": art.get("provider", ""),
            }
            with _PROGRESS_LOCK:
                done_count += 1
                pct = pct_base + int(pct_span * done_count / max(1, total))
                PROGRESS[pid] = {
                    "pct": pct,
                    "step": f"Painting + animating beat {done_count}/{total} (AI pixel art)...",
                }
    return [c for c in ordered if c]



def _extract_concept(client: OpenAI, project: dict, script: str) -> dict:
    """Pass 1: DeepSeek reads the whole script once and returns the visual bible."""
    prompt = CONCEPT_PROMPT.format(
        title=project.get("title", "Untitled"),
        niche=project.get("niche", "Mystery & Suspense"),
        script=script,
    )
    res = client.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    data = json.loads(res.choices[0].message.content)
    concept = _normalize_concept(data)
    seen: set[str] = set()
    for idx, char in enumerate(concept["characters"]):
        char["id"] = re.sub(r"[^A-Za-z0-9_]+", "_", str(char.get("id") or f"char_{idx + 1}"))
        while char["id"] in seen:
            char["id"] = f"{char['id']}_{idx + 1}"
        seen.add(char["id"])
        char["seed"] = _art_seed(char.get("seed") or 1001 + idx)
        char["visual_dna"] = str(char.get("visual_dna") or char.get("name") or "the protagonist")
    for idx, env in enumerate(concept["environments"]):
        env["id"] = re.sub(r"[^A-Za-z0-9_]+", "_", str(env.get("id") or f"env_{idx + 1}"))
        while env["id"] in seen:
            env["id"] = f"{env['id']}_{idx + 1}"
        seen.add(env["id"])
        env["seed"] = _art_seed(env.get("seed") or 2001 + idx)
        env["visual_dna"] = str(env.get("visual_dna") or env.get("name") or "the world")
    concept["characters"] = concept["characters"][:4]
    concept["environments"] = concept["environments"][:3]
    return concept


def plan_concept_art_for(project: dict, force: bool = False,
                         pct_base: int = 4, pct_span: int = 14,
                         draft: bool = False) -> dict:
    """Pass 1 end-to-end: build the bible (if needed) and paint every missing PNG."""
    script = (project.get("script") or project.get("ai_draft") or "").strip()
    if not script:
        raise HTTPException(status_code=400,
                            detail="Write or generate a script before planning concept art.")
    pid = project["id"]
    existing = project.get("concept_art") or {}
    have_bible = bool(existing.get("characters") and existing.get("environments"))
    if force or not have_bible:
        try:
            concept = _extract_concept(get_client(), project, script)
        except Exception as e:
            traceback.print_exc()
            concept = _heuristic_concept(project, script)
            concept["warning"] = f"Concept bible fell back to keywords: {e!r}"[:300]
        project["concept_art"] = concept
        project["beats"] = _plan_beats(script, project.get("beats"), concept)
        save_project(project)
    else:
        concept = _normalize_concept(existing)

    assets = [("character", a) for a in concept["characters"]] + \
             [("environment", a) for a in concept["environments"]]
    errors = []
    for idx, (kind, asset) in enumerate(assets):
        out_png = os.path.join(_concept_dir(pid), f"{asset['id']}.png")
        if not force and os.path.exists(out_png) and asset.get("image_src"):
            continue
        set_progress(pid, pct_base + int(pct_span * idx / max(1, len(assets))),
                     f"Painting concept art: {asset.get('name') or asset['id']}...")
        _paint_concept_asset(pid, asset, kind, draft=draft)
        if asset.get("art_error"):
            errors.append(f"{asset['id']}: {asset['art_error']}")
        save_project(project)
    project["concept_art"] = concept
    if errors:
        concept["warning"] = " | ".join(errors)[:600]
    save_project(project)
    return project


def load_niches() -> list[str]:
    if os.path.exists(NICHES_FILE):
        try:
            with open(NICHES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and data:
                    return data
        except Exception:
            pass
    with open(NICHES_FILE, "w", encoding="utf-8") as f:
        json.dump(DEFAULT_NICHES, f, indent=2)
    return DEFAULT_NICHES


def project_path(pid: str) -> str:
    return os.path.join("projects", pid, "project.json")


def load_project(pid: str) -> dict:
    p = project_path(pid)
    if not os.path.exists(p):
        raise HTTPException(status_code=404, detail=f"Project {pid} not found")
    with open(p, "r", encoding="utf-8") as f:
        project = json.load(f)
    # Pixel art is the only visual mode: legacy projects are forced back onto it.
    project["visual_mode"] = "pixel"
    return project


def save_project(project: dict):
    pid = project["id"]
    os.makedirs(os.path.join("projects", pid, "media"), exist_ok=True)
    project["visual_mode"] = "pixel"
    project["updated_at"] = datetime.now().isoformat(timespec="seconds")
    with open(project_path(pid), "w", encoding="utf-8") as f:
        json.dump(project, f, indent=2)


@app.get("/")
def serve_home():
    return FileResponse("static/index.html")


@app.get("/api/bootstrap")
def api_bootstrap():
    projects = []
    if os.path.exists("projects"):
        for entry in os.listdir("projects"):
            pj = os.path.join("projects", entry, "project.json")
            if os.path.isfile(pj):
                try:
                    with open(pj, "r", encoding="utf-8") as f:
                        projects.append(json.load(f))
                except Exception:
                    pass
    projects.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    music_files = [
        f"/shared/{fn}"
        for fn in sorted(os.listdir("shared"))
        if fn.lower().endswith((".mp3", ".wav")) and not fn.startswith(("preview_", "auto_"))
    ]
    load_dotenv(override=True)
    art_status = pixel_engine.art_provider_status()
    return {
        "projects": projects,
        "niches": load_niches(),
        "api_key_set": bool(os.getenv("DEEPSEEK_API_KEY", "").strip()),
        "cf_configured": art_status["cf_configured"],
        "art_status": art_status,
        "music_files": music_files,
        "voices": tts_engine.VOICES,
        "cast_library": pixel_engine.load_cast_library(),
        "palettes": list(pixel_engine.PALETTES.keys()),
    }


class SettingsReq(BaseModel):
    api_key: str | None = None
    new_niche: str | None = None
    cf_account_id: str | None = None
    cf_api_token: str | None = None


@app.post("/api/settings")
def api_settings(req: SettingsReq):
    if not os.path.exists(".env"):
        open(".env", "w").close()
    if req.api_key is not None:
        set_key(".env", "DEEPSEEK_API_KEY", req.api_key.strip())
    if req.cf_account_id is not None:
        set_key(".env", "CF_ACCOUNT_ID", req.cf_account_id.strip())
    if req.cf_api_token is not None:
        set_key(".env", "CF_API_TOKEN", req.cf_api_token.strip())
    load_dotenv(override=True)
    if req.new_niche and req.new_niche.strip():
        niches = load_niches()
        n = req.new_niche.strip()
        if n not in niches:
            niches.insert(0, n)
            with open(NICHES_FILE, "w", encoding="utf-8") as f:
                json.dump(niches, f, indent=2)
    art_status = pixel_engine.art_provider_status()
    return {
        "ok": True,
        "niches": load_niches(),
        "api_key_set": bool(os.getenv("DEEPSEEK_API_KEY", "").strip()),
        "cf_configured": art_status["cf_configured"],
        "art_status": art_status,
    }


class NewProjectReq(BaseModel):
    niche: str = "Mystery & Suspense"
    title: str = "Untitled Video"


@app.post("/api/projects")
def api_create_project(req: NewProjectReq):
    pid = f"ep_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    music_files = [
        f"/shared/{fn}" for fn in sorted(os.listdir("shared"))
        if fn.lower().endswith((".mp3", ".wav"))
        and not fn.startswith(("preview_", "auto_", "_", "."))
    ]
    if not music_files:
        # No music uploaded yet: drop in a locally synthesized ambient bed so every render
        # still gets an A2 music leg under the loudnorm'ed voiceover.
        media_engine.ensure_music_bed()
        music_files = [media_engine.MUSIC_BED_WEB]
    project = {
        "id": pid,
        "title": req.title,
        "niche": req.niche,
        "topic": "",
        "script": "",
        "ai_draft": "",
        "last_voiced_script": "",
        "voice": tts_engine.VOICES[0]["id"],
        "visual_mode": "pixel",
        "status": "draft",
        "rating": "Pending",
        "style_bible": {
            "seed": random.randint(10000, 99999),
            "character_anchor": "",
            "visual_anchor": "Dead Cells / Blasphemous pixel art, realistic proportions, "
                             "chiaroscuro rim lighting, crisp hand-pixeled look, 9:16 vertical",
        },
        "sprite_bible": {
            "palette": dict(pixel_engine.BUBBLEGUM_PALETTE),
            "sprites": [],
        },
        "choreography": [],
        "beats": [],
        "concept_art": {},
        "scenes": [],
        "tracks": {
            "v1": [],
            "t1_captions": {"enabled": True, "font_size": 78, "color": "#FFFF00", "margin_v": 340, "src": ""},
            "a1_voice": {"src": "", "volume": 1.0, "muted": False},
            "a2_music": {"src": music_files[0] if music_files else "", "volume": 0.12, "muted": False},
        },
        "final_video": "",
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    save_project(project)
    return project


@app.get("/api/projects/{pid}")
def api_get_project(pid: str):
    return load_project(pid)


@app.get("/api/projects/{pid}/progress")
def api_project_progress(pid: str):
    with _PROGRESS_LOCK:
        return PROGRESS.get(pid, {"pct": 0, "step": ""})


@app.post("/api/projects/{pid}/save")
def api_save_project(pid: str, payload: dict):
    load_project(pid)
    payload["id"] = pid
    save_project(payload)
    return payload


class ResearchReq(BaseModel):
    niche: str
    seed: str = ""


@app.post("/api/research")
def api_research(req: ResearchReq):
    client = get_client()
    return {"ideas": research_facts.research_trends(req.niche, req.seed, client=client)}


class TtsPreviewReq(BaseModel):
    voice: str


@app.post("/api/tts/preview")
async def api_tts_preview(req: TtsPreviewReq):
    safe_name = req.voice.replace("/", "_")
    out_path = os.path.join("shared", f"preview_{safe_name}.mp3")
    await asyncio.to_thread(tts_engine.preview_to_disk, req.voice, out_path)
    return {"url": f"/shared/preview_{safe_name}.mp3"}


class GenScriptReq(BaseModel):
    topic: str
    niche: str


@app.post("/api/projects/{pid}/generate_script")
def api_generate_script(pid: str, req: GenScriptReq):
    project = load_project(pid)
    client = get_client()
    facts = research_facts.fetch_real_facts(req.topic, req.niche)

    # Script generation is text-only: the 2-pass director (plan_concept_art -> build_media)
    # turns it into a locked cast + world and then into narration-synced pixel beats.
    prompt = f"""Topic: {req.topic}
Niche: {req.niche}

VERIFIED REAL-WORLD FACTS (You MUST ground claims in these facts; zero sci-fi or made-up lore unless fiction was requested):
{facts}

{human_wash.HUMAN_SCRIPT_RULES}

Write a captivating 120-145 word spoken Shorts story (~45-55 seconds), told as 8-12
one-sentence narration beats. Keep every sentence filmable as a single dark, cinematic
Dead Cells-style pixel-art frame (realistic human proportions, chiaroscuro rim light):
concrete places, visible actions, real objects.

Return ONLY valid JSON:
{{
  "title": "punchy title <60 chars",
  "script": "full continuous spoken script (120-145 words)",
  "style_bible": {{
    "seed": {project['style_bible'].get('seed', 42424)},
    "character_anchor": "consistent recurring subject/era visual description",
    "visual_anchor": "Dead Cells-style cinematic pixel art, realistic proportions, "
                     "chiaroscuro rim lighting, crisp hand-pixeled look, 9:16 vertical"
  }},
  "scenes": [
    {{"narration_line": "exact sentence(s) from script", "visual_prompt": "concrete visual scene matching this line", "is_hero": true}}
  ]
}}"""

    res = client.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    data = json.loads(res.choices[0].message.content)

    # Auto-expand if too short
    if len(data.get("script", "").split()) < 100:
        exp_prompt = (
            f"This script is too short ({len(data.get('script','').split())} words). "
            "Expand it to 125-145 words across 8-12 one-sentence beats and 6-8 scenes using "
            "concrete verified details while obeying all Anti-Clanker rules. "
            f"Facts:\n{facts}\nReturn the exact same JSON schema."
        )
        res2 = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": exp_prompt}],
            response_format={"type": "json_object"},
        )
        data = json.loads(res2.choices[0].message.content)

    # Auto-wash if clankers or metronome cadence caught
    if human_wash.scan_clankers(data.get("script", "")) or human_wash.check_rhythm_variance(data.get("script", "")):
        washed = human_wash.apply_human_wash(client, data["script"])
        data["script"] = washed["script"]
    # Guarantee the shipped script is clanker-free: the wash is stochastic, the repair is not.
    data["script"] = human_wash.break_mechanical_tricolons(data.get("script", ""))
    for _attempt in range(2):
        if not human_wash.scan_clankers(data["script"]):
            break
        washed = human_wash.apply_human_wash(client, data["script"])
        data["script"] = human_wash.break_mechanical_tricolons(washed["script"])

    new_script = (data.get("script") or "").strip()
    if not new_script:
        raise HTTPException(status_code=502,
                            detail="DeepSeek returned an empty script. Try generating again.")
    old_script = (project.get("script") or "").strip()

    project["topic"] = req.topic
    project["niche"] = req.niche
    project["title"] = data.get("title", req.topic[:50])
    project["ai_draft"] = new_script
    # Regenerating with a NEW topic/prompt must ALWAYS overwrite the editor script (the old
    # `if not project.get("script")` guard kept showing the previous script forever).
    project["script"] = new_script
    project["visual_mode"] = "pixel"
    project["style_bible"] = data.get("style_bible", project["style_bible"])
    project["scenes"] = data.get("scenes", [])
    if new_script != old_script:
        # New narration invalidates the locked cast/world and the previous choreography.
        project["concept_art"] = {}
        project["choreography"] = []
    # Deterministic first pass with the locked ids; build_media re-reads the script with
    # DeepSeek (Pass 2) once the concept art is painted.
    project["beats"] = _plan_beats(new_script, project.get("beats"),
                                   project.get("concept_art"))
    save_project(project)
    return project


class WashTrimReq(BaseModel):
    script: str
    target_seconds: int | None = None
    note: str = ""


@app.post("/api/projects/{pid}/wash_or_trim")
def api_wash_or_trim(pid: str, req: WashTrimReq):
    project = load_project(pid)
    client = get_client()
    target_words = int(req.target_seconds * 2.6) if req.target_seconds else None
    result = human_wash.apply_human_wash(client, req.script, target_words=target_words, note=req.note)
    project["script"] = result["script"]
    save_project(project)
    return result


class BuildMediaReq(BaseModel):
    script: str
    voice: str
    title: str | None = None
    visual_mode: str | None = None
    draft: bool = False          # instant offline pixel art + fast encode (CI / quick preview)


@app.post("/api/projects/{pid}/generate_cast")
async def api_generate_cast(pid: str, req: BuildMediaReq):
    try:
        async with render_lock(pid):
            return await _generate_cast_locked(pid, req)
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=traceback.format_exc())


async def _generate_cast_locked(pid: str, req: BuildMediaReq):
    project = load_project(pid)
    client = get_client()
    script_text = req.script.strip()
    if not script_text:
        raise HTTPException(status_code=400, detail="Script cannot be empty.")

    if req.title:
        project["title"] = req.title.strip()
    project["script"] = script_text
    project["voice"] = req.voice
    project["visual_mode"] = "pixel"

    set_progress(pid, 10, "Designing pixel cast & scene choreography...")
    cast_lib = pixel_engine.load_cast_library()
    saved_cast_summary = [
        {"sprite_id": sid, "name": sp.get("name", sid), "kind": sp.get("kind", "human"), "traits": sp.get("traits", {})}
        for sid, sp in cast_lib.items()
    ]

    choreo_prompt = f"""You are a storyboard director for a dark, cinematic pixel-art Shorts channel
(Dead Cells / Blasphemous look: realistic human proportions, dramatic chiaroscuro rim lighting,
atmospheric dark environments, crisp hand-pixeled sprites - never chibi, never cartoon).
Split this EXACT narration script verbatim into 6 to 8 scenes (do NOT alter or drop a single word).
STRICT PALETTE LOCK for the procedural 64x64 sprites: every color in sprites, sky_hex, and
ground_hex MUST come from the exact Aseprite Bubblegum 16 palette:
{json.dumps(pixel_engine.BUBBLEGUM_16)}
(Use "#16171a" for outlines and "#fafdff" for highlights/eyes.)
Reuse any matching characters from Saved Cast Library by keeping their exact sprite_id, or design new readable 64x64 sprites for a 270x480 scene canvas.
Direct the camera calmly: slow push-ins, slow pans and holds only. No speed lines, no shake, no punch-ins.

Saved Cast Library:
{json.dumps(saved_cast_summary)}

Script:
\"\"\"{script_text}\"\"\"

Return ONLY valid JSON:
{{
  "palette_name": "Bubblegum 16",
  "sprites": [
    {{
      "sprite_id": "snake_case_id",
      "name": "Readable Name",
      "kind": "human|animal|vehicle|prop",
      "colors": {{"primary": "#ff2674", "secondary": "#234975", "skin_or_detail": "#ff80a4", "accent": "#ffd100"}},
      "traits": {{"hat": "none|fedora|cap|helmet|cowboy", "hair": "short|long|bald", "glasses": "none|sunglasses|round", "held_item": "none|flashlight|briefcase|clipboard", "vehicle_type": "car|truck|police|helicopter", "siren": false, "headlights": true, "species": "optional animal", "prop_type": "optional prop"}}
    }}
  ],
  "choreography": [
    {{
      "narration_line": "exact verbatim sentence(s) from script",
      "bg_style": "night_road|pine_woods|diner|city|lab|ocean",
      "sky_hex": "#430067",
      "ground_hex": "#234975",
      "actors": [
        {{"sprite_id": "matching_id", "anim": "idle|run|jolt|drive|talk|duck|fall", "x_start": 0.25, "x_end": 0.65, "y": 0.72, "scale": 2, "flip": false}}
      ],
      "fx": "rain|dust|flash|none",
      "camera": "static|pan_left|zoom_in"
    }}
  ]
}}"""

    res = await asyncio.to_thread(
        client.chat.completions.create,
        model="deepseek-chat",
        messages=[{"role": "user", "content": choreo_prompt}],
        response_format={"type": "json_object"},
    )
    data = json.loads(res.choices[0].message.content)
    palette = pixel_engine.resolve_palette("Bubblegum 16")

    def _lock_sprite_colors(sp_dict: dict):
        cols = sp_dict.get("colors") if isinstance(sp_dict.get("colors"), dict) else {}
        sp_dict["colors"] = {
            "primary": pixel_engine.snap_hex_to_bubblegum(cols.get("primary", "#ff2674"), "#ff2674"),
            "secondary": pixel_engine.snap_hex_to_bubblegum(cols.get("secondary", "#234975"), "#234975"),
            "skin_or_detail": pixel_engine.snap_hex_to_bubblegum(cols.get("skin_or_detail", "#ff80a4"), "#ff80a4"),
            "accent": pixel_engine.snap_hex_to_bubblegum(cols.get("accent", "#ffd100"), "#ffd100"),
        }

    raw_sprites = data.get("sprites", [])
    sprites = []
    sprite_map = {}
    for sp in raw_sprites:
        sid = str(sp.get("sprite_id", "")).strip()
        if not sid:
            continue
        if sid in cast_lib:
            merged = dict(cast_lib[sid])
            merged["vetted"] = True
            merged["from_library"] = True
        else:
            merged = dict(sp)
            merged["vetted"] = False
            merged["from_library"] = False
        _lock_sprite_colors(merged)
        merged["edit_note"] = ""
        merged["preview_src"] = f"/projects/{pid}/preview/sprite_{sid}.png"
        sprites.append(merged)
        sprite_map[sid] = merged

    choreography = data.get("choreography", [])
    for sc in choreography:
        sc["sky_hex"] = pixel_engine.snap_hex_to_bubblegum(sc.get("sky_hex", "#430067"), "#430067")
        sc["ground_hex"] = pixel_engine.snap_hex_to_bubblegum(sc.get("ground_hex", "#234975"), "#234975")
    if not choreography:
        choreography = [{
            "narration_line": script_text,
            "bg_style": "night_road",
            "sky_hex": palette["sky_bot"],
            "ground_hex": palette["ground_top"],
            "actors": [{"sprite_id": sprites[0]["sprite_id"], "anim": "idle", "x_start": 0.5, "x_end": 0.5, "y": 0.72, "scale": 2, "flip": False}] if sprites else [],
            "fx": "none",
            "camera": "static",
        }]

    preview_dir = os.path.join("projects", pid, "preview")
    os.makedirs(preview_dir, exist_ok=True)

    set_progress(pid, 40, "Rendering sprite previews...")
    for sp in sprites:
        out_png = os.path.join(preview_dir, f"sprite_{sp['sprite_id']}.png")
        await asyncio.to_thread(pixel_engine.render_sprite_preview, sp, palette, out_png, 4)

    total_sc = len(choreography)
    set_progress(pid, 55, f"Rendering scene GIF 0/{total_sc}...")

    def _render_all_gifs():
        done = 0
        def _gif_job(idx: int, sc: dict):
            gif_path = os.path.join(preview_dir, f"scene_{idx}.gif")
            pixel_engine.render_scene_gif(sc, sprite_map, palette, gif_path)
            return idx

        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = [ex.submit(_gif_job, idx, sc) for idx, sc in enumerate(choreography)]
            for fut in as_completed(futs):
                idx = fut.result()
                choreography[idx]["gif_src"] = f"/projects/{pid}/preview/scene_{idx}.gif"
                with _PROGRESS_LOCK:
                    done += 1
                    pct = 55 + int(40 * done / max(1, total_sc))
                    PROGRESS[pid] = {"pct": pct, "step": f"Rendering scene GIF {done}/{total_sc}..."}

    await asyncio.to_thread(_render_all_gifs)

    project["sprite_bible"] = {"palette": palette, "sprites": sprites}
    project["choreography"] = choreography
    project["scenes"] = [
        {"narration_line": sc.get("narration_line", ""), "visual_prompt": f"Pixel scene: {sc.get('bg_style', '')}", "is_hero": idx < 2}
        for idx, sc in enumerate(choreography)
    ]
    save_project(project)
    set_progress(pid, 100, "Done!")
    return project


class RedrawSpriteReq(BaseModel):
    sprite_id: str
    edit_note: str = ""


@app.post("/api/projects/{pid}/redraw_sprite")
async def api_redraw_sprite(pid: str, req: RedrawSpriteReq):
    project = load_project(pid)
    client = get_client()
    sb = project.get("sprite_bible", {})
    palette = pixel_engine.resolve_palette(sb.get("palette"))
    sprites = sb.get("sprites", [])
    target_idx = next((i for i, s in enumerate(sprites) if s.get("sprite_id") == req.sprite_id), None)
    if target_idx is None:
        raise HTTPException(status_code=404, detail=f"Sprite {req.sprite_id} not found")

    old_sprite = sprites[target_idx]
    redraw_prompt = f"""Update this 64x64 pixel sprite definition to apply the artist's edit note while keeping the same sprite_id and strictly locking all colors to Aseprite Bubblegum 16:
{json.dumps(pixel_engine.BUBBLEGUM_16)}

Current Sprite JSON:
{json.dumps(old_sprite)}

Artist Edit Note: "{req.edit_note or 'Refine silhouette, colors, and readability'}"

Return ONLY valid JSON for the single updated sprite with keys: sprite_id, name, kind (human|animal|vehicle|prop), colors (primary, secondary, skin_or_detail, accent — strictly Bubblegum 16 hexes), traits (hat, hair, glasses, held_item, vehicle_type, siren, headlights, species, prop_type)."""

    res = await asyncio.to_thread(
        client.chat.completions.create,
        model="deepseek-chat",
        messages=[{"role": "user", "content": redraw_prompt}],
        response_format={"type": "json_object"},
    )
    updated = json.loads(res.choices[0].message.content)
    cols = updated.get("colors") if isinstance(updated.get("colors"), dict) else {}
    updated["colors"] = {
        "primary": pixel_engine.snap_hex_to_bubblegum(cols.get("primary", "#ff2674"), "#ff2674"),
        "secondary": pixel_engine.snap_hex_to_bubblegum(cols.get("secondary", "#234975"), "#234975"),
        "skin_or_detail": pixel_engine.snap_hex_to_bubblegum(cols.get("skin_or_detail", "#ff80a4"), "#ff80a4"),
        "accent": pixel_engine.snap_hex_to_bubblegum(cols.get("accent", "#ffd100"), "#ffd100"),
    }
    updated["sprite_id"] = req.sprite_id
    updated["vetted"] = False
    updated["edit_note"] = req.edit_note
    updated["preview_src"] = f"/projects/{pid}/preview/sprite_{req.sprite_id}.png"
    sprites[target_idx] = updated

    preview_dir = os.path.join("projects", pid, "preview")
    os.makedirs(preview_dir, exist_ok=True)
    await asyncio.to_thread(
        pixel_engine.render_sprite_preview,
        updated,
        palette,
        os.path.join(preview_dir, f"sprite_{req.sprite_id}.png"),
        4,
    )

    sprite_map = {s["sprite_id"]: s for s in sprites if s.get("sprite_id")}
    choreography = project.get("choreography", [])
    for idx, sc in enumerate(choreography):
        actor_ids = {a.get("sprite_id") for a in sc.get("actors", [])}
        if req.sprite_id in actor_ids:
            gif_path = os.path.join(preview_dir, f"scene_{idx}.gif")
            await asyncio.to_thread(pixel_engine.render_scene_gif, sc, sprite_map, palette, gif_path)
            sc["gif_src"] = f"/projects/{pid}/preview/scene_{idx}.gif"

    project["sprite_bible"]["sprites"] = sprites
    save_project(project)
    return project


class RefreshSceneGifReq(BaseModel):
    scene_idx: int
    scene: dict


@app.post("/api/projects/{pid}/refresh_scene_gif")
async def api_refresh_scene_gif(pid: str, req: RefreshSceneGifReq):
    project = load_project(pid)
    choreo = project.get("choreography", [])
    if req.scene_idx < 0 or req.scene_idx >= len(choreo):
        raise HTTPException(status_code=404, detail="Scene index out of range")
    choreo[req.scene_idx] = req.scene
    sb = project.get("sprite_bible", {})
    palette = pixel_engine.resolve_palette(sb.get("palette"))
    sprite_map = {s["sprite_id"]: s for s in sb.get("sprites", []) if s.get("sprite_id")}
    preview_dir = os.path.join("projects", pid, "preview")
    gif_path = os.path.join(preview_dir, f"scene_{req.scene_idx}.gif")
    await asyncio.to_thread(pixel_engine.render_scene_gif, req.scene, sprite_map, palette, gif_path)
    choreo[req.scene_idx]["gif_src"] = f"/projects/{pid}/preview/scene_{req.scene_idx}.gif"
    save_project(project)
    return {"ok": True, "gif_src": choreo[req.scene_idx]["gif_src"]}


class SaveCastReq(BaseModel):
    sprite: dict | None = None
    palette: dict | None = None
    pid: str | None = None
    sprite_id: str | None = None


@app.post("/api/cast/save")
def api_save_cast(req: SaveCastReq):
    sprite_def = req.sprite
    palette = req.palette
    if sprite_def is None and req.pid and req.sprite_id:
        proj = load_project(req.pid)
        sb = proj.get("sprite_bible", {})
        palette = palette or sb.get("palette")
        sprite_def = next((s for s in sb.get("sprites", []) if s.get("sprite_id") == req.sprite_id), None)
    if not sprite_def or not sprite_def.get("sprite_id"):
        raise HTTPException(status_code=400, detail="Valid sprite definition is required.")
    lib = pixel_engine.save_to_cast_library(sprite_def, palette=palette)
    return {"ok": True, "cast_library": lib}

class ConceptArtReq(BaseModel):
    force: bool = False
    draft: bool = False          # paint the deterministic offline draft frame instead of a provider


@app.post("/api/projects/{pid}/plan_concept_art")
async def api_plan_concept_art(pid: str, req: ConceptArtReq | None = None):
    """Pass 1: DeepSeek reads the whole script -> locked cast/world bible -> painted PNGs."""
    try:
        async with render_lock(pid):
            project = load_project(pid)
            project = await asyncio.to_thread(
                plan_concept_art_for, project, bool(req and req.force), 2, 90,
                bool(req and req.draft),
            )
            set_progress(pid, 100, "Concept art locked.")
            return {"ok": True, "project": project, "concept_art": project.get("concept_art", {})}
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=traceback.format_exc())


class RegenerateConceptReq(BaseModel):
    kind: str = "character"          # "character" | "environment"
    id: str
    visual_dna: str | None = None    # optional edit before repaint
    new_seed: bool = True            # True -> a fresh look, False -> repaint the same seed


@app.post("/api/projects/{pid}/concept_art/regenerate")
async def api_regenerate_concept(pid: str, req: RegenerateConceptReq):
    """Repaint ONE locked asset (per-card Regenerate) and re-choreograph the beats."""
    try:
        async with render_lock(pid):
            project = load_project(pid)
            script = (project.get("script") or "").strip()
            concept = _normalize_concept(project.get("concept_art"))
            bucket = "characters" if req.kind == "character" else "environments"
            asset = next((a for a in concept[bucket] if str(a.get("id")) == req.id), None)
            if asset is None:
                raise HTTPException(status_code=404,
                                    detail=f"{req.kind} '{req.id}' is not in the concept bible.")
            if req.visual_dna and req.visual_dna.strip():
                asset["visual_dna"] = req.visual_dna.strip()
            if req.new_seed:
                asset["seed"] = _art_seed(asset.get("seed"), 13 + random.randint(1, 97))
            set_progress(pid, 20, f"Repainting {asset.get('name') or asset['id']}...")
            await asyncio.to_thread(_paint_concept_asset, pid, asset, req.kind,
                                    bool(project.get("draft_mode")))
            if script:
                project["beats"] = _plan_beats(script, project.get("beats"), concept)
            project["concept_art"] = concept
            save_project(project)
            set_progress(pid, 100, "Concept art updated.")
            return {"ok": True, "project": project, "concept_art": concept, "asset": asset}
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=traceback.format_exc())


class RenderPixelReq(BaseModel):
    choreography: list[dict] | None = None
    voice: str | None = None
    title: str | None = None
    draft: bool = False


@app.post("/api/projects/{pid}/render_pixel_video")
async def api_render_pixel_video(pid: str, req: RenderPixelReq | None = None):
    async with render_lock(pid):
        return await _render_pixel_video_locked(pid, req)


async def _render_pixel_video_locked(pid: str, req: RenderPixelReq | None = None):
    project = load_project(pid)
    if req:
        if req.voice:
            project["voice"] = req.voice
        if req.title:
            project["title"] = req.title.strip()

    project["visual_mode"] = "pixel"
    draft = bool(req and req.draft) or bool(project.get("draft_mode"))
    project["draft_mode"] = draft
    script_text = (project.get("script", "")).strip()
    if not script_text:
        raise HTTPException(status_code=400, detail="Script cannot be empty.")

    # ---- Pass 1: lock the cast + world (concept art painted once, reused everywhere) ----
    set_progress(pid, 6, "Pass 1: designing the locked cast & worlds (concept art)...")
    project = await asyncio.to_thread(plan_concept_art_for, project, False, 7, 8, draft)
    concept = _normalize_concept(project.get("concept_art"))
    hero_frames = {
        str(c["id"]): os.path.join("projects", pid, "concept", f"{c['id']}.png")
        for c in concept["characters"]
    }

    # ---- Pass 2: reread the script WITH the locked bible -> literal sentence beats ----
    set_progress(pid, 12, "Pass 2: rereading the script against the locked concept art...")
    raw_beats = project.get("beats") or []
    if req and req.choreography:
        # The vetting screen may re-group the storyboard: keep its sentence splits,
        # then let the beat planner re-choreograph them against the locked ids.
        project["choreography"] = req.choreography
        raw_beats = [{"narration_line": str(c.get("narration_line", "")).strip()}
                     for c in req.choreography if isinstance(c, dict)]
    beats = _plan_beats(script_text, raw_beats, concept)
    try:
        staged = await asyncio.to_thread(_request_beats, get_client(), script_text, concept)
        if staged:
            beats = _plan_beats(script_text, staged, concept) or beats
    except Exception:
        traceback.print_exc()
    if not beats:
        beats = _plan_beats(script_text, None, concept)
    if not beats:
        raise HTTPException(status_code=400, detail="Could not plan narration beats from the script.")
    project["beats"] = beats
    save_project(project)
    set_progress(pid, 15, f"Planned {len(beats)} narration-synced pixel beats.")

    ep_dir = os.path.join("projects", pid)
    media_dir = os.path.join(ep_dir, "media")
    t1 = project["tracks"]["t1_captions"]

    set_progress(pid, 16, "Generating human voiceover & captions...")
    tts_res = await _render_voice(
        script_text, project["voice"], ep_dir,
        font_size=int(t1.get("font_size", 78)),
        color_hex=t1.get("color", "#FFFF00"),
        margin_v=int(t1.get("margin_v", 340)),
    )
    project["last_voiced_script"] = script_text
    project["voice_words"] = tts_res.get("words") or []
    project["tracks"]["a1_voice"]["src"] = f"/projects/{pid}/voice.mp3"
    project["tracks"]["t1_captions"]["src"] = f"/projects/{pid}/subs.ass"

    # Force-matched clip lengths: edge-tts WordBoundary stamps -> exact cut points.
    beat_durs = _beat_durations(beats, tts_res.get("words"), tts_res["duration"])
    set_progress(pid, 20, f"Painting beat 0/{len(beats)} (AI pixel art)...")
    project["tracks"]["v1"] = await asyncio.to_thread(
        _render_beat_clips, pid, beats, beat_durs, media_dir, concept, hero_frames,
        20, 65, draft,
    )
    out_mp4 = os.path.join(ep_dir, "final.mp4")
    set_progress(pid, 90, "Stitching 1080p60 final.mp4...")
    comp = await asyncio.to_thread(media_engine.compile_timeline, project, out_mp4, ".", draft)
    if not comp["ok"]:
        raise HTTPException(status_code=500, detail=f"FFmpeg render error: {comp['error']}")

    project["final_video"] = f"/projects/{pid}/final.mp4"
    project["status"] = "rendered"
    save_project(project)
    set_progress(pid, 100, "Done!")
    return project


@app.post("/api/projects/{pid}/build_media")
async def api_build_media(pid: str, req: BuildMediaReq):
    try:
        async with render_lock(pid):
            return await _build_media_locked(pid, req)
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=traceback.format_exc())


async def _build_media_locked(pid: str, req: BuildMediaReq):
    project = load_project(pid)
    script_text = req.script.strip()
    if not script_text:
        raise HTTPException(status_code=400, detail="Script cannot be empty.")

    if req.title:
        project["title"] = req.title.strip()
    project["script"] = script_text
    project["voice"] = req.voice
    project["visual_mode"] = "pixel"

    save_project(project)
    set_progress(pid, 5, "Pixel mode: planning narration-synced beats (Dead Cells style)...")
    # Already inside render_lock(pid): call the unlocked implementation, not the wrapper.
    # Beats (not the optional cast storyboard) drive V1, so build_media needs no GIF pass.
    return await _render_pixel_video_locked(
        pid, RenderPixelReq(voice=req.voice, title=req.title, draft=req.draft)
    )


@app.post("/api/projects/{pid}/upload_clip")
async def api_upload_clip(pid: str, clip_id: str = Form(...), file: UploadFile = File(...)):
    project = load_project(pid)
    media_dir = os.path.join("projects", pid, "media")
    os.makedirs(media_dir, exist_ok=True)
    dest_name = f"custom_{clip_id}_{file.filename}"
    dest_path = os.path.join(media_dir, dest_name)
    with open(dest_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    for c in project["tracks"]["v1"]:
        if c["id"] == clip_id:
            c["src"] = f"/projects/{pid}/media/{dest_name}"
            c["type"] = "image" if dest_name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) else "video"
            break
    save_project(project)
    return project


class AiEditReq(BaseModel):
    instruction: str


@app.post("/api/projects/{pid}/ai_edit")
async def api_ai_edit(pid: str, req: AiEditReq):
    try:
        return await _ai_edit_locked(pid, req)
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=traceback.format_exc())


async def _ai_edit_locked(pid: str, req: AiEditReq):
    project = load_project(pid)
    tracks = project.setdefault("tracks", {})
    tracks.setdefault("v1", [])
    tracks.setdefault("t1_captions", {"enabled": True, "font_size": 78, "color": "#FFFF00", "margin_v": 340, "src": ""})
    tracks.setdefault("a1_voice", {"src": "", "volume": 1.0, "muted": False})
    tracks.setdefault("a2_music", {"src": "", "volume": 0.12, "muted": False})
    project.setdefault("script", "")
    before_font = int(tracks["t1_captions"].get("font_size", 78))
    before_music_vol = float(tracks["a2_music"].get("volume", 0.12))
    client = get_client()
    prompt = f"""You are a 6,000-hour senior DaVinci Resolve & viral Shorts editor.
Current Project JSON:
{json.dumps({"script": project["script"], "tracks": project["tracks"]}, indent=2)}

User Edit Request: "{req.instruction}"

Return ONLY valid JSON:
{{
  "reply": "short, concrete response explaining what you changed",
  "operations": [
    {{"action": "remove_clip|trim_clip|reorder_clips|update_audio|update_captions|rewrite_script", "params": {{}}}}
  ],
  "auto_render": true
}}
Supported params:
- remove_clip: {{"clip_id": "clip_2"}}
- trim_clip: {{"clip_id": "clip_1", "duration": 2.5, "trim_in": 0.0}}
- reorder_clips: {{"order": ["clip_2", "clip_1", ...]}}
- update_audio: {{"track": "a1_voice|a2_music", "volume": 0.1, "muted": false, "src": "/shared/..."}}
- update_captions: {{"enabled": true, "font_size": 84, "color": "#00FFAA", "margin_v": 340}}
- rewrite_script: {{"script": "new full script"}}"""

    res = client.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    ai_res = json.loads(res.choices[0].message.content)
    if not isinstance(ai_res, dict):
        raise HTTPException(status_code=502, detail="AI editor returned malformed JSON (not an object).")
    ops = ai_res.get("operations") or []
    if not isinstance(ops, list):
        ops = []

    for op in ops:
        if not isinstance(op, dict):
            continue
        act = op.get("action")
        p = op.get("params") if isinstance(op.get("params"), dict) else {}
        if act == "remove_clip":
            tracks["v1"] = [c for c in tracks["v1"] if c["id"] != p.get("clip_id")]
        elif act == "trim_clip":
            for c in tracks["v1"]:
                if c["id"] == p.get("clip_id"):
                    if p.get("duration") is not None:
                        c["duration"] = max(0.8, float(p["duration"]))
                    if p.get("trim_in") is not None:
                        c["trim_in"] = max(0.0, float(p["trim_in"]))
        elif act == "reorder_clips" and isinstance(p.get("order"), list):
            by_id = {c["id"]: c for c in tracks["v1"]}
            ordered = [by_id[cid] for cid in p["order"] if cid in by_id]
            seen = {c["id"] for c in ordered}
            tracks["v1"] = ordered + [c for c in tracks["v1"] if c["id"] not in seen]
        elif act == "update_audio":
            name = p.get("track") if p.get("track") in ("a1_voice", "a2_music") else "a2_music"
            trk = tracks.setdefault(name, {"src": "", "volume": 0.12, "muted": False})
            if p.get("volume") is not None:
                trk["volume"] = min(2.0, max(0.0, float(p["volume"])))
            if p.get("muted") is not None:
                trk["muted"] = bool(p["muted"])
            if p.get("src"):
                trk["src"] = str(p["src"])
        elif act == "update_captions":
            t1 = tracks["t1_captions"]
            if p.get("enabled") is not None:
                t1["enabled"] = bool(p["enabled"])
            if p.get("font_size") is not None:
                t1["font_size"] = min(160, max(24, int(float(p["font_size"]))))
            if p.get("color"):
                t1["color"] = str(p["color"])
            if p.get("margin_v") is not None:
                t1["margin_v"] = min(1200, max(0, int(float(p["margin_v"]))))
        elif act == "rewrite_script" and str(p.get("script", "")).strip():
            project["script"] = str(p["script"]).strip()
            v1 = tracks["v1"]

    if not tracks["v1"]:
        save_project(project)
        raise HTTPException(status_code=400, detail="That edit would remove every clip on V1. Timeline left unchanged; ask the AI to trim instead of delete.")

    # Keep the stored beat plan parallel to V1: structural edits (remove/reorder/custom upload)
    # that break the 1:1 beat->clip mapping drop it, so a later rebuild re-plans from the
    # script instead of trusting cuts that no longer match the narration.
    old_beats = project.get("beats") or []
    if old_beats:
        by_line = {b.get("narration_line"): b for b in old_beats}
        kept = [by_line.get(c.get("narration_line") or "") for c in tracks["v1"]]
        project["beats"] = kept if all(kept) else []

    # Deterministic intent safety net: LLMs occasionally return an operation with empty params,
    # so verify the two most common directions actually landed before re-rendering.
    low = req.instruction.lower()
    t1 = tracks["t1_captions"]
    if re.search(r"caption|subtitle|text", low) and re.search(r"bigger|larger|increase|huge", low):
        if int(t1.get("font_size", 78)) <= before_font:
            t1["font_size"] = min(140, int(round(before_font * 1.15)))
    a2 = tracks["a2_music"]
    if re.search(r"music|background|soundtrack|audio", low) and re.search(r"lower|quieter|reduce|softer|down", low):
        if float(a2.get("volume", 0.12)) >= before_music_vol:
            a2["volume"] = round(max(0.02, before_music_vol * 0.6), 3)

    save_project(project)
    if ai_res.get("auto_render", True):
        project = await api_mend_and_render(pid)
    return {"reply": ai_res.get("reply", "Edits applied."), "project": project}


@app.post("/api/projects/{pid}/mend_and_render")
async def api_mend_and_render(pid: str):
    try:
        async with render_lock(pid):
            return await _mend_and_render_locked(pid)
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=traceback.format_exc())


async def _mend_and_render_locked(pid: str):
    project = load_project(pid)
    ep_dir = os.path.join("projects", pid)
    t1 = project["tracks"]["t1_captions"]
    draft = bool(project.get("draft_mode"))

    set_progress(pid, 15, "Generating human voiceover & captions...")

    # Re-generate voice/subs if script changed or subs need restyling
    script_changed = project["script"].strip() != project.get("last_voiced_script", "").strip()
    voice_path = os.path.join(ep_dir, "voice.mp3")
    subs_path = os.path.join(ep_dir, "subs.ass")
    saved_words = project.get("voice_words") or []
    if script_changed or not os.path.exists(voice_path):
        tts_res = await _render_voice(
            project["script"], project["voice"], ep_dir,
            font_size=int(t1.get("font_size", 78)),
            color_hex=t1.get("color", "#FFFF00"),
            margin_v=int(t1.get("margin_v", 340)),
        )
        project["last_voiced_script"] = project["script"]
        project["voice_words"] = tts_res.get("words") or []
        project["tracks"]["a1_voice"]["src"] = f"/projects/{pid}/voice.mp3"
        project["tracks"]["t1_captions"]["src"] = f"/projects/{pid}/subs.ass"
        voice_dur = tts_res["duration"]
    elif saved_words:
        # Script unchanged: the narration is already on disk, and only the caption style can
        # differ. Rebuild subs.ass from the stored WordBoundary stamps instead of streaming
        # the whole voiceover again (edge-tts runs at ~1x realtime, so this saves seconds
        # to a minute on every AI edit that only restyles captions or ducks the music).
        tts_engine.build_ass_from_words(
            saved_words, subs_path,
            font_size=int(t1.get("font_size", 78)),
            color_hex=t1.get("color", "#FFFF00"),
            margin_v=int(t1.get("margin_v", 340)),
        )
        voice_dur = await asyncio.to_thread(tts_engine.get_audio_duration, voice_path)
    else:
        # Legacy project without stored word stamps: synthesize once to capture them.
        tts_res = await _render_voice(
            project["script"], project["voice"], ep_dir,
            font_size=int(t1.get("font_size", 78)),
            color_hex=t1.get("color", "#FFFF00"),
            margin_v=int(t1.get("margin_v", 340)),
        )
        project["voice_words"] = tts_res.get("words") or []
        voice_dur = tts_res["duration"]

    # AI Mend: a rewritten script invalidates the old beats, so re-plan + re-render them;
    # otherwise just stretch/align the existing clips to cover voice_dur + xfade overlap.
    stored = project.get("concept_art") or {}
    concept = _normalize_concept(stored)
    if not (stored.get("characters") and stored.get("environments")):
        set_progress(pid, 14, "Pass 1: rebuilding the locked cast & worlds...")
        project = await asyncio.to_thread(plan_concept_art_for, project, False, 14, 6, draft)
        concept = _normalize_concept(project.get("concept_art"))
    hero_frames = {
        str(c["id"]): os.path.join("projects", pid, "concept", f"{c['id']}.png")
        for c in concept.get("characters", [])
    }
    v1 = project["tracks"]["v1"]
    if script_changed or not v1:
        script_text = project["script"].strip()
        # A stored plan only helps when the script itself did not change.
        beats = [] if script_changed else _plan_beats(script_text, project.get("beats") or [], concept)
        if not beats or _word_coverage(beats, script_text) < 0.995:
            beats = _plan_beats(script_text, None, concept)
        try:
            staged = await asyncio.to_thread(_request_beats, get_client(), script_text, concept)
            beats = _plan_beats(script_text, staged, concept) or beats
        except Exception:
            traceback.print_exc()
        if not beats:
            raise HTTPException(status_code=400, detail="Could not plan narration beats from the script.")
        project["beats"] = beats
        beat_durs = _beat_durations(beats, project.get("voice_words") or [], voice_dur)
        media_dir = os.path.join(ep_dir, "media")
        set_progress(pid, 70 if script_changed else 15, "Painting narration-synced beats (AI pixel art)...")
        project["tracks"]["v1"] = await asyncio.to_thread(
            _render_beat_clips, pid, beats, beat_durs, media_dir, concept, hero_frames,
            20, 65, draft,
        )
    elif v1:
        stored_beats = project.get("beats") or []
        exact = []
        if _beats_are_locked(stored_beats, project["script"]) and len(stored_beats) == len(v1):
            # Voice regenerated for the same script: keep every cut on its spoken word
            # instead of merely stretching the old clips proportionally.
            exact = _beat_durations(stored_beats, project.get("voice_words") or [], voice_dur)
        if exact:
            for c, d in zip(v1, exact):
                c["duration"] = d
        else:
            xfade_total = XFADE_DUR * max(0, len(v1) - 1)
            needed = voice_dur + xfade_total
            current = sum(float(c.get("duration", 3.0)) for c in v1)
            if current > 0 and abs(current - needed) > 0.3:
                ratio = needed / current
                for c in v1:
                    c["duration"] = max(1.0, round(float(c["duration"]) * ratio, 2))

    out_mp4 = os.path.join(ep_dir, "final.mp4")
    set_progress(pid, 90, "Stitching 1080p60 final.mp4...")
    comp = await asyncio.to_thread(media_engine.compile_timeline, project, out_mp4, ".", draft)
    if not comp["ok"]:
        raise HTTPException(status_code=500, detail=f"FFmpeg render error: {comp['error']}")

    project["final_video"] = f"/projects/{pid}/final.mp4"
    project["status"] = "rendered"
    save_project(project)
    set_progress(pid, 100, "Done!")
    return project


@app.get("/api/projects/{pid}/download")
def api_download(pid: str):
    out_mp4 = os.path.join("projects", pid, "final.mp4")
    if not os.path.exists(out_mp4):
        raise HTTPException(status_code=404, detail="Video not rendered yet.")
    return FileResponse(
        out_mp4,
        media_type="video/mp4",
        headers={"Content-Disposition": f'attachment; filename="{pid}.mp4"'},
    )
