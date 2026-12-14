"""FastAPI server for the deterministic Bubblegum-16 isometric Shorts studio.

Pipeline:
  topic -> DeepSeek script -> Pass 1 concept lock (cast + worlds, CC0 8-way
  actor/creature sheets + tileset previews in projects/{pid}/concept) -> TTS +
  WordBoundary -> Pass 2 beat choreography -> Godot 4.8 Movie Maker stage ->
  single-pass FFmpeg transcode to 1080x1920.
"""
import json
import os
import re
import threading
import time
from typing import Any

from dotenv import load_dotenv, set_key
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

import asset_pack
import godot_engine
import human_wash
import media_engine
import pixel_engine as pe
import research_facts
import stage_engine
import tts_engine

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
PROJECTS_DIR = os.path.join(BASE_DIR, "projects")
SHARED_DIR = os.path.join(BASE_DIR, "shared")
STATIC_DIR = os.path.join(BASE_DIR, "static")
load_dotenv(ENV_PATH)
os.makedirs(PROJECTS_DIR, exist_ok=True)
os.makedirs(SHARED_DIR, exist_ok=True)

app = FastAPI(title="Bubblegum-16 Pixel Studio")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/projects", StaticFiles(directory=PROJECTS_DIR), name="projects")
app.mount("/shared", StaticFiles(directory=SHARED_DIR), name="shared")

DEFAULT_NICHES = [
    "Mystery & Suspense",
    "Weird Science & Animal Facts",
    "Stoicism & Dark Psychology",
    "Movie Breakdowns",
    "History What-Ifs",
]
NICHES_PATH = os.path.join(SHARED_DIR, "niches.json")
DEFAULT_VOICE = tts_engine.VOICES[0]["id"]
BP_KINDS = ("glow_orb", "accretion_disk", "beam_jet", "voxel_box", "organic_body", "particle_emitter")

_PROGRESS: dict[str, dict[str, Any]] = {}
_PROGRESS_LOCK = threading.Lock()
_RENDER_LOCK = threading.Lock()


def _set_progress(pid: str, pct: int, step: str, **extra):
    with _PROGRESS_LOCK:
        cur = _PROGRESS.get(pid, {})
        cur.update({"pct": int(max(0, min(100, pct))), "step": step,
                    "updated_at": time.time(), **extra})
        _PROGRESS[pid] = cur


def _get_progress(pid: str) -> dict:
    with _PROGRESS_LOCK:
        return dict(_PROGRESS.get(pid, {"pct": 0, "step": ""}))


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _stable_int(*parts) -> int:
    return research_facts._stable_int(*[str(p) for p in parts])


def _load_niches() -> list[str]:
    if os.path.exists(NICHES_PATH):
        try:
            data = json.loads(open(NICHES_PATH, "r", encoding="utf-8").read())
            if isinstance(data, list) and data:
                return [str(x) for x in data]
        except Exception:
            pass
    return list(DEFAULT_NICHES)


def _save_niches(items: list[str]):
    with open(NICHES_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2)


def _api_key() -> str:
    return (os.getenv("DEEPSEEK_API_KEY") or "").strip()


def _deepseek_client():
    key = _api_key()
    if not key:
        return None
    from openai import OpenAI
    return OpenAI(api_key=key, base_url="https://api.deepseek.com")


def _safe_pid(pid: str) -> str:
    if not pid or not re.fullmatch(r"[A-Za-z0-9_-]{3,80}", pid):
        raise HTTPException(status_code=400, detail="Invalid project id")
    return pid


def _project_dir(pid: str) -> str:
    return os.path.join(PROJECTS_DIR, _safe_pid(pid))


def _project_path(pid: str) -> str:
    return os.path.join(_project_dir(pid), "project.json")


def _default_tracks() -> dict:
    return {
        "v1": [],
        "t1_captions": {
            # The Godot stage renders the PMD dialogue box itself; yellow .ass
            # subtitles must never burn over the speaker name bar.
            "enabled": False, "font_size": 78, "color": "#ffd100",
            "margin_v": 340, "src": "",
        },
        "a1_voice": {"src": "", "muted": False, "volume": 1.0},
        "a2_music": {"src": media_engine.MUSIC_BED_WEB, "muted": False, "volume": 0.12},
    }


def _ensure_project_shape(p: dict) -> dict:
    p.setdefault("id", "")
    p.setdefault("title", "Untitled Short")
    p.setdefault("niche", DEFAULT_NICHES[0])
    p.setdefault("topic", "")
    p.setdefault("script", "")
    p.setdefault("ai_draft", "")
    p.setdefault("last_voiced_script", "")
    p.setdefault("voice", DEFAULT_VOICE)
    p.setdefault("visual_mode", "pixel")
    p.setdefault("engine", "bubblegum16-iso")
    p.setdefault("status", "draft")
    p.setdefault("final_video", "")
    p.setdefault("final_rev", 0)
    p.setdefault("style_bible", {"engine": "bubblegum16-iso", "palette": "Bubblegum-16",
                                 "projection": "2:1 isometric", "fps": 30})
    ca = p.get("concept_art")
    if not isinstance(ca, dict):
        ca = {}
    ca.setdefault("characters", [])
    ca.setdefault("environments", [])
    ca.setdefault("warning", "")
    p["concept_art"] = ca
    p.setdefault("beats", [])
    p.setdefault("artifacts", {})
    tracks = p.get("tracks")
    if not isinstance(tracks, dict):
        tracks = _default_tracks()
    for k, v in _default_tracks().items():
        tracks.setdefault(k, v)
    for k, v in _default_tracks()["t1_captions"].items():
        tracks["t1_captions"].setdefault(k, v)
    for k, v in _default_tracks()["a1_voice"].items():
        tracks["a1_voice"].setdefault(k, v)
    for k, v in _default_tracks()["a2_music"].items():
        tracks["a2_music"].setdefault(k, v)
    tracks.setdefault("v1", [])
    # Hard rule: while the Pokemon-style dialogue box is drawing lines, the .ass
    # caption track stays disabled so yellow subtitles never cover the HUD.
    tracks["t1_captions"]["enabled"] = False
    p["tracks"] = tracks
    p.setdefault("updated_at", time.strftime("%Y-%m-%dT%H:%M:%S"))
    return p


def _load_project(pid: str) -> dict:
    path = _project_path(pid)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail=f"Project {pid} not found")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.loads(fh.read())
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Corrupt project.json: {e}")
    return _ensure_project_shape(data)


def _save_project(p: dict):
    p["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    os.makedirs(_project_dir(p["id"]), exist_ok=True)
    path = _project_path(p["id"])
    tmp = f"{path}.{os.getpid()}.{time.time_ns()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(p, fh, indent=2, ensure_ascii=False)
    # Windows can transiently lock the target (antivirus, a reader mid-close),
    # so retry the atomic swap instead of failing the whole render.
    last_error = None
    for _ in range(25):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last_error = e
            time.sleep(0.04)
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise last_error or RuntimeError(f"could not save {path}")


def _list_projects() -> list[dict]:
    out = []
    if not os.path.isdir(PROJECTS_DIR):
        return out
    for name in os.listdir(PROJECTS_DIR):
        fp = os.path.join(PROJECTS_DIR, name, "project.json")
        if not os.path.isfile(fp):
            continue
        try:
            with open(fp, "r", encoding="utf-8") as fh:
                p = _ensure_project_shape(json.loads(fh.read()))
            row = {k: p.get(k) for k in
                   ("id", "title", "niche", "topic", "status", "updated_at",
                    "final_video", "visual_mode")}
            row["beat_count"] = len(p.get("beats") or [])
            row["characters"] = len(p.get("concept_art", {}).get("characters") or [])
            out.append(row)
        except Exception:
            continue
    out.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    return out


def _music_files() -> list[str]:
    files = []
    if os.path.isdir(SHARED_DIR):
        for name in sorted(os.listdir(SHARED_DIR)):
            if name.lower().endswith((".mp3", ".wav", ".m4a", ".ogg")):
                files.append("/shared/" + name)
    return files


def _public_project(p: dict) -> dict:
    p = _ensure_project_shape(p)
    p["final_video_url"] = p.get("final_video") or ""
    p["music_files"] = _music_files()
    return p


def _chat_json(system: str, user: str, max_tokens: int = 4096):
    client = _deepseek_client()
    if client is None:
        return None
    try:
        res = client.chat.completions.create(
            model="deepseek-chat",
            temperature=0.65,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
        )
        text = (res.choices[0].message.content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end + 1]
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _snap(c, fallback="#fafdff"):
    try:
        return pe.snap_to_bubblegum(c or fallback)
    except Exception:
        return fallback


def _norm_action(raw) -> str:
    s = str(raw or "").strip().lower()
    keys = ("walk", "run", "move", "step", "stride", "pace", "cross", "approach", "flee", "dash")
    if any(k in s for k in keys):
        return "walk"
    return "idle"


def _norm_facing(raw, idx: int = 0) -> str:
    s = str(raw or "").strip().lower()
    if s in ("left", "l", "west"):
        return "left"
    if s in ("right", "r", "east"):
        return "right"
    return "left" if idx % 2 else "right"


def _norm_mood(raw, fallback="talking") -> str:
    s = str(raw or "").strip().lower()
    if s in pe.MOODS:
        return s
    for m in pe.MOODS:
        if m in s:
            return m
    return fallback if fallback in pe.MOODS else "talking"


def _norm_tile(raw, idx: int = 0) -> list[int]:
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        try:
            u = int(round(float(raw[0])))
            v = int(round(float(raw[1])))
            return [int(_clamp(u, 0, 4)), int(_clamp(v, 0, 4))]
        except Exception:
            pass
    if isinstance(raw, dict):
        try:
            u = int(round(float(raw.get("x", raw.get("u", 2)))))
            v = int(round(float(raw.get("y", raw.get("v", 2)))))
            return [int(_clamp(u, 0, 4)), int(_clamp(v, 0, 4))]
        except Exception:
            pass
    path = [(1, 3), (3, 2), (2, 1), (3, 3), (1, 1)]
    u, v = path[idx % len(path)]
    return [u, v]


def _sanitize_blueprint(raw, biome: str = "cosmos") -> list[dict]:
    """Sanitise legacy planning blueprints (planning metadata ONLY).

    The Godot 4.8 stage derives every scene from the literal narrator sentence
    (`stage_engine.py`), never from blueprints, and it never draws text labels.
    Blueprints are kept on the project purely as an audit trail of Pass 1.
    """
    items = raw if isinstance(raw, list) else []
    out = []
    for item in items[:6]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or item.get("type") or "").strip().lower()
        if kind not in BP_KINDS:
            kind = BP_KINDS[0]
        pos = item.get("pos") or item.get("position") or [135, 185]
        try:
            px = round(min(246.0, max(24.0, float(pos[0]))), 1)
            py = round(min(330.0, max(36.0, float(pos[1]))), 1)
        except Exception:
            px, py = 135.0, 185.0
        b = {"kind": kind, "pos": [px, py]}
        for key in ("size", "radius", "length", "width", "height", "count", "tilt",
                    "phase", "speed", "seed"):
            if key in item:
                try:
                    b[key] = float(_clamp(float(item[key]), -500, 500))
                except Exception:
                    pass
        colors = item.get("colors") or item.get("palette") or item.get("colours")
        if isinstance(colors, (list, tuple)) and colors:
            b["colors"] = [_snap(c) for c in colors[:4]]
        for ck in ("primary", "highlight", "secondary", "shadow", "accent", "color"):
            if item.get(ck):
                b[ck] = _snap(item.get(ck))
        out.append(b)
    return out


_BIOME_ALIASES = {
    "space": "cosmos", "cosmic": "cosmos", "nebula": "cosmos", "quasar": "cosmos",
    "galaxy": "cosmos", "stars": "cosmos", "void": "cosmos",
    "abyss": "ocean", "underwater": "ocean", "deep_sea": "ocean", "sea": "ocean",
    "trench": "ocean", "ocean": "ocean", "coral": "ocean",
    "street": "alley", "city": "alley", "london": "alley", "alleyway": "alley", "alley": "alley",
    "library": "study", "lab": "study", "laboratory": "study", "office": "study",
    "desk": "study", "study": "study",
    "woods": "forest", "jungle": "forest", "trees": "forest", "forest": "forest",
    "dungeon": "castle", "throne": "castle", "fortress": "castle", "castle": "castle",
    "harbor": "dock", "harbour": "dock", "pier": "dock", "ship": "dock", "port": "dock",
    "dock": "dock",
    "microscope": "micro", "cell": "micro", "petri": "micro", "molecule": "micro", "micro": "micro",
}
_STAGE_BIOMES = ("cosmos", "ocean", "micro", "alley", "study", "forest", "castle", "dock")


def _resolve_biome(raw, default: str = "study") -> str:
    s = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if s in _STAGE_BIOMES:
        return s
    if s in _BIOME_ALIASES:
        return _BIOME_ALIASES[s]
    for b in _STAGE_BIOMES:
        if b in s:
            return b
    return default if default in _STAGE_BIOMES else "study"


_CHAR_THEMES = {
    "alley": [
        ("char_1", "INSPECTOR", "detective", "#430067", "#234975", "#ffd100", "lamp", "deadpan"),
        ("char_2", "RIPPER", "shadow_figure", "#002859", "#000000", "#ff2674", "letter", "smug"),
    ],
    "cosmos": [
        ("char_1", "VEGA", "scientist", "#00b8d4", "#002859", "#fff36b", "book", "shocked"),
        ("char_2", "ORION", "soldier", "#ff2674", "#234975", "#fafdff", "sword", "deadpan"),
    ],
    "abyss": [
        ("char_1", "DIVER", "scientist", "#007899", "#002859", "#bfff3c", "lamp", "shocked"),
    ],
    "micro": [
        ("char_1", "DR. PETRI", "scientist", "#76428a", "#430067", "#ffd100", "flask", "smug"),
    ],
    "forest": [
        ("char_1", "RANGER", "civilian", "#10d275", "#007899", "#ffd100", "book", "talking"),
    ],
    "castle": [
        ("char_1", "THE KING", "king", "#430067", "#8f563b", "#ffd100", "sword", "smug"),
        ("char_2", "HERALD", "civilian", "#234975", "#8b93a6", "#ff80a4", "letter", "deadpan"),
    ],
    "dock": [
        ("char_1", "CAPTAIN", "soldier", "#234975", "#002859", "#ffd100", "lamp", "deadpan"),
    ],
    "study": [
        ("char_1", "SCHOLAR", "civilian", "#234975", "#430067", "#ffd100", "book", "talking"),
    ],
}

_ENV_NAMES = {
    "alley": "FOGGY ALLEY", "cosmos": "QUASAR CORE", "abyss": "ABYSS TRENCH",
    "micro": "PETRI WORLD", "study": "QUIET STUDY", "forest": "DEEP FOREST",
    "castle": "STONE HALL", "dock": "HARBOR DOCK",
}


def _heuristic_concept(topic: str, niche: str) -> dict:
    biome = research_facts.detect_biome(topic, niche)
    chars = []
    for cid, name, arch, primary, secondary, accent, prop, mood in _CHAR_THEMES.get(biome, _CHAR_THEMES["study"]):
        chars.append({
            "id": cid, "name": name, "archetype": arch,
            "primary": _snap(primary), "secondary": _snap(secondary), "accent": _snap(accent),
            "prop": prop, "mood": mood, "seed": _stable_int(topic, biome, cid) % 100000,
            "visual_dna": f"{arch} {name}; {primary}/{secondary} with {accent} accent; prop {prop}",
            "rev": 0, "image_src": "", "art_error": "",
        })
    insp = research_facts.fetch_visual_inspiration(topic, niche)
    envs = [{
        "id": "env_1", "name": _ENV_NAMES.get(biome, biome.upper()), "biome": biome,
        "blueprint": _sanitize_blueprint([], biome),
        "seed": _stable_int(topic, biome, "env") % 100000,
        "visual_dna": insp.replace("\n", " | "),
        "rev": 0, "image_src": "", "art_error": "",
    }]
    return {"characters": chars, "environments": envs, "warning": ""}


def _normalize_concept(raw, topic: str, niche: str) -> dict:
    fallback = _heuristic_concept(topic, niche)
    raw = raw if isinstance(raw, dict) else {}
    chars_in = raw.get("characters") if isinstance(raw.get("characters"), list) else []
    envs_in = raw.get("environments") if isinstance(raw.get("environments"), list) else []
    chars, seen = [], set()
    for i, ch in enumerate(chars_in[:4]):
        if not isinstance(ch, dict):
            continue
        cid = re.sub(r"[^a-zA-Z0-9_]", "_", str(ch.get("id") or f"char_{i + 1}"))[:24] or f"char_{i + 1}"
        if cid in seen:
            cid = f"{cid}_{i}"
        seen.add(cid)
        arch = str(ch.get("archetype") or ch.get("role") or "civilian").strip().lower()
        arch = pe._ARCH_ALIASES.get(arch, arch if arch in pe.ARCHETYPES else "civilian")
        prop = str(ch.get("prop") or "").strip().lower()
        prop = pe._PROP_ALIASES.get(prop, prop if prop in pe.PROPS else None)
        base = fallback["characters"][i % len(fallback["characters"])]
        chars.append({
            "id": cid,
            "name": str(ch.get("name") or base["name"]).strip()[:24] or base["name"],
            "archetype": arch,
            "primary": _snap(ch.get("primary") or base["primary"]),
            "secondary": _snap(ch.get("secondary") or base["secondary"]),
            "accent": _snap(ch.get("accent") or base["accent"]),
            "prop": prop,
            "mood": _norm_mood(ch.get("mood"), base.get("mood", "talking")),
            "seed": int(ch.get("seed") or (_stable_int(topic, cid) % 100000)),
            "visual_dna": str(ch.get("visual_dna") or "").strip()[:280],
            "rev": int(ch.get("rev", 0)),
            "image_src": str(ch.get("image_src") or ""),
            "art_error": "",
        })
    if not chars:
        chars = fallback["characters"]
    envs, seen = [], set()
    for i, env in enumerate(envs_in[:3]):
        if not isinstance(env, dict):
            continue
        eid = re.sub(r"[^a-zA-Z0-9_]", "_", str(env.get("id") or f"env_{i + 1}"))[:24] or f"env_{i + 1}"
        if eid in seen:
            eid = f"{eid}_{i}"
        seen.add(eid)
        biome = _resolve_biome(env.get("biome") or env.get("name"), "study")
        envs.append({
            "id": eid,
            "name": str(env.get("name") or biome.upper()).strip()[:28] or biome.upper(),
            "biome": biome,
            "blueprint": _sanitize_blueprint(env.get("blueprint"), biome),
            "seed": int(env.get("seed") or (_stable_int(topic, eid) % 100000)),
            "visual_dna": str(env.get("visual_dna") or "").strip()[:280],
            "rev": int(env.get("rev", 0)),
            "image_src": str(env.get("image_src") or ""),
            "art_error": "",
        })
    if not envs:
        envs = fallback["environments"]
    for ch in chars:
        if not ch.get("visual_dna"):
            ch["visual_dna"] = (f"{ch['archetype']} {ch['name']}; {ch['primary']}/{ch['secondary']} "
                                f"with {ch['accent']} accent; prop {ch.get('prop') or 'none'}")
    for env in envs:
        if not env.get("visual_dna"):
            env["visual_dna"] = f"{env['biome']} biome; " + ", ".join(b["kind"] for b in env["blueprint"])
    return {"characters": chars, "environments": envs, "warning": ""}


CONCEPT_ART_PROVIDER = "cc0-godot-assets"
_CONCEPT_LAND_TILES = ("alley", "study", "forest", "castle", "dock")
_CONCEPT_WORLD_CREATURE = {"abyss": "anglerfish", "ocean": "anglerfish",
                           "cosmos": "quasar", "micro": "planet"}
_CONCEPT_CREATURE_TOKENS = (
    ("anglerfish", ("anglerfish", "angler", "esca")),
    ("shark", ("shark", "sharks")),
    ("whale", ("whale", "whales")),
    ("jellyfish", ("jellyfish", "jelly")),
    ("octopus", ("octopus", "squid")),
    ("turtle", ("turtle", "turtles")),
    ("submarine", ("submarine",)),
    ("quasar", ("quasar", "quasars")),
    ("black_hole", ("blackhole", "singularity")),
    ("rocket", ("rocket", "spacecraft", "spaceship", "shuttle")),
    ("satellite", ("satellite", "probe", "telescope")),
    ("comet", ("comet", "meteor", "asteroid")),
    ("fish", ("fish", "fused", "bait", "minnow", "school")),
    ("planet", ("planet", "planets")),
    ("star", ("star", "stars")),
)


def _concept_dir(pid: str) -> str:
    d = os.path.join(_project_dir(pid), "concept")
    os.makedirs(d, exist_ok=True)
    return d


def _norm_arch(raw) -> str:
    a = str(raw or "civilian").strip().lower()
    aliases = getattr(pe, "_ARCH_ALIASES", {}) or {}
    a = aliases.get(a, a)
    return a if a in pe.ARCHETYPES else "civilian"


def _load_asset_image(name: str):
    path = os.path.join(asset_pack.ASSETS_DIR, name or "")
    if not name or not os.path.isfile(path):
        return None
    try:
        return Image.open(path).convert("RGBA")
    except Exception:
        return None


def _actor_sheet_img(ch: dict, arch: str):
    slug = re.sub(r"[^a-z0-9_]+", "_", str(ch.get("name") or "").strip().lower()).strip("_")
    for cand in (f"actor_{slug}.png" if slug else "", f"actor_{arch}.png"):
        img = _load_asset_image(cand)
        if img is not None:
            return img
    spec = {"primary": ch.get("primary"), "secondary": ch.get("secondary"),
            "accent": ch.get("accent")}
    return asset_pack.build_actor_sheet(arch, spec)


def _creature_sheet_img(kind: str):
    kind = str(kind or "").strip().lower()
    if not kind:
        return None
    img = _load_asset_image(f"creature_{kind}.png")
    if img is not None:
        return img
    spec = asset_pack.CREATURE_SHEETS.get(kind)
    if not spec:
        return None
    fw, fh, fn = spec
    sheet = Image.new("RGBA", (fw * 4, fh), (0, 0, 0, 0))
    for f in range(4):
        sheet.alpha_composite(asset_pack.snap_image(fn(f)), (f * fw, 0))
    return sheet


def _match_creature_text(text: str, allow_generic: bool) -> str:
    text = str(text or "").lower()
    toks = set(re.findall(r"[a-z0-9]+", text))
    for kind, keys in _CONCEPT_CREATURE_TOKENS:
        if kind in ("fish", "star", "planet") and not allow_generic:
            continue
        if kind == "black_hole" and "black hole" in text:
            return kind
        if any(k in toks for k in keys):
            return kind
    return ""


def _char_creature_kind(ch: dict, biomes) -> str:
    explicit = str(ch.get("creature") or ch.get("kind") or ch.get("species") or "").strip().lower()
    if explicit in asset_pack.CREATURE_SHEETS:
        return explicit
    biomes = [str(b or "").strip().lower() for b in (biomes or [])]
    hero_biome = next((b for b in biomes if b in _CONCEPT_WORLD_CREATURE), "")
    allow_generic = bool(hero_biome)
    found = (_match_creature_text(ch.get("name"), allow_generic)
             or _match_creature_text(ch.get("visual_dna"), allow_generic))
    if found:
        return found
    return _CONCEPT_WORLD_CREATURE.get(hero_biome, "")


def _portrait64(frame) -> Image.Image:
    frame = frame.convert("RGBA")
    w, h = max(1, frame.width), max(1, frame.height)
    box = 64 - 4
    if w > 64 or h > 64:
        k = min(64.0 / w, 64.0 / h)
        frame = frame.resize((max(1, int(round(w * k))), max(1, int(round(h * k)))), Image.NEAREST)
    elif min(box // w, box // h) > 1:
        k = min(box // w, box // h)
        frame = frame.resize((w * k, h * k), Image.NEAREST)
    por = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    por.alpha_composite(frame, ((64 - frame.width) // 2, (64 - frame.height) // 2))
    return por


def _actor_card(sheet, por64):
    big = sheet.resize((sheet.width * 2, sheet.height * 2), Image.NEAREST)
    por = por64.resize((por64.width * 4, por64.height * 4), Image.NEAREST)
    card = Image.new("RGBA", (big.width + por.width + 72, max(big.height, por.height + 48)), (0, 0, 0, 0))
    card.alpha_composite(big, (24, 0))
    card.alpha_composite(por, (big.width + 48, 24))
    return card


def _creature_card(sheet, por64):
    fw = max(1, sheet.width // 4)
    fh = max(1, sheet.height)
    k = max(1, min(560 // fw, 500 // fh))
    hero = sheet.crop((0, 0, fw, fh)).resize((fw * k, fh * k), Image.NEAREST)
    k2 = max(1, min(576 // max(1, sheet.width), 240 // fh))
    strip = sheet.resize((sheet.width * k2, sheet.height * k2), Image.NEAREST)
    por = por64.resize((por64.width * 3, por64.height * 3), Image.NEAREST)
    card = Image.new("RGBA", (640, 864), (0, 0, 0, 0))
    card.alpha_composite(hero, ((640 - hero.width) // 2, 48 + (500 - hero.height) // 2))
    card.alpha_composite(strip, ((640 - strip.width) // 2, 864 - strip.height - 24))
    card.alpha_composite(por, (16, 16))
    return card


def _render_world_preview(pid: str, env: dict):
    """Render one locked world through Godot Movie Maker -> concept/{eid}.png."""
    cdir = _concept_dir(pid)
    eid = str(env["id"])
    seed = int(env.get("seed", 0) or 0) + int(env.get("rev", 0) or 0) * 101
    script = stage_engine.build_preview_script(env, seed=seed)
    script_path = os.path.join(cdir, f"{eid}_preview.json")
    with open(script_path, "w", encoding="utf-8") as fh:
        json.dump(script, fh, ensure_ascii=False, indent=1)
    out_png = os.path.join(cdir, f"{eid}.png")
    return godot_engine.render_preview_png(script_path, out_png, frames=3, timeout=90)


def _render_concept_art(pid: str, concept: dict, only=None):
    """Write clean CC0 concept previews into projects/{pid}/concept/.

    Characters: CC0 8-way ``actor_<arch>.png`` (or ``creature_<kind>.png`` for
    non-human subjects) composed with the 64x64 portrait. Worlds: a real
    Godot 4.8 stage still rendered by Movie Maker (land biomes = edge-to-edge
    extruded CC0 tile floor, ocean = anglerfish + orbiting bait fish, cosmos =
    quasar jets + Earth-Moon-Sun orbits). ``only`` optionally limits rendering
    to specific asset ids.
    """
    cdir = _concept_dir(pid)
    only = set(str(x) for x in (only or [])) or None
    envs = [e for e in concept.get("environments", []) if isinstance(e, dict)]
    biomes = [str(e.get("biome") or "study").strip().lower() for e in envs]
    for env in envs:
        eid = str(env.get("id") or "")
        if only is not None and eid not in only:
            continue
        try:
            if not eid:
                raise RuntimeError("environment has no id")
            biome = _resolve_biome(env.get("biome"), "study")
            biome_key = {"ocean": "abyss"}.get(biome, biome)
            tile_img = (_load_asset_image(f"tiles_{biome_key}.png")
                        if biome_key in _CONCEPT_LAND_TILES else None)
            world_kind = (_CONCEPT_WORLD_CREATURE.get(biome_key)
                          or _CONCEPT_WORLD_CREATURE.get(biome, ""))
            creature_img = (_creature_sheet_img(world_kind)
                            if (tile_img is None and world_kind) else None)
            raw = tile_img if tile_img is not None else creature_img
            if raw is None:
                raise RuntimeError(f"no CC0 tileset/creature asset for biome {biome!r}")
            src_kind = "tiles" if tile_img is not None else "creature"
            raw.save(os.path.join(cdir, f"{eid}_{src_kind}.png"))
            res = _render_world_preview(pid, env)
            if not res.get("ok"):
                raise RuntimeError(f"Godot world preview failed: {res.get('error')}")
            rev = int(env.get("rev", 0) or 0)
            env["image_src"] = f"/projects/{pid}/concept/{eid}.png?v={rev}-{time.time_ns()}"
            env["preview_src"] = f"/projects/{pid}/concept/{eid}_{src_kind}.png"
            env["art_provider"] = CONCEPT_ART_PROVIDER
            env["art_kind"] = src_kind
            env["preview_renderer"] = "godot-4.8"
            env["art_error"] = ""
        except Exception as e:
            env["image_src"] = ""
            env["preview_renderer"] = ""
            env["art_error"] = str(e)[:240]
    for ch in concept.get("characters", []):
        cid = str(ch.get("id") or "")
        if only is not None and cid not in only:
            continue
        try:
            if not cid:
                raise RuntimeError("character has no id")
            creature = _char_creature_kind(ch, biomes)
            if creature:
                sheet = _creature_sheet_img(creature)
                if sheet is None:
                    raise RuntimeError(f"creature sheet {creature!r} missing")
                fw, fh = max(1, sheet.width // 4), max(1, sheet.height)
                por64 = _portrait64(sheet.crop((0, 0, fw, fh)))
                card = _creature_card(sheet, por64)
                art_kind = "creature"
            else:
                arch = _norm_arch(ch.get("archetype"))
                sheet = _actor_sheet_img(ch, arch)
                dirs = max(1, len(asset_pack.DIRS))
                fw = max(1, sheet.width // 4)
                fh = max(1, sheet.height // dirs)
                row = min(4, max(0, sheet.height // fh - 1))
                por64 = _portrait64(sheet.crop((0, row * fh, fw, (row + 1) * fh)))
                card = _actor_card(sheet, por64)
                art_kind = "actor"
            card.save(os.path.join(cdir, f"{cid}.png"))
            por64.save(os.path.join(cdir, f"{cid}_portrait.png"))
            sheet.save(os.path.join(cdir, f"{cid}_sheet.png"))
            rev = int(ch.get("rev", 0) or 0)
            ch["image_src"] = f"/projects/{pid}/concept/{cid}.png?v={rev}-{time.time_ns()}"
            ch["portrait_src"] = f"/projects/{pid}/concept/{cid}_portrait.png"
            ch["sheet_src"] = f"/projects/{pid}/concept/{cid}_sheet.png"
            ch["art_provider"] = CONCEPT_ART_PROVIDER
            ch["art_kind"] = art_kind
            ch["creature_kind"] = creature if art_kind == "creature" else ""
            ch["art_error"] = ""
        except Exception as e:
            ch["image_src"] = ""
            ch["art_error"] = str(e)[:240]


SYSTEM_CONCEPT = (
    "You are the art director for the Bubblegum-16 pixel-art Godot 4.8 stage. "
    "Lock a tiny cast (1-3 characters) and 1-2 environments as concept art. "
    "Return ONLY JSON: {\"characters\":[{\"id\":\"char_1\",\"name\":\"...\","
    "\"archetype\":\"detective|shadow_figure|scientist|soldier|king|civilian\","
    "\"primary\":\"#hex\",\"secondary\":\"#hex\",\"accent\":\"#hex\","
    "\"prop\":\"lamp|letter|apple|bomb|book|chest|sword|skull|coin|flask\","
    "\"mood\":\"talking|shocked|smug|deadpan\",\"visual_dna\":\"one visual sentence\"}],"
    "\"environments\":[{\"id\":\"env_1\",\"name\":\"...\","
    "\"biome\":\"alley|cosmos|abyss|castle|micro|forest|dock|study\","
    "\"visual_dna\":\"one staging sentence\"}]}. "
    "All colours must come from the strict 16-colour Bubblegum palette: "
    + " ".join(pe.PALETTE) + ". "
    "The stage animates the narrator sentence literally with CC0 8-way actor sheets, "
    "creature sheets and tile floors: never request on-screen text, labels or captions."
)


def _concept_user_prompt(topic: str, niche: str, facts: str, insp: str) -> str:
    return (
        f"TOPIC: {topic}\nNICHE: {niche}\n\n"
        f"RESEARCH FACTS:\n{facts}\n\nVISUAL INSPIRATION:\n{insp}\n\n"
        "Design the concept lock for this Short. Keep the cast readable at 270x480 base resolution. "
        "Give each character a distinct palette triple and describe each world in one staging sentence."
    )


def generate_cast(p: dict, force: bool = False) -> dict:
    """Lock the cast + worlds and paint their CC0 concept previews.

    Human cast members get the real 8-way ``actor_<arch>.png`` sheet plus a
    clean 64x64 portrait; non-human subjects get ``creature_<kind>.png``;
    worlds get ``tiles_<biome>.png`` (or the hero creature sheet for ocean,
    cosmos and micro biomes). Everything lands in ``projects/{pid}/concept``.
    """
    topic = (p.get("topic") or p.get("title") or "").strip()
    niche = (p.get("niche") or DEFAULT_NICHES[0]).strip()
    old = p.get("concept_art") if isinstance(p.get("concept_art"), dict) else {}
    old_c = {c.get("id"): c for c in old.get("characters", []) if isinstance(c, dict)}
    old_e = {e.get("id"): e for e in old.get("environments", []) if isinstance(e, dict)}
    raw = None
    warning = str(old.get("warning") or "") if old_c else ""
    if force or not old_c:
        facts = research_facts.fetch_real_facts(topic, niche)
        insp = research_facts.fetch_visual_inspiration(topic, niche)
        if _api_key():
            raw = _chat_json(SYSTEM_CONCEPT, _concept_user_prompt(topic, niche, facts, insp), max_tokens=2200)
            if raw is None:
                warning = "DeepSeek concept pass returned nothing usable; used the deterministic cast."
        else:
            warning = "DEEPSEEK_API_KEY missing; used the deterministic Bubblegum-16 cast."
    if force or not old_c:
        concept = _normalize_concept(raw, topic, niche)
        if force:
            for ch in concept["characters"]:
                prev = old_c.get(ch["id"])
                ch["rev"] = int(prev.get("rev", 0)) + 1 if prev else 0
                if prev:
                    ch["seed"] = int(ch.get("seed", 0)) + 101
                    if raw is None:
                        ch["name"] = prev.get("name", ch["name"])
            for env in concept["environments"]:
                prev = old_e.get(env["id"])
                env["rev"] = int(prev.get("rev", 0)) + 1 if prev else 0
                if prev:
                    env["seed"] = int(env.get("seed", 0)) + 101
        concept["warning"] = warning
        _render_concept_art(p["id"], concept)
        return concept
    # Keep the locked concept; repair artwork that is missing, stale or not CC0.
    dirty = False
    prefix = f"/projects/{p['id']}/concept/"
    env_ids = {str(e.get("id")) for e in old.get("environments", []) if isinstance(e, dict)}
    for asset in list(old.get("characters", [])) + list(old.get("environments", [])):
        src = str(asset.get("image_src") or "").split("?")[0]
        if not src.startswith(prefix) or not os.path.exists(os.path.join(BASE_DIR, src.lstrip("/"))):
            dirty = True
        if str(asset.get("art_provider") or "") != CONCEPT_ART_PROVIDER:
            dirty = True
        if (str(asset.get("id")) in env_ids
                and str(asset.get("preview_renderer") or "") != "godot-4.8"):
            dirty = True
    if dirty:
        _render_concept_art(p["id"], old)
    old["warning"] = warning
    return old


# Backwards-compatible alias for older callers/tests.
_generate_concept = generate_cast


def _find_char(p: dict, char_id: str | None) -> dict:
    chars = (p.get("concept_art") or {}).get("characters") or []
    if not chars:
        chars = _heuristic_concept(p.get("topic", ""), p.get("niche", ""))["characters"]
    if char_id:
        for c in chars:
            if c.get("id") == char_id:
                return c
    return chars[0]


def _find_env(p: dict, env_id: str | None) -> dict:
    envs = (p.get("concept_art") or {}).get("environments") or []
    if not envs:
        envs = _heuristic_concept(p.get("topic", ""), p.get("niche", ""))["environments"]
    if env_id:
        for e in envs:
            if e.get("id") == env_id:
                return e
    return envs[0]


SYSTEM_SCRIPT = (
    "You write tight, spoken YouTube Shorts narration in the Anti-Clanker Human Wash style. "
    "Ground every claim in the supplied facts, start in media res, mix short punches with longer "
    "sentences, use contractions, and keep 90-140 words. No banned words, no contrast reframes, "
    "no mechanical tricolons, no em-dash overuse. Return ONLY JSON: "
    "{\"title\":\"short punchy title under 60 chars\",\"script\":\"the narration\"}."
)


def _tidy_contractions(text: str) -> str:
    pairs = (
        (r"\bDo not\b", "Don't"), (r"\bdo not\b", "don't"),
        (r"\bDid not\b", "Didn't"), (r"\bdid not\b", "didn't"),
        (r"\bCannot\b", "Can't"), (r"\bcannot\b", "can't"), (r"\bcan not\b", "can't"),
        (r"\bWas not\b", "Wasn't"), (r"\bwas not\b", "wasn't"),
        (r"\bWere not\b", "Weren't"), (r"\bwere not\b", "weren't"),
        (r"\bWould not\b", "Wouldn't"), (r"\bwould not\b", "wouldn't"),
        (r"\bCould not\b", "Couldn't"), (r"\bcould not\b", "couldn't"),
        (r"\bShould not\b", "Shouldn't"), (r"\bshould not\b", "shouldn't"),
        (r"\bHave not\b", "Haven't"), (r"\bhave not\b", "haven't"),
        (r"\bHas not\b", "Hasn't"), (r"\bhas not\b", "hasn't"),
    )
    out = str(text or "")
    for pat, rep in pairs:
        out = re.sub(pat, rep, out)
    return out


_SCRIPT_HOOKS = {
    "alley": ("Whitechapel, 1888. Gas lamps, wet stones, and a killer nobody ever caught.",
              "That name outlived every suspect. The alley kept the rest."),
    "cosmos": ("In 1963, astronomers aimed a radio telescope at a faint blue star and got a shock.",
               "The universe kept its brightest engine hidden in plain sight. It still burns."),
    "abyss": ("Two miles down, sunlight is a rumor. The black water runs on living light.",
              "Down there, the bait is alive. And it's attached to a jaw."),
    "castle": ("The gate slams at dusk. Every stone in this hall was built to say one thing.",
               "Kings changed. The walls stayed. The lesson survived them all."),
    "micro": ("On a glass slide, a single drop of pond water becomes a whole city.",
              "The small world was here first. It will be here last."),
    "forest": ("Step off the trail and the green closes behind you.",
               "Nothing in a forest wastes a single ray of light."),
    "dock": ("Fog on the harbor. Cranes hang still over the water.",
             "Every crate on this dock has a story it won't tell."),
    "study": ("A desk, one lamp, and a stack of papers nobody else wanted to read.",
              "Quiet rooms hide the loudest ideas."),
}


def _offline_script(topic: str, niche: str) -> tuple[str, str]:
    facts = [ln[2:].strip() for ln in research_facts.fetch_real_facts(topic, niche).splitlines()
             if ln.startswith("- ")]
    biome = research_facts.detect_biome(topic, niche)
    hook, punch = _SCRIPT_HOOKS.get(biome, _SCRIPT_HOOKS["study"])
    body = " ".join(_tidy_contractions(f) for f in facts[:4])
    script = human_wash.break_mechanical_tricolons(f"{hook} {body} {punch}".replace("  ", " ").strip())
    words = script.split()
    title = (topic.strip() or "Untitled Short")
    if len(title) > 60:
        title = title[:57].rstrip() + "..."
    return title, " ".join(words)


def _generate_script_text(topic: str, niche: str) -> dict:
    facts = research_facts.fetch_real_facts(topic, niche)
    insp = research_facts.fetch_visual_inspiration(topic, niche)
    title, script = _offline_script(topic, niche)
    source = "deterministic"
    caught: list[str] = []
    remaining: list[str] = []
    client = _deepseek_client()
    if client is not None:
        try:
            res = client.chat.completions.create(
                model="deepseek-chat", temperature=0.85, max_tokens=900,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_SCRIPT},
                    {"role": "user", "content": (
                        f"TOPIC: {topic}\nNICHE: {niche}\n\nFACTS:\n{facts}\n\n"
                        f"VISUAL NOTES:\n{insp}\n\nWrite the Short narration now.")},
                ],
            )
            data = json.loads(res.choices[0].message.content or "{}")
            cand = str(data.get("script") or "").strip()
            if len(cand.split()) >= 45:
                washed = human_wash.apply_human_wash(
                    client, cand, target_words=110,
                    note=f"{topic} :: Bubblegum-16 isometric pixel-art Shorts")
                script = washed.get("script") or cand
                caught = washed.get("caught") or []
                remaining = washed.get("remaining") or []
                title = str(data.get("title") or title).strip()[:60] or title
                source = "deepseek"
        except Exception:
            pass
    script = human_wash.break_mechanical_tricolons(_tidy_contractions(script)).strip()
    if not script:
        title, script = _offline_script(topic, niche)
    return {
        "title": title, "script": script, "source": source,
        "caught": caught, "remaining": remaining,
        "word_count": len(script.split()),
        "est_seconds": max(1, round(len(script.split()) / 2.6)),
    }


def _get_client_or_none():
    return _deepseek_client()


def _norm_tok(t) -> str:
    return re.sub(r"[^a-z0-9']", "", str(t or "").lower())


def _target_beat_count(script: str) -> int:
    n_words = len(str(script or "").split())
    if n_words <= 14:
        return 1
    if n_words <= 30:
        return int(_clamp(round(n_words / 10.0), 2, 3))
    if n_words < 55:
        return int(_clamp(round(n_words / 10.0), 3, 6))
    return int(_clamp(round(n_words / 10.0), 8, 12))


def _tokenize_script(script: str) -> list[str]:
    return [t for t in re.split(r"\s+", str(script or "").strip()) if t]


def _spoken_norm(words) -> list[str]:
    return [_norm_tok(w[2] if len(w) > 2 else "") for w in words]


def _align_tokens_to_spoken(tokens: list[str], words) -> list[int | None]:
    sn = _spoken_norm(words)
    out: list[int | None] = []
    cur = 0
    for tok in tokens:
        nt = _norm_tok(tok)
        if not nt:
            out.append(None)
            continue
        found = None
        for j in range(cur, min(len(sn), cur + 8)):
            if sn[j] == nt:
                found = j
                break
        if found is None:
            for j in range(cur, len(sn)):
                if sn[j] == nt:
                    found = j
                    break
        if found is None:
            out.append(None)
        else:
            out.append(found)
            cur = found + 1
    return out


def _estimate_words_duration(n_words: int, duration: float | None = None) -> float:
    est = max(1.2, n_words / 2.6 + 0.35)
    if duration and duration > 0.4:
        return float(duration)
    return est


def _split_script_into_lines(script: str, n: int) -> list[str]:
    tokens = _tokenize_script(script)
    if not tokens:
        return [""]
    n = max(1, min(int(n), len(tokens)))
    lines = []
    for i in range(n):
        a = int(round(i * len(tokens) / n))
        b = int(round((i + 1) * len(tokens) / n))
        lines.append(" ".join(tokens[a:b]).strip() or "...")
    return lines


def _chunk_bounds(n_tokens: int, n_beats: int) -> list[tuple[int, int]]:
    out = []
    for i in range(n_beats):
        a = int(round(i * n_tokens / n_beats))
        b = int(round((i + 1) * n_tokens / n_beats))
        if b <= a:
            b = min(n_tokens, a + 1)
        out.append((a, b))
    return out


def _timed_lines(script: str, n: int, words, duration: float):
    tokens = _tokenize_script(script)
    if not tokens:
        return []
    n = max(1, min(int(n), len(tokens)))
    bounds = _chunk_bounds(len(tokens), n)
    aligned = _align_tokens_to_spoken(tokens, words) if words else [None] * len(tokens)
    total = _estimate_words_duration(len(tokens), duration)
    items = []
    prev_end = 0.0
    last_spoken = -1
    for i, (a, b) in enumerate(bounds):
        line = " ".join(tokens[a:b]).strip()
        spoken_idx = [aligned[k] for k in range(a, b) if aligned[k] is not None]
        spoken_idx = [j for j in spoken_idx if j > last_spoken]
        if spoken_idx and words:
            first_j, last_j = spoken_idx[0], spoken_idx[-1]
            end_t = float(words[last_j][1])
            if end_t <= prev_end:
                end_t = prev_end + 0.5
            last_spoken = last_j
        else:
            end_t = total * (b / max(1, len(tokens)))
        if i == n - 1 and (not words or not spoken_idx):
            end_t = max(end_t, prev_end + 0.5, total)
        if end_t <= prev_end + 0.35:
            end_t = prev_end + 0.5
        start_t = prev_end
        items.append({"line": line, "start": round(start_t, 3), "end": round(end_t, 3),
                      "duration": round(end_t - start_t, 3)})
        prev_end = end_t
    if items and words:
        items[-1]["end"] = round(max(prev_end, total), 3)
        items[-1]["duration"] = round(items[-1]["end"] - items[-1]["start"], 3)
    return items


_TILE_PATH = [(1, 3), (2, 3), (3, 2), (2, 2), (3, 1), (4, 2),
              (2, 1), (1, 2), (3, 3), (4, 1), (1, 1), (2, 4)]
_MOOD_CYCLE = ["talking", "deadpan", "shocked", "smug"]
_EMOTE_BY_MOOD = {"talking": None, "shocked": "!", "smug": "...", "deadpan": "?"}


def _deterministic_choreo(lines: list[dict], concept: dict, seed: int = 0) -> list[dict]:
    chars = concept.get("characters") or []
    envs = concept.get("environments") or []
    if not chars:
        chars = _heuristic_concept("", "")["characters"]
    if not envs:
        envs = _heuristic_concept("", "")["environments"]
    n = max(1, len(lines))
    anns = []
    for i, _item in enumerate(lines):
        ch = chars[i % len(chars)]
        env_i = int((i * len(envs)) / n) if len(envs) > 1 else 0
        env = envs[env_i % len(envs)]
        tile = list(_TILE_PATH[(i + seed) % len(_TILE_PATH)])
        mood = ch.get("mood") if i < len(chars) else _MOOD_CYCLE[(i + seed) % len(_MOOD_CYCLE)]
        mood = _norm_mood(mood, _MOOD_CYCLE[(i + seed) % len(_MOOD_CYCLE)])
        action = "walk" if i % 3 == 1 else "idle"
        anns.append({
            "character_id": ch.get("id"),
            "environment_id": env.get("id"),
            "action": action,
            "facing": "right" if i % 2 == 0 else "left",
            "tile": tile,
            "mood": mood,
            "prop": ch.get("prop"),
            "emote": _EMOTE_BY_MOOD.get(mood),
        })
    return anns


SYSTEM_CHOREO = (
    "You are the Pass-2 beat choreographer for a 2:1 isometric Bubblegum-16 pixel-art Short. "
    "You get locked cast/environment ids and the exact narration lines already timed to the voice. "
    "Return ONLY JSON: {\"beats\":[{\"index\":0,\"character_id\":\"...\",\"environment_id\":\"...\","
    "\"action\":\"idle|walk\",\"facing\":\"left|right\",\"tile\":[u,v],"
    "\"mood\":\"talking|shocked|smug|deadpan\",\"prop\":\"...\",\"emote\":\"?\"}]}. "
    "tile is a 5x5 isometric grid coordinate 0-4. Use walk for movement/approach beats and idle for "
    "reveals and punches. Never invent ids outside the supplied cast/world lists."
)


def _choreo_user_prompt(project: dict, concept: dict, lines: list[dict]) -> str:
    compact = []
    for i, item in enumerate(lines):
        compact.append({"index": i, "start": item["start"], "end": item["end"],
                        "line": item["line"]})
    cast = [{"id": c.get("id"), "name": c.get("name"), "archetype": c.get("archetype"),
             "prop": c.get("prop"), "mood": c.get("mood")}
            for c in concept.get("characters", [])]
    envs = [{"id": e.get("id"), "name": e.get("name"), "biome": e.get("biome")}
            for e in concept.get("environments", [])]
    return (f"TOPIC: {project.get('topic') or project.get('title')}\n"
            f"CAST: {json.dumps(cast)}\nWORLDS: {json.dumps(envs)}\n"
            f"TIMED LINES: {json.dumps(compact)}\n"
            "Choreograph every line. Alternate facing and characters; keep each beat readable.")


def _normalize_ann(idx: int, ann: dict, concept: dict, lines: list[dict]) -> dict:
    deterministic = _deterministic_choreo(lines or [{"line": ""}], concept, seed=0)
    fallback = deterministic[idx % len(deterministic)] if deterministic else {}
    chars = concept.get("characters") or []
    envs = concept.get("environments") or []
    char_ids = [c.get("id") for c in chars]
    env_ids = [e.get("id") for e in envs]
    ann = ann if isinstance(ann, dict) else {}
    cid = str(ann.get("character_id") or ann.get("character") or fallback.get("character_id") or "")
    if cid not in char_ids:
        cid = fallback.get("character_id") or (char_ids[0] if char_ids else "")
    eid = str(ann.get("environment_id") or ann.get("environment") or fallback.get("environment_id") or "")
    if eid not in env_ids:
        eid = fallback.get("environment_id") or (env_ids[0] if env_ids else "")
    ch = _find_char({"concept_art": concept}, cid)
    prop = str(ann.get("prop") or fallback.get("prop") or ch.get("prop") or "").strip().lower()
    prop = pe._PROP_ALIASES.get(prop, prop if prop in pe.PROPS else None)
    mood = _norm_mood(ann.get("mood") or fallback.get("mood") or ch.get("mood") or "talking")
    emote = ann.get("emote") if ann.get("emote") in pe.EMOTES else _EMOTE_BY_MOOD.get(mood)
    return {
        "character_id": cid,
        "environment_id": eid,
        "action": _norm_action(ann.get("action") or fallback.get("action")),
        "facing": _norm_facing(ann.get("facing"), idx),
        "tile": _norm_tile(ann.get("tile") or ann.get("grid") or fallback.get("tile"), idx),
        "mood": mood,
        "prop": prop,
        "emote": emote,
    }


def _build_beats(p: dict, words=None, duration: float | None = None) -> list[dict]:
    concept = p.get("concept_art") if isinstance(p.get("concept_art"), dict) else {}
    if not concept.get("characters") or not concept.get("environments"):
        concept = _heuristic_concept(p.get("topic", ""), p.get("niche", ""))
        p["concept_art"] = concept
    script = str(p.get("script") or "").strip()
    if not script:
        return []
    n = _target_beat_count(script)
    items = _timed_lines(script, n, words or [], duration)
    if not items:
        return []
    raw_beats: list = []
    if _api_key():
        data = _chat_json(SYSTEM_CHOREO, _choreo_user_prompt(p, concept, items), max_tokens=2200)
        if isinstance(data, dict) and isinstance(data.get("beats"), list):
            raw_beats = data["beats"]
    by_idx: dict[int, dict] = {}
    for pos, rb in enumerate(raw_beats):
        if not isinstance(rb, dict):
            continue
        try:
            key = int(rb.get("index", pos))
        except Exception:
            key = pos
        by_idx[key] = rb
    fallback = _deterministic_choreo(items, concept, seed=0)
    beats = []
    choreo = []
    for i, item in enumerate(items):
        raw_ann = by_idx.get(i)
        ann = _normalize_ann(i, raw_ann if isinstance(raw_ann, dict) else fallback[i], concept, items)
        choreo.append({"index": i, **ann})
        ch = _find_char(p, ann["character_id"])
        env = _find_env(p, ann["environment_id"])
        beats.append({
            "id": f"beat_{i + 1:02d}",
            "idx": i,
            "start": round(item["start"], 3),
            "end": round(item["end"], 3),
            "duration": round(max(0.5, item["duration"]), 3),
            "narration_line": item["line"],
            "speaker": ch.get("name") or "FIGURA",
            "character_id": ch.get("id"),
            "environment_id": env.get("id"),
            "biome": env.get("biome", "study"),
            "blueprint": [dict(b) for b in env.get("blueprint", [])],
            "tile": ann["tile"],
            "facing": ann["facing"],
            "action": ann["action"],
            "mood": ann["mood"],
            "prop": ann["prop"],
            "emote": ann["emote"],
            "accent": _snap(ch.get("accent") or "#ff2674"),
            "show_dialogue": True,
        })
    p["choreography"] = choreo
    return beats


def _write_silent_voice(script: str, out_dir: str, font_size: int, color: str,
                        margin_v: int) -> dict:
    import shutil
    import subprocess
    os.makedirs(out_dir, exist_ok=True)
    voice_path = os.path.join(out_dir, "voice.mp3")
    subs_path = os.path.join(out_dir, "subs.ass")
    tokens = script.split()
    duration = max(2.0, round(len(tokens) / 2.6, 2))
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{duration:.2f}",
         "-q:a", "9", voice_path],
        capture_output=True, text=True, timeout=60, check=True,
    )
    step = duration / max(1, len(tokens))
    words = [(i * step, (i + 1) * step, w.upper()) for i, w in enumerate(tokens)]
    tts_engine.build_ass_from_words(words, subs_path, font_size=font_size,
                                    color_hex=color, margin_v=margin_v)
    return {"voice_path": voice_path, "subs_path": subs_path, "duration": duration,
            "words": words, "engine": "silent-fallback"}


def _synthesize_voice(pid: str, script: str, voice: str, font_size: int,
                      color: str, margin_v: int) -> dict:
    out_dir = os.path.join(_project_dir(pid), "audio")
    os.makedirs(out_dir, exist_ok=True)
    errors = []
    res = None
    try:
        res = tts_engine.synthesize_to_disk(script, voice, out_dir, font_size=font_size,
                                            color_hex=color, margin_v=margin_v, timeout=150.0)
    except Exception as e:
        errors.append(f"edge-tts: {e}")
    if not res or not os.path.exists(res.get("voice_path", "")):
        try:
            res = tts_engine.synthesize_fallback(script, out_dir, font_size=font_size,
                                                 color_hex=color, margin_v=margin_v)
        except Exception as e:
            errors.append(f"gtts: {e}")
    if not res or not os.path.exists(res.get("voice_path", "")):
        res = _write_silent_voice(script, out_dir, font_size, color, margin_v)
        res.setdefault("engine", "silent")
    res.setdefault("engine", "gtts" if res.get("engine") == "gtts" else "edge-tts")
    res["errors"] = errors
    return res


def _json_words(words) -> list:
    out = []
    for w in words or []:
        try:
            out.append([round(float(w[0]), 3), round(float(w[1]), 3), str(w[2])])
        except Exception:
            continue
    return out


def _normalize_words(raw) -> list[tuple[float, float, str]]:
    out = []
    for w in raw or []:
        try:
            if isinstance(w, dict):
                out.append((float(w.get("start", 0)), float(w.get("end", 0)),
                            str(w.get("text", "")).upper()))
            elif isinstance(w, (list, tuple)) and len(w) >= 3:
                out.append((float(w[0]), float(w[1]), str(w[2]).upper()))
        except Exception:
            continue
    return out


def _refresh_subs(p: dict):
    words = _normalize_words((p.get("artifacts") or {}).get("words"))
    t1 = p["tracks"]["t1_captions"]
    subs_rel = f"/projects/{p['id']}/audio/subs.ass"
    subs_fs = os.path.join(_project_dir(p["id"]), "audio", "subs.ass")
    if words:
        os.makedirs(os.path.dirname(subs_fs), exist_ok=True)
        tts_engine.build_ass_from_words(
            words, subs_fs,
            font_size=int(_clamp(int(t1.get("font_size", 78) or 78), 24, 180)),
            color_hex=str(t1.get("color") or "#ffd100"),
            margin_v=int(_clamp(int(t1.get("margin_v", 340) or 340), 0, 1600)),
        )
    t1["src"] = subs_rel


def _write_stage_script(p: dict):
    """Compile the sentence-synced Godot stage script for this project."""
    try:
        out = os.path.join(_project_dir(p["id"]), "stage_script.json")
        stage_engine.write_stage_script(p, out, also_godot=True, base_dir=BASE_DIR)
    except Exception:
        pass


def _compile_project(p: dict, fast: bool = False, pct_from: int = 72) -> dict:
    pid = p["id"]
    # Never burn the yellow .ass captions: the Godot PMD dialogue box renders lines.
    p["tracks"]["t1_captions"]["enabled"] = False
    try:
        media_engine.ensure_music_bed(BASE_DIR)
    except Exception:
        pass
    _write_stage_script(p)
    a2 = p["tracks"].get("a2_music") or {}
    if not a2.get("src"):
        a2["src"] = media_engine.MUSIC_BED_WEB
        p["tracks"]["a2_music"] = a2
    _refresh_subs(p)
    out_path = os.path.join(_project_dir(pid), "final.mp4")
    if not godot_engine.status().get("connected"):
        # Godot 4.8 is the sole renderer: there is no Python pixel-art fallback.
        raise HTTPException(status_code=503,
                            detail="Godot 4.8 is required for rendering (install Godot 4.8 or set GODOT_BIN).")
    _set_progress(pid, min(92, max(pct_from, 55)), "Rendering Godot 4.8 stage (Movie Maker)...")
    script_path = os.path.join(_project_dir(pid), "stage_script.json")
    avi_path = os.path.join(_project_dir(pid), "godot_stage.avi")
    movie = godot_engine.render_movie(script_path, avi_path, base_dir=BASE_DIR, timeout=240)
    if not movie.get("ok"):
        raise HTTPException(status_code=500, detail=f"Godot render failed: {movie.get('error')}")
    _set_progress(pid, 96, "Transcoding Godot movie to 1080x1920 mp4...")
    voice_path = os.path.join(_project_dir(pid), "audio", "voice.mp3")
    music_rel = str(a2.get("src") or "")
    if music_rel:
        music_path = os.path.join(BASE_DIR, music_rel.split("?")[0].lstrip("/"))
    else:
        music_path = media_engine.ensure_music_bed(BASE_DIR)
    comp = media_engine.compile_godot_timeline(
        avi_path, voice_path, music_path, out_path,
        project=p, base_dir=BASE_DIR, fast=fast,
    )
    if not comp.get("ok"):
        raise HTTPException(status_code=500, detail=f"FFmpeg transcode failed: {comp.get('error')}")
    try:
        os.remove(avi_path)
    except OSError:
        pass
    p.setdefault("artifacts", {})["godot"] = {
        "version": movie.get("version", ""),
        "movie_duration": movie.get("duration", 0),
        "frames": movie.get("frames", 0),
        "render_elapsed": movie.get("elapsed", 0),
        "stage_script": f"/projects/{pid}/stage_script.json",
    }
    p["final_video"] = f"/projects/{pid}/final.mp4"
    p["final_rev"] = int(p.get("final_rev") or 0) + 1
    p["status"] = "rendered"
    return p


def _rechoreo_beats(p: dict, seed: int = 0) -> list[dict]:
    beats = p.get("beats") or []
    if not beats:
        return []
    concept = p.get("concept_art") or _heuristic_concept(p.get("topic", ""), p.get("niche", ""))
    lines = [{"line": b.get("narration_line", "")} for b in beats]
    anns = _deterministic_choreo(lines, concept, seed=seed)
    choreo = []
    for beat, ann in zip(beats, anns):
        ch = _find_char(p, ann.get("character_id"))
        env = _find_env(p, ann.get("environment_id"))
        beat.update({
            "character_id": ch.get("id"),
            "environment_id": env.get("id"),
            "biome": env.get("biome", "study"),
            "blueprint": [dict(b) for b in env.get("blueprint", [])],
            "speaker": ch.get("name") or beat.get("speaker") or "FIGURA",
            "accent": _snap(ch.get("accent") or "#ff2674"),
            "tile": ann["tile"],
            "facing": ann["facing"],
            "action": ann["action"],
            "mood": ann["mood"],
            "prop": ann["prop"],
            "emote": ann["emote"],
        })
        choreo.append({"index": int(beat.get("idx") or 0), **ann})
    p["choreography"] = choreo
    return beats


def _prepare_media(pid: str, p: dict | None = None, fast: bool = False) -> dict:
    if p is None:
        p = _load_project(pid)
    script = str(p.get("script") or "").strip()
    if not script:
        raise HTTPException(status_code=400, detail="Script is empty; write or generate a script first.")
    if not godot_engine.status().get("connected"):
        raise HTTPException(status_code=503,
                            detail="Godot 4.8 is required for rendering (install Godot 4.8 or set GODOT_BIN).")
    p["script"] = script
    _set_progress(pid, 3, "Synthesizing human voice...")
    with _RENDER_LOCK:
        try:
            t1 = p["tracks"]["t1_captions"]
            font_size = int(_clamp(int(t1.get("font_size", 78) or 78), 24, 180))
            color = str(t1.get("color") or "#ffd100")
            margin_v = int(_clamp(int(t1.get("margin_v", 340) or 340), 0, 1600))
            voice = str(p.get("voice") or DEFAULT_VOICE)
            res = _synthesize_voice(pid, script, voice, font_size, color, margin_v)
            voice_path = res.get("voice_path") or ""
            duration = float(res.get("duration") or 0.0)
            if duration <= 0.4 and voice_path and os.path.exists(voice_path):
                try:
                    duration = float(tts_engine.get_audio_duration(voice_path))
                except Exception:
                    duration = 0.0
            words = _normalize_words(res.get("words"))
            if not duration:
                duration = _estimate_words_duration(len(script.split()), None)
            art = p.setdefault("artifacts", {})
            art["words"] = _json_words(words)
            art["duration"] = round(duration, 3)
            art["tts_engine"] = res.get("engine") or "unknown"
            art["tts_errors"] = res.get("errors") or []
            p["last_voiced_script"] = script
            p["tracks"]["a1_voice"]["src"] = f"/projects/{pid}/audio/voice.mp3"
            p["tracks"]["t1_captions"]["src"] = f"/projects/{pid}/audio/subs.ass"
            _refresh_subs(p)
            _set_progress(pid, 12, "Locking cast and worlds (Pass 1)...")
            p["concept_art"] = generate_cast(p, force=False)
            _set_progress(pid, 20, "Choreographing beats (Pass 2)...")
            beats = _build_beats(p, words, duration)
            if not beats:
                raise HTTPException(status_code=400, detail="Could not split the script into beats.")
            p["beats"] = beats
            p["status"] = "beats"
            _save_project(p)
            _write_stage_script(p)
            # Godot 4.8 Movie Maker renders the whole sentence timeline in one pass.
            p["tracks"]["v1"] = []
            p["status"] = "media"
            _save_project(p)
            _set_progress(pid, 45, f"Godot 4.8 stage: {len(beats)} sentence beats",
                          beats_total=len(beats), beats_done=0)
            _compile_project(p, fast=fast, pct_from=55)
            _set_progress(pid, 100, "Render complete", final_video=p.get("final_video", ""),
                          final_rev=p.get("final_rev", 0))
            _save_project(p)
        except HTTPException:
            _set_progress(pid, 100, "Failed", error="request error")
            raise
        except Exception as e:
            _set_progress(pid, 100, "Failed", error=str(e)[:300])
            raise HTTPException(status_code=500, detail=f"Render failed: {e}") from e
    return p


def _clear_stale_media(p: dict, clear_concept: bool = False):
    p["beats"] = []
    p["choreography"] = []
    p["tracks"]["v1"] = []
    p["final_video"] = ""
    p["artifacts"] = {}
    p["status"] = "draft"
    if clear_concept:
        p["concept_art"] = {"characters": [], "environments": [], "warning": ""}


def _art_status() -> dict:
    g = godot_engine.status()
    return {
        "engine": "godot-stage-bubblegum16",
        "default_provider": "bubblegum16-iso",
        "palette": "Bubblegum-16",
        "projection": "2:1 isometric",
        "fps": 30,
        "external_art": True,
        "deterministic": True,
        "renderer": "Godot 4.8 Movie Maker -> FFmpeg",
        "godot": g,
        "godot_version": g.get("version", ""),
        "godot_connected": bool(g.get("connected")),
        "assets_count": asset_pack.asset_count(),
    }


def _set_env_value(name: str, value: str):
    if not os.path.exists(ENV_PATH):
        open(ENV_PATH, "w", encoding="utf-8").close()
    set_key(ENV_PATH, name, value)
    os.environ[name] = value


def _trim_script_words(script: str, target_seconds) -> str:
    try:
        target = max(18, int(round(float(target_seconds) * 2.6)))
    except Exception:
        return script
    words = str(script or "").split()
    if len(words) <= target:
        return str(script or "").strip()
    text = " ".join(words[:target])
    idx = max(text.rfind(". "), text.rfind("! "), text.rfind("? "))
    if idx >= int(len(text) * 0.55):
        return text[:idx + 1].strip()
    return text.rstrip(" ,;:") .rstrip() + "."


@app.get("/")
def root():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/health")
def health():
    g = godot_engine.status()
    return {"ok": True, "engine": "godot-stage-bubblegum16", "palette": "Bubblegum-16",
            "projection": "2:1 isometric", "fps": 30,
            "godot": g.get("version", ""), "godot_connected": bool(g.get("connected")),
            "assets_count": asset_pack.asset_count()}


@app.get("/api/bootstrap")
def bootstrap():
    return {
        "projects": _list_projects(),
        "niches": _load_niches(),
        "voices": tts_engine.VOICES,
        "music_files": _music_files(),
        "api_key_set": bool(_api_key()),
        "art_status": _art_status(),
        "default_voice": DEFAULT_VOICE,
        "engine": "bubblegum16-iso",
    }


@app.post("/api/settings")
def update_settings(body: dict = Body(default={})):
    api_key = str(body.get("api_key") or "").strip()
    if api_key:
        _set_env_value("DEEPSEEK_API_KEY", api_key)
    niches = _load_niches()
    new_niche = str(body.get("new_niche") or body.get("add_niche") or "").strip()
    if new_niche and new_niche not in niches:
        niches.append(new_niche[:60])
        _save_niches(niches)
    rem = str(body.get("remove_niche") or body.get("delete_niche") or "").strip()
    if rem and rem in niches and len(niches) > 1:
        niches = [n for n in niches if n != rem]
        _save_niches(niches)
    if isinstance(body.get("niches"), list) and body["niches"]:
        clean = [str(n).strip()[:60] for n in body["niches"] if str(n).strip()]
        if clean:
            niches = clean
            _save_niches(niches)
    art = _art_status()
    return {
        "api_key_set": bool(_api_key()),
        "niches": niches,
        "art_status": art,
    }


@app.delete("/api/niches/{name}")
def delete_niche(name: str):
    niches = _load_niches()
    if name in niches and len(niches) > 1:
        niches = [n for n in niches if n != name]
        _save_niches(niches)
    return {"niches": niches}


@app.get("/api/projects")
def list_projects():
    return {"projects": _list_projects()}


@app.post("/api/projects")
def create_project(body: dict = Body(default={})):
    import uuid
    pid = "ep_" + uuid.uuid4().hex[:10]
    niche = str(body.get("niche") or DEFAULT_NICHES[0]).strip()
    title = str(body.get("title") or "Untitled Short").strip()[:80] or "Untitled Short"
    p = _ensure_project_shape({
        "id": pid, "title": title, "niche": niche, "topic": "",
        "voice": body.get("voice") or DEFAULT_VOICE,
        "visual_mode": "pixel", "engine": "bubblegum16-iso", "status": "draft",
    })
    p["concept_art"] = {"characters": [], "environments": [], "warning": ""}
    _save_project(p)
    _set_progress(pid, 0, "Created")
    return _public_project(p)


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return _public_project(_load_project(pid))


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    import shutil
    pdir = _project_dir(pid)
    if not os.path.isdir(pdir):
        raise HTTPException(status_code=404, detail="Project not found")
    shutil.rmtree(pdir, ignore_errors=True)
    _PROGRESS.pop(pid, None)
    return {"ok": True, "deleted": pid}


@app.post("/api/projects/{pid}/save")
def save_project(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    old_script = str(p.get("script") or "").strip()
    for key in ("title", "niche", "topic", "script", "ai_draft", "voice",
                "visual_mode", "engine", "style_bible"):
        if key in body and body[key] is not None:
            p[key] = body[key]
    if isinstance(body.get("tracks"), dict):
        p["tracks"] = body["tracks"]
    if isinstance(body.get("beats"), list):
        p["beats"] = body["beats"]
    if isinstance(body.get("choreography"), list):
        p["choreography"] = body["choreography"]
    p = _ensure_project_shape(p)
    ca = body.get("concept_art")
    if isinstance(ca, dict) and (ca.get("characters") or ca.get("environments")):
        ca["warning"] = ca.get("warning") or p["concept_art"].get("warning", "")
        p["concept_art"] = ca
        p = _ensure_project_shape(p)
    new_script = str(p.get("script") or "").strip()
    if new_script != old_script:
        _clear_stale_media(p)
        p["last_voiced_script"] = ""
        p["script"] = new_script
    _save_project(p)
    return _public_project(p)


@app.post("/api/projects/{pid}/generate_script")
def generate_script(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    topic = str(body.get("topic") or p.get("topic") or p.get("title") or "").strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Enter a topic first.")
    niche = str(body.get("niche") or p.get("niche") or DEFAULT_NICHES[0]).strip()
    _set_progress(pid, 5, "Researching facts and drafting script...")
    result = _generate_script_text(topic, niche)
    p = _ensure_project_shape(p)
    p["topic"] = topic
    p["niche"] = niche
    p["title"] = str(result.get("title") or p.get("title") or topic[:60])
    # Script-Review rule: the freshly generated script is ALWAYS written to the
    # project (never skipped/merged with a stale draft), and the Godot PMD HUD
    # stays the only dialogue renderer (.ass captions forced off).
    script_text = str(result.get("script") or "").strip()
    p["script"] = script_text
    p["ai_draft"] = script_text
    _clear_stale_media(p, clear_concept=True)
    p["last_voiced_script"] = ""
    p["script_source"] = result.get("source", "")
    p["wash_caught"] = result.get("caught") or []
    p["wash_remaining"] = result.get("remaining") or []
    p["word_count"] = len(script_text.split())
    p["est_seconds"] = max(1, round(len(script_text.split()) / 2.6))
    p = _ensure_project_shape(p)
    p["tracks"]["t1_captions"]["enabled"] = False
    _save_project(p)
    _set_progress(pid, 100, "Script ready")
    return _public_project(p)


@app.post("/api/projects/{pid}/wash_or_trim")
def wash_or_trim(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    old_script = str(p.get("script") or "").strip()
    text = str(body.get("script") or old_script).strip()
    if not text:
        raise HTTPException(status_code=400, detail="Script is empty.")
    target_seconds = body.get("target_seconds")
    target_words = None
    try:
        if target_seconds:
            target_words = max(18, int(round(float(target_seconds) * 2.6)))
            text = _trim_script_words(text, target_seconds)
    except Exception:
        target_words = None
    script = None
    caught: list = []
    remaining: list = []
    client = _deepseek_client()
    if client is not None:
        try:
            res = human_wash.apply_human_wash(
                client, text, target_words=target_words,
                note=f"{p.get('topic') or p.get('title')} :: Bubblegum-16 isometric Shorts")
            script = res.get("script") or text
            caught = res.get("caught") or []
            remaining = res.get("remaining") or []
        except Exception:
            script = None
    if not script:
        caught = human_wash.collect_issues(text)
        script = human_wash.break_mechanical_tricolons(_tidy_contractions(text))
        remaining = human_wash.collect_issues(script)
    script = " ".join(script.split()).strip()
    p = _ensure_project_shape(p)
    p["script"] = script
    if script != old_script:
        _clear_stale_media(p)
        p["last_voiced_script"] = ""
    p["wash_caught"] = caught
    p["wash_remaining"] = remaining
    p["word_count"] = len(script.split())
    p["est_seconds"] = max(1, round(len(script.split()) / 2.6))
    _save_project(p)
    return {
        "script": script,
        "caught": caught,
        "remaining": remaining,
        "word_count": len(script.split()),
        "est_seconds": p["est_seconds"],
        "project": _public_project(p),
    }


@app.post("/api/research")
def research(body: dict = Body(default={})):
    niche = str(body.get("niche") or DEFAULT_NICHES[0]).strip()
    seed = str(body.get("seed") or "").strip()
    client = _deepseek_client() if _api_key() else None
    try:
        ideas = research_facts.research_trends(niche, seed, client=client)
    except Exception:
        ideas = research_facts.research_trends(niche, seed, client=None)
    return {"ideas": ideas}


@app.post("/api/tts/preview")
def tts_preview(body: dict = Body(default={})):
    voice = str(body.get("voice") or DEFAULT_VOICE).strip()
    out = os.path.join(SHARED_DIR, "voice_preview.mp3")
    try:
        tts_engine.preview_to_disk(voice, out, timeout=45.0)
    except Exception:
        import shutil
        import subprocess
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        try:
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                 "-i", "anullsrc=r=44100:cl=stereo", "-t", "1.2", "-q:a", "9", out],
                capture_output=True, text=True, timeout=30, check=False)
        except Exception:
            pass
    return {"url": "/shared/voice_preview.mp3", "voice": voice}


@app.get("/api/projects/{pid}/progress")
def project_progress(pid: str):
    return _get_progress(pid)


@app.post("/api/projects/{pid}/plan_concept_art")
def plan_concept_art(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    if not str(p.get("script") or "").strip():
        raise HTTPException(status_code=400, detail="Script is empty; generate or write one first.")
    force = bool(body.get("force"))
    _set_progress(pid, 5, "Pass 1: locking cast & worlds, painting CC0 8-way sheets...")
    p["concept_art"] = generate_cast(p, force=force)
    if force and p.get("beats"):
        seed = sum(int(a.get("rev", 0) or 0)
                   for a in (p["concept_art"].get("characters", []) +
                             p["concept_art"].get("environments", [])))
        _rechoreo_beats(p, seed=seed)
    if p.get("tracks", {}).get("v1"):
        p["status"] = "concept"
    _set_progress(pid, 100, "CC0 concept previews locked")
    _save_project(p)
    return {"project": _public_project(p), "concept_art": p["concept_art"]}


@app.post("/api/projects/{pid}/generate_cast")
def generate_cast_endpoint(pid: str, body: dict = Body(default={})):
    """Re-render the explicit CC0 cast/world previews in projects/{pid}/concept/."""
    p = _load_project(pid)
    if not str(p.get("script") or "").strip():
        raise HTTPException(status_code=400, detail="Script is empty; generate or write one first.")
    _set_progress(pid, 5, "Painting CC0 actor/creature sheets & Godot world previews...")
    p["concept_art"] = generate_cast(p, force=bool(body.get("force")))
    _set_progress(pid, 100, "CC0 cast previews ready")
    _save_project(p)
    return {"project": _public_project(p), "concept_art": p["concept_art"]}


def _bump_asset_seed(asset: dict) -> None:
    asset["seed"] = (int(asset.get("seed", 0) or 0) + 101) % 100000
    asset["rev"] = int(asset.get("rev", 0) or 0) + 1


@app.post("/api/projects/{pid}/regenerate_cast")
def regenerate_cast(pid: str, body: dict = Body(default={})):
    """Bump cast seed(s), re-render the CC0 cast cards, save project.json."""
    p = _load_project(pid)
    if not str(p.get("script") or "").strip():
        raise HTTPException(status_code=400, detail="Script is empty; generate or write one first.")
    chars = [c for c in (p["concept_art"].get("characters") or []) if isinstance(c, dict)]
    if not chars:
        raise HTTPException(status_code=400, detail="No cast locked yet; run Pass 1 first.")
    target_id = str(body.get("id") or "").strip()
    targets = [c for c in chars if c.get("id") == target_id] if target_id else chars
    if not targets:
        raise HTTPException(status_code=404, detail=f"character {target_id!r} not found")
    _set_progress(pid, 10, "Regenerating CC0 cast cards...")
    for ch in targets:
        if target_id and body.get("visual_dna") is not None:
            ch["visual_dna"] = str(body.get("visual_dna") or "").strip()[:280]
        _bump_asset_seed(ch)
    _render_concept_art(pid, p["concept_art"], only=[c.get("id") for c in targets])
    _set_progress(pid, 100, "Cast regenerated")
    _save_project(p)
    return _public_project(p)


@app.post("/api/projects/{pid}/regenerate_world")
def regenerate_world(pid: str, body: dict = Body(default={})):
    """Bump world seed(s), re-render the Godot world preview PNG, save project.json."""
    p = _load_project(pid)
    if not str(p.get("script") or "").strip():
        raise HTTPException(status_code=400, detail="Script is empty; generate or write one first.")
    envs = [e for e in (p["concept_art"].get("environments") or []) if isinstance(e, dict)]
    if not envs:
        raise HTTPException(status_code=400, detail="No worlds locked yet; run Pass 1 first.")
    target_id = str(body.get("id") or "").strip()
    targets = [e for e in envs if e.get("id") == target_id] if target_id else envs
    if not targets:
        raise HTTPException(status_code=404, detail=f"environment {target_id!r} not found")
    _set_progress(pid, 10, "Regenerating Godot world preview...")
    for env in targets:
        if target_id and body.get("visual_dna") is not None:
            env["visual_dna"] = str(body.get("visual_dna") or "").strip()[:280]
        _bump_asset_seed(env)
    _render_concept_art(pid, p["concept_art"], only=[e.get("id") for e in targets])
    failed = [e for e in targets if e.get("art_error")]
    _set_progress(pid, 100, "World regenerated" if not failed else f"World preview error: {failed[0]['art_error'][:80]}")
    _save_project(p)
    if failed:
        raise HTTPException(status_code=502, detail=f"Godot world preview failed: {failed[0]['art_error']}")
    return _public_project(p)


@app.post("/api/projects/{pid}/concept_art/regenerate")
def regenerate_concept(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    p = _ensure_project_shape(p)
    kind = str(body.get("kind") or "").strip().lower()
    aid = str(body.get("id") or "").strip()
    if kind not in ("character", "character_art", "char", "environment", "env", "world", "environment_art"):
        raise HTTPException(status_code=400, detail="kind must be 'character' or 'environment'")
    is_char = kind.startswith("char")
    assets = p["concept_art"].get("characters" if is_char else "environments") or []
    target = next((a for a in assets if a.get("id") == aid), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"{kind} {aid!r} not found")
    if body.get("visual_dna") is not None:
        target["visual_dna"] = str(body.get("visual_dna") or "").strip()[:280]
    if body.get("new_seed", True):
        _bump_asset_seed(target)
    else:
        target["rev"] = int(target.get("rev", 0) or 0) + 1
    _render_concept_art(pid, p["concept_art"], only=[aid])
    if target.get("art_error"):
        raise HTTPException(status_code=502, detail=f"Concept render failed: {target['art_error']}")
    seed = sum(int(a.get("rev", 0) or 0)
               for a in (p["concept_art"].get("characters", []) +
                         p["concept_art"].get("environments", [])))
    if p.get("beats"):
        _rechoreo_beats(p, seed=seed)
    _set_progress(pid, 100, f"Repainted {aid}")
    _save_project(p)
    return {"project": _public_project(p)}


@app.post("/api/projects/{pid}/build_media")
def build_media(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    p = _ensure_project_shape(p)
    for key in ("script", "voice", "title"):
        if body.get(key) is not None:
            p[key] = body[key]
    p["visual_mode"] = "pixel"
    p["engine"] = "bubblegum16-iso"
    p["fast_render"] = bool(body.get("draft"))
    p["script"] = str(p.get("script") or "").strip()
    if not p["script"]:
        raise HTTPException(status_code=400, detail="Script is empty; write or generate one first.")
    _save_project(p)
    p = _prepare_media(pid, p, fast=bool(body.get("draft")))
    return _public_project(p)


@app.post("/api/projects/{pid}/mend_and_render")
def mend_and_render(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    if not godot_engine.status().get("connected"):
        raise HTTPException(status_code=503,
                            detail="Godot 4.8 is required for rendering (install Godot 4.8 or set GODOT_BIN).")
    if not str(p.get("script") or "").strip():
        raise HTTPException(status_code=400, detail="Script is empty; write or generate one first.")
    fast = bool(body.get("fast", p.get("fast_render", False)))
    with _RENDER_LOCK:
        _set_progress(pid, 5, "Re-rendering final 1080x1920 mp4...")
        _compile_project(p, fast=fast, pct_from=20)
        _set_progress(pid, 100, "Render complete", final_video=p.get("final_video", ""),
                      final_rev=p.get("final_rev", 0))
        _save_project(p)
    return _public_project(p)


@app.get("/api/projects/{pid}/download")
def download_project(pid: str):
    p = _load_project(pid)
    path = os.path.join(_project_dir(pid), "final.mp4")
    if not p.get("final_video") or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="No rendered video yet.")
    return FileResponse(path, media_type="video/mp4", filename=f"{pid}.mp4")


def _probe_duration(path: str) -> float:
    import shutil
    import subprocess
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=30)
        for line in proc.stdout.strip().splitlines():
            try:
                val = float(line.strip())
                if val > 0:
                    return val
            except ValueError:
                continue
    except Exception:
        pass
    return 0.0


@app.post("/api/projects/{pid}/upload_clip")
async def upload_clip(pid: str, clip_id: str = Form(...), file: UploadFile = File(...)):
    import shutil
    import subprocess
    p = _load_project(pid)
    p = _ensure_project_shape(p)
    clips = p["tracks"]["v1"]
    clip = next((c for c in clips if c.get("id") == clip_id), None)
    if clip is None:
        raise HTTPException(status_code=404, detail=f"Clip {clip_id!r} not found")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    fname = file.filename or "upload"
    ctype = (file.content_type or "").lower()
    ext = os.path.splitext(fname)[1].lower()
    is_image = ctype.startswith("image/") or ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
    if not ext:
        ext = ".png" if is_image else ".mp4"
    updir = os.path.join(_project_dir(pid), "clips", "uploads")
    os.makedirs(updir, exist_ok=True)
    stamp = int(time.time() * 1000)
    safe_id = "".join(ch for ch in str(clip_id) if ch.isalnum() or ch in "-_") or "clip"
    raw_path = os.path.join(updir, f"raw_{safe_id}_{stamp}{ext}")
    with open(raw_path, "wb") as fh:
        fh.write(data)
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    out_name = f"upload_{safe_id}_{stamp}.mp4"
    out_path = os.path.join(updir, out_name)
    kf_name = f"upload_{safe_id}_{stamp}.jpg"
    kf_path = os.path.join(updir, kf_name)
    vf = ("scale=1080:1920:force_original_aspect_ratio=decrease,"
          "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30,"
          "scale=in_range=auto:out_range=tv,format=yuv420p")
    try:
        dur = float(clip.get("duration") or 0) or 3.0
        if is_image:
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                   "-loop", "1", "-t", f"{dur:.3f}", "-i", raw_path,
                   "-vf", vf, "-r", "30", "-c:v", "libx264", "-preset", "veryfast",
                   "-crf", "20", "-pix_fmt", "yuv420p", "-color_range", "tv",
                   "-colorspace", "bt709", "-an", "-movflags", "+faststart", out_path]
        else:
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                   "-i", raw_path, "-vf", vf, "-r", "30", "-c:v", "libx264",
                   "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                   "-color_range", "tv", "-colorspace", "bt709", "-an",
                   "-movflags", "+faststart", out_path]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        if proc.returncode != 0:
            raise HTTPException(status_code=400,
                                detail=f"Could not process upload: {(proc.stderr or '')[-300:]}")
        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", "0.05",
             "-i", out_path, "-frames:v", "1", "-vf", "scale=540:960", "-q:v", "3", kf_path],
            capture_output=True, text=True, timeout=60)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not process upload: {e}") from e
    new_dur = _probe_duration(out_path) or dur
    clip["src"] = f"/projects/{pid}/clips/uploads/{out_name}"
    clip["keyframe_src"] = f"/projects/{pid}/clips/uploads/{kf_name}"
    clip["duration"] = round(float(new_dur), 3)
    clip["mime"] = "video/mp4"
    clip["uploaded"] = True
    bidx = clip.get("beat_idx")
    if isinstance(bidx, int) and 0 <= bidx < len(p.get("beats") or []):
        p["beats"][bidx]["duration"] = clip["duration"]
    if p.get("status") in ("rendered", "ready"):
        p["status"] = "media"
    _save_project(p)
    _set_progress(pid, 100, f"Uploaded new clip for {clip_id}")
    out = _public_project(p)
    out["uploaded_clip"] = clip
    return out


def _apply_ai_edit(instruction: str, p: dict) -> tuple[list[str], dict]:
    """Deterministic senior-editor intents on the timeline (no randomness)."""
    import re as _re
    txt = " ".join(str(instruction or "").lower().split())
    t1 = p["tracks"]["t1_captions"]
    a1 = p["tracks"]["a1_voice"]
    a2 = p["tracks"]["a2_music"]
    notes: list[str] = []
    if _re.search(r"\b(caption|subtitle|text)s?\b", txt):
        if _re.search(r"\b(big|bigger|larger|huge|increase|grow)\b", txt):
            old = int(t1.get("font_size", 78) or 78)
            t1["font_size"] = int(_clamp(old + 14, 24, 180))
            notes.append(f"captions bigger ({old} -> {t1['font_size']})")
        if _re.search(r"\b(small|smaller|tiny|shrink|reduce)\b", txt):
            old = int(t1.get("font_size", 78) or 78)
            t1["font_size"] = int(_clamp(old - 12, 24, 180))
            notes.append(f"captions smaller ({old} -> {t1['font_size']})")
        if _re.search(r"\b(higher|lift)\b", txt):
            old = int(t1.get("margin_v", 340) or 340)
            t1["margin_v"] = int(_clamp(old - 60, 0, 1600))
            notes.append(f"captions moved up (margin {old} -> {t1['margin_v']})")
        if _re.search(r"\b(lower|down)\b", txt) and not _re.search(r"\b(music|bgm|volume)\b", txt):
            old = int(t1.get("margin_v", 340) or 340)
            t1["margin_v"] = int(_clamp(old + 60, 0, 1600))
            notes.append(f"captions moved down (margin {old} -> {t1['margin_v']})")
        if _re.search(r"\b(off|disable|hide)\b", txt):
            t1["enabled"] = False
            notes.append("captions disabled")
        if _re.search(r"\b(on|enable|show)\b", txt):
            # The stage HUD always shows dialogue; .ass overlays stay off.
            t1["enabled"] = False
            notes.append("dialogue shown in the stage HUD (no .ass overlay)")
    color_map = {
        "red": "#ff2674", "pink": "#ff7ad9", "yellow": "#ffd100",
        "white": "#fafdff", "cyan": "#22e3ff", "blue": "#38a3ff",
        "green": "#3ddc97", "orange": "#ff9f45",
    }
    for cname, hexv in color_map.items():
        if _re.search(rf"\b{cname}\b", txt) and _re.search(r"\b(caption|subtitle|text|color|colour)\b", txt):
            if str(t1.get("color", "")).lower() != hexv:
                t1["color"] = hexv
                notes.append(f"caption color -> {cname}")
            break
    music_ctx = _re.search(r"\b(music|bgm|background|track)\b", txt) or "duck" in txt
    if music_ctx:
        if _re.search(r"\b(mute|silence|kill|remove)\b", txt):
            a2["muted"] = True
            notes.append("music muted")
        if _re.search(r"\b(lower|quieter|down|duck|reduce|less|softer|drop)\b", txt):
            old = float(a2.get("volume", 0.12) or 0.12)
            a2["muted"] = False
            a2["volume"] = round(max(0.0, min(1.0, old * 0.5)), 3)
            notes.append(f"music volume lowered ({old} -> {a2['volume']})")
        if _re.search(r"\b(louder|up|raise|more|boost)\b", txt):
            old = float(a2.get("volume", 0.12) or 0.12)
            a2["muted"] = False
            a2["volume"] = round(max(0.0, min(1.0, old * 1.8 + 0.02)), 3)
            notes.append(f"music volume raised ({old} -> {a2['volume']})")
    if _re.search(r"\b(mute|silence)\b", txt) and _re.search(r"\b(voice|narration|vocals?)\b", txt):
        a1["muted"] = True
        notes.append("narration muted")
    if _re.search(r"\b(unmute|restore)\b", txt) and _re.search(r"\b(voice|narration|music)\b", txt):
        a1["muted"] = False
        a2["muted"] = False
        notes.append("audio restored")
    if _re.search(r"\b(voice|narrator)\b", txt) and _re.search(r"\b(woman|female|girl)\b", txt):
        female = next((v for v in getattr(tts_engine, "VOICES", []) if v.endswith("Neural")
                       and v.split("-")[-1].startswith(("Aria", "Jenny", "Emma", "Ava", "Sonia", "Michelle"))), "")
        if female and p.get("voice") != female:
            old = p.get("voice")
            p["voice"] = female
            notes.append(f"voice -> {female.split('-')[-1]} (was {old})")
    if _re.search(r"\b(man|male|guy|boy)\b", txt) and _re.search(r"\b(voice|narrator)\b", txt):
        male = next((v for v in getattr(tts_engine, "VOICES", []) if v.endswith("Neural")
                     and v.split("-")[-1].startswith(("Guy", "Andrew", "Brian", "Christopher", "Eric"))), "")
        if male and p.get("voice") != male:
            old = p.get("voice")
            p["voice"] = male
            notes.append(f"voice -> {male.split('-')[-1]} (was {old})")
    return notes, {"clips": len(p["tracks"].get("v1") or [])}


@app.post("/api/projects/{pid}/ai_edit")
def ai_edit(pid: str, body: dict = Body(default={})):
    p = _load_project(pid)
    if not (p.get("tracks", {}).get("v1")) and not (p.get("final_video") or p.get("beats")):
        raise HTTPException(status_code=400, detail="No timeline to edit yet; build the media first.")
    instruction = str(body.get("instruction") or "").strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="Say what you want changed.")
    notes, _meta = _apply_ai_edit(instruction, p)
    if not notes:
        reply = ("I kept the timeline as is. Try: 'make captions bigger', 'lower the music', "
                 "'caption color pink', or 'mute the music'.")
        return {"reply": reply, "project": _public_project(p), "changed": False}
    fast = bool(body.get("fast", p.get("fast_render", False)))
    with _RENDER_LOCK:
        _set_progress(pid, 15, "AI Editor applying changes...")
        _compile_project(p, fast=fast, pct_from=40)
        _set_progress(pid, 100, "AI edit applied & re-rendered",
                      final_video=p.get("final_video", ""), final_rev=p.get("final_rev", 0))
        _save_project(p)
    reply = "Applied: " + "; ".join(notes) + ". Re-rendered final.mp4."
    return {"reply": reply, "project": _public_project(p), "changed": True, "applied": notes}


@app.post("/api/projects/{pid}/update_clip_beat")
def update_clip_beat(pid: str, body: dict = Body(default={})):
    """Edit one beat and rebuild the Godot stage script (optionally re-render).

    The Godot Movie Maker renders the whole sentence timeline in one pass, so
    there are no per-beat V1 clips: beats are addressed directly by
    `beat_idx` (or a `clip_XX` id whose number maps to beat XX).
    """
    p = _load_project(pid)
    p = _ensure_project_shape(p)
    beats = p.get("beats") or []
    bidx = body.get("beat_idx")
    clip_id = str(body.get("clip_id") or body.get("id") or "").strip()
    if not isinstance(bidx, int) and clip_id:
        m = re.search(r"(\d+)$", clip_id)
        if m:
            bidx = int(m.group(1)) - 1
    if not isinstance(bidx, int) or not (0 <= bidx < len(beats)):
        raise HTTPException(status_code=404, detail="Beat not found; build the media first.")
    beat = beats[bidx]
    for key in ("action", "mood", "facing", "prop", "emote", "tile", "character_id", "environment_id"):
        if body.get(key) is not None:
            beat[key] = body[key]
    if "emote" in body:
        em = body.get("emote")
        beat["emote"] = em if em in pe.EMOTES else None
    if "prop" in body:
        pr = body.get("prop")
        beat["prop"] = pr if pr in pe.PROPS else None
    if body.get("character_id") is not None:
        ch = _find_char(p, beat.get("character_id"))
        beat["character_id"] = ch.get("id")
        beat["speaker"] = ch.get("name") or beat.get("speaker")
        beat["accent"] = _snap(ch.get("accent") or "#ff2674")
    if body.get("environment_id") is not None:
        env = _find_env(p, beat.get("environment_id"))
        beat["environment_id"] = env.get("id")
        beat["biome"] = env.get("biome", beat.get("biome"))
        beat["blueprint"] = [dict(b) for b in env.get("blueprint", [])]
    beat["action"] = _norm_action(beat.get("action"))
    beat["mood"] = _norm_mood(beat.get("mood"), beat.get("mood") or "talking")
    beat["facing"] = _norm_facing(beat.get("facing"), bidx)
    if body.get("tile") is not None:
        beat["tile"] = _norm_tile(body.get("tile"), bidx)
    beat["clip"] = None
    p["choreography"] = [
        {**c, "tile": beat.get("tile") if c.get("index") == bidx else c.get("tile"),
         "facing": beat.get("facing") if c.get("index") == bidx else c.get("facing"),
         "action": beat.get("action") if c.get("index") == bidx else c.get("action"),
         "mood": beat.get("mood") if c.get("index") == bidx else c.get("mood"),
         "prop": beat.get("prop") if c.get("index") == bidx else c.get("prop"),
         "emote": beat.get("emote") if c.get("index") == bidx else c.get("emote")}
        for c in (p.get("choreography") or [])
    ]
    _set_progress(pid, 20, f"Hot-reloading beat {bidx + 1}...")
    _write_stage_script(p)
    _save_project(p)
    if bool(body.get("render", False)):
        with _RENDER_LOCK:
            _compile_project(p, fast=bool(body.get("draft", p.get("fast_render", False))), pct_from=70)
            _save_project(p)
    _set_progress(pid, 100, f"Beat {bidx + 1} hot-reloaded")
    clips = p["tracks"].get("v1") or []
    clip = clips[bidx] if 0 <= bidx < len(clips) else None
    return {"clip": clip, "beat": beat, "project": _public_project(p)}

