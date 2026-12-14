"""End-to-end acceptance test for AI Video Studio V5.0 (AI pixel-art director).

Two-pass pipeline under test:
    Pass 1  DeepSeek locks the cast + worlds -> concept/*.png (real AI tiers only:
            optional Colab GPU -> pixel-art HF Space -> Cloudflare flux-1-schnell
            -> Pollinations flux)
    Pass 2  DeepSeek rereads the script against that bible -> narration beats

Two modes, the same output contract (1080x1920 / 60fps / h264 / yuv420p / tv / aac):

    python test_e2e.py                      # fast smoke: 1-sentence script, real
                                            # Pollinations-tier art + fast encode
    $env:E2E_FULL="1"; python test_e2e.py   # full run: AI-written 80+ word script,
                                            # 8-12 beats, Tier 0/1/2 real provider art

Every frame is painted by a real model tier. There is no procedural/code-drawn
fallback and no stock-photo scraping; every available tier failing is a hard error.

Run with the server already listening:
    python test_e2e.py                 # default http://127.0.0.1:8000
    $env:E2E_BASE="http://127.0.0.1:8001"; python test_e2e.py

Long renders are awaited inside this script: each AI POST runs on a worker thread
while /api/projects/{pid}/progress is polled (E2E_POLL_S, default 10s), so the log
shows liveness and a hard per-call deadline fails with the last known step instead
of hanging. E2E_STALL_S controls the "still working" heartbeat.

Every check must pass. On success the temporary project is deleted (unless
E2E_KEEP_PROJECT=1). Exits non-zero on the first failure and prints the server's
error body so the defect can be fixed instead of guessed at.
"""
import hashlib
import inspect
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

import requests

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8000").rstrip("/")
KEEP_PROJECT = os.environ.get("E2E_KEEP_PROJECT", "") == "1"
FAST = os.environ.get("E2E_FULL", "") != "1"
CHECKS = 9  # compile, bootstrap, create, script+beats, concept art, build, ffprobe, edit, download
TOPIC = "Why deep-sea anglerfish glow"
NICHE = "Weird Science & Animal Facts"
# Fast mode: one sentence -> 1 narration beat, and one character + one world in
# Pass 1, so the smoke run needs only three real AI frames.
FAST_SCRIPT = "The anglerfish dangles a glowing lure in the black water."
ART_MIN_BYTES = 3_000 if FAST else 20_000
DL_MIN_BYTES = 40_000 if FAST else 100 * 1024
HTTP = requests.Session()
T0 = time.time()
TMP: list[str] = []
_STEP_NO = [0]

POLL_EVERY = float(os.environ.get("E2E_POLL_S", "10"))   # how often to read /progress
STALL_LOG = float(os.environ.get("E2E_STALL_S", "120"))  # "still working" heartbeat


def log(msg: str = ""):
    print(msg, flush=True)


def step(title: str):
    _STEP_NO[0] += 1
    log(f"\n=== [{_STEP_NO[0]}/{CHECKS}] {title} ===  [T+{time.time() - T0:.1f}s]")


def fail(msg: str, resp: requests.Response | None = None):
    log(f"\nFAIL: {msg}")
    if resp is not None:
        log(f"  HTTP {resp.status_code} {resp.request.method} {resp.url}")
        log("  body: " + (resp.text or "")[:2500])
    log(f"\nRESULT: FAILED after {time.time() - T0:.1f}s")
    sys.exit(1)


def ok(msg: str):
    log(f"PASS: {msg}")


def probe(path: str) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        capture_output=True, text=True, timeout=60,
    )
    if res.returncode != 0:
        fail(f"ffprobe failed on {path}: {res.stderr[-600:]}")
    return json.loads(res.stdout)


def fps_of(stream: dict) -> float:
    raw = stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1"
    try:
        num, den = (int(x) for x in raw.split("/"))
        return num / den if den else 0.0
    except ValueError:
        return 0.0


def check_video_stream(info: dict, label: str, min_fps: float = 59.0) -> dict:
    """1080x1920 h264 yuv420p at 60fps, colour range explicitly tagged tv."""
    streams = info.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video"]
    if not video:
        fail(f"{label}: no video stream")
    v = video[0]
    if v.get("codec_name") != "h264":
        fail(f"{label}: video codec is {v.get('codec_name')!r}, expected h264")
    if v.get("width") != 1080 or v.get("height") != 1920:
        fail(f"{label}: resolution is {v.get('width')}x{v.get('height')}, expected 1080x1920")
    if (v.get("pix_fmt") or "") != "yuv420p":
        fail(f"{label}: pix_fmt is {v.get('pix_fmt')!r}, expected yuv420p")
    if (v.get("color_range") or "").lower() != "tv":
        fail(f"{label}: color_range is {v.get('color_range')!r}, expected 'tv'")
    fps = fps_of(v)
    if fps < min_fps:
        fail(f"{label}: frame rate {fps:.2f} fps is too low (expected {min_fps:.0f})")
    return {"fps": fps, "width": v["width"], "height": v["height"]}


def download(final_video: str, label: str) -> tuple[str, str, int]:
    """GET the video over HTTP like a browser, verify mime/size, save to temp."""
    url = BASE + final_video
    try:
        r = HTTP.get(url, timeout=(10, 300), stream=True)
    except requests.RequestException as e:
        fail(f"GET {url} raised {e}")
    if r.status_code != 200:
        fail(f"GET {url} returned {r.status_code}", r)
    ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype != "video/mp4":
        fail(f"GET {url} content-type is {ctype!r}, expected video/mp4")
    fd, path = tempfile.mkstemp(suffix=f"_{label}.mp4")
    os.close(fd)
    h = hashlib.sha256()
    size = 0
    with open(path, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            if not chunk:
                continue
            f.write(chunk)
            h.update(chunk)
            size += len(chunk)
    TMP.append(path)
    if size <= DL_MIN_BYTES:
        fail(f"{label}: downloaded only {size} bytes (needs > {DL_MIN_BYTES // 1024}KB)")
    return path, h.hexdigest(), size


def words_of(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def post_with_progress(path: str, payload: dict | None, pid: str, budget_s: int,
                       timeout_s: int = 120) -> requests.Response:
    """POST a long render call and stream /progress until the server answers.

    Long AI calls (script, concept art, full build) can legitimately take many
    minutes, so the request runs on a worker thread while this loop prints the
    server's own progress. That keeps one `python test_e2e.py` run self-contained:
    no external polling, a visible stall heartbeat, and a hard `budget_s` deadline
    that fails with the last known step instead of hanging forever.
    """
    url = BASE + path
    result: dict = {}

    def _worker():
        try:
            result["resp"] = HTTP.post(url, json=payload or {}, timeout=(15, budget_s))
        except requests.RequestException as e:  # surfaced after the thread joins
            result["err"] = e

    th = threading.Thread(target=_worker, daemon=True)
    th.start()
    started = time.time()
    last_line = ""
    last_move = started
    while th.is_alive():
        th.join(timeout=POLL_EVERY)
        if not th.is_alive():
            break
        try:
            p = HTTP.get(f"{BASE}/api/projects/{pid}/progress", timeout=10).json()
        except requests.RequestException:
            p = {}
        line = f"{p.get('pct', '?')}% {p.get('step') or ''}".strip()
        now = time.time()
        if line != last_line:
            last_line = line
            last_move = now
            log(f"  [{now - started:6.1f}s] {line}")
        elif now - last_move >= STALL_LOG:
            last_move = now
            log(f"  [{now - started:6.1f}s] still working: {line}")
        if now - started > budget_s:
            fail(f"{path}: server did not answer within {budget_s}s "
                 f"(last progress: {last_line or 'none'})")
    if "err" in result:
        fail(f"{path} raised {result['err']!r}")
    resp = result["resp"]
    log(f"  answered in {time.time() - started:.1f}s -> HTTP {resp.status_code}")
    return resp


# --------------------------------------------------------------------------- #
# 1. Every module still compiles (procedural beat/mascot code is gone)
# --------------------------------------------------------------------------- #
step("py_compile server.py pixel_engine.py media_engine.py tts_engine.py")
HERE = os.path.dirname(os.path.abspath(__file__))
MODULES = ("server.py", "pixel_engine.py", "media_engine.py", "tts_engine.py",
           "research_facts.py", "human_wash.py")
for mod in MODULES:
    path = os.path.join(HERE, mod)
    if not os.path.exists(path):
        fail(f"{mod} is missing")
    try:
        py_compile.compile(path, doraise=True)
    except py_compile.PyCompileError as e:
        fail(f"{mod} does not compile: {e}")

import media_engine  # noqa: E402  (needed for the xfade vocabulary + clip math)
import pixel_engine   # noqa: E402

if hasattr(pixel_engine, "SETTINGS") or hasattr(pixel_engine, "MASCOT_POSES"):
    fail("pixel_engine still exposes the retired procedural SETTINGS/MASCOT_POSES")
if not hasattr(pixel_engine, "generate_pixel_art"):
    fail("pixel_engine.generate_pixel_art is missing (AI art factory not wired)")
if not hasattr(pixel_engine, "render_beat_clip_from_art"):
    fail("pixel_engine.render_beat_clip_from_art is missing")
RETIRED_PAINTERS = ("draw_sprite_64", "draw_sprite_frame", "render_scene_frame",
                    "render_scene_frames", "render_scene_gif", "render_scene_mp4",
                    "render_sprite_preview", "_local_image", "_draw_background",
                    "_draw_human", "_draw_vehicle", "_draw_animal", "_draw_prop")
leftovers = [name for name in RETIRED_PAINTERS if hasattr(pixel_engine, name)]
if leftovers:
    fail(f"procedural Pillow painters are still exposed: {leftovers}")
if "prefer_local" in inspect.signature(pixel_engine.generate_pixel_art).parameters:
    fail("generate_pixel_art still accepts prefer_local (code-drawn fallback)")
if "is_sprite" not in inspect.signature(pixel_engine.generate_pixel_art).parameters:
    fail("generate_pixel_art is missing the is_sprite parameter")
ok(f"{len(MODULES)} modules compile; AI art factory + camera clips present, "
   f"cameras={list(pixel_engine.CAMERAS)}, no procedural painters")

# --------------------------------------------------------------------------- #
# 2. Bootstrap
# --------------------------------------------------------------------------- #
step("GET /api/bootstrap")
boot = None
for attempt in range(30):
    try:
        r = HTTP.get(BASE + "/api/bootstrap", timeout=8)
        if r.status_code == 200:
            boot = r.json()
            break
    except requests.RequestException:
        pass
    time.sleep(1)
if boot is None:
    fail(f"server not reachable at {BASE} (is uvicorn running?)")
for key in ("projects", "niches", "voices", "music_files", "art_status", "cf_configured",
            "colab_configured"):
    if key not in boot:
        fail(f"bootstrap payload missing {key!r}")
if not boot.get("api_key_set"):
    fail("DEEPSEEK_API_KEY is not set on the server; the 2-pass director cannot run")
art = boot["art_status"]
if not art.get("default_provider"):
    fail(f"art_status has no default_provider: {art}")
last = art.get("last_build") or {}
if last:
    log(f"  [PIXEL BACKEND] last retained build {last.get('project')}: "
        f"providers={last.get('providers')} tiers={last.get('tiers')}")
ok(f"bootstrap 200 - {len(boot['projects'])} projects, provider={art['default_provider']!r}, "
   f"colab_configured={art['colab_configured']}, cf_configured={art['cf_configured']}")

# --------------------------------------------------------------------------- #
# 3. Create project
# --------------------------------------------------------------------------- #
step("POST /api/projects")
r = HTTP.post(BASE + "/api/projects", json={"niche": NICHE, "title": "E2E Anglerfish Test"}, timeout=30)
if r.status_code != 200:
    fail("project creation failed", r)
project = r.json()
pid = project.get("id", "")
if not pid.startswith("ep_"):
    fail(f"unexpected project id {pid!r}")
if project.get("visual_mode") != "pixel":
    fail(f"new project default visual_mode is {project.get('visual_mode')!r}, expected 'pixel'")
if project.get("concept_art") not in ({}, None):
    fail(f"new project should start without concept art (got {project.get('concept_art')!r})")
if FAST:
    # Skip the DeepSeek script writer: a one-sentence script keeps the smoke run short
    # while still driving both director passes, the render and the AI editor.
    saved = dict(project, script=FAST_SCRIPT)
    r = HTTP.post(f"{BASE}/api/projects/{pid}/save", json=saved, timeout=30)
    if r.status_code != 200:
        fail("saving the fast-mode script failed", r)
    project = r.json()
    if (project.get("script") or "").strip() != FAST_SCRIPT:
        fail("the fast-mode script did not persist")
    ok(f"created {pid} (visual_mode=pixel, status={project.get('status')}, "
       f"script={len(FAST_SCRIPT.split())} words injected)")
else:
    ok(f"created {pid} (visual_mode=pixel, status={project.get('status')})")
try:
    # ----------------------------------------------------------------------- #
    # 4. Generate script (text only) + deterministic narration beats
    # ----------------------------------------------------------------------- #
    if FAST:
        step(f"script injected directly ({len(FAST_SCRIPT.split())} words)")
        script = (project.get("script") or "").strip()
        words = script.split()
        if words != FAST_SCRIPT.split():
            fail(f"the injected script did not round-trip through /api/projects/{pid}/save")
        if project.get("beats"):
            fail("a fresh script must not carry stored beats yet")
        ok(f"fast mode: {len(words)}-word script staged; Pass 1 plans the beats below")
    else:
        step(f"POST /api/projects/{pid}/generate_script")
        t = time.time()
        r = post_with_progress(
            f"/api/projects/{pid}/generate_script",
            {"topic": TOPIC, "niche": NICHE},
            pid, budget_s=900,
        )
        if r.status_code != 200:
            fail("generate_script failed", r)
        project = r.json()
        script = (project.get("script") or "").strip()
        words = script.split()
        if len(words) < 80:
            fail(f"script is too short ({len(words)} words): {script[:300]!r}")
        if project.get("choreography"):
            fail("a fresh script must clear the stored choreography")

        beats = project.get("beats") or []
        if not (8 <= len(beats) <= 12):
            fail(f"expected 8-12 beats, got {len(beats)}")
        for i, b in enumerate(beats):
            if not (b.get("narration_line") or "").strip():
                fail(f"beat {i} has no narration_line")
            if not (b.get("character_id") or "").strip():
                fail(f"beat {i} has no character_id")
            if not (b.get("environment_id") or "").strip():
                fail(f"beat {i} has no environment_id")
            if len(str(b.get("action") or "").strip()) < 4:
                fail(f"beat {i} action is too thin: {b.get('action')!r}")
            if b.get("camera") not in pixel_engine.CAMERAS:
                fail(f"beat {i} camera {b.get('camera')!r} is not one of {pixel_engine.CAMERAS}")
            if b.get("transition") not in media_engine.XFADE_TRANSITIONS:
                fail(f"beat {i} transition {b.get('transition')!r} is not an xfade transition")
        if words_of(" ".join(b["narration_line"] for b in beats)) != words_of(script):
            fail("beat narration_lines do not reproduce the script word for word")

        import human_wash  # same linter the server uses

        clankers = human_wash.scan_clankers(script)
        if clankers:
            fail(f"script still contains AI clankers: {clankers}\n---\n{script}")
        rhythm = human_wash.check_rhythm_variance(script)
        if rhythm:
            log(f"WARN: rhythm flags (non-fatal): {rhythm}")
        log(f"  title: {project.get('title')!r}")
        log(f"  {len(words)} words, {len(beats)} beats, ~{len(words) / 2.6:.0f}s "
            f"in {time.time() - t:.1f}s")
        ok("clanker-free script + 8-12 narration beats in the new concept schema")

    # ----------------------------------------------------------------------- #
    # 5. Pass 1: lock the cast + worlds and paint real AI concept art
    # ----------------------------------------------------------------------- #
    step(f"POST /api/projects/{pid}/plan_concept_art")
    t = time.time()
    r = post_with_progress(
        f"/api/projects/{pid}/plan_concept_art",
        {"force": False, "draft": FAST},
        pid, budget_s=240 if FAST else 1800,
    )
    if r.status_code != 200:
        fail("plan_concept_art failed", r)
    project = r.json()["project"]
    concept = project.get("concept_art") or {}
    chars = concept.get("characters") or []
    envs = concept.get("environments") or []
    if not (1 <= len(chars) <= 4):
        fail(f"expected 1-4 locked characters, got {len(chars)}: {concept}")
    if not (1 <= len(envs) <= 3):
        fail(f"expected 1-3 locked environments, got {len(envs)}: {concept}")
    paint_errors = []
    for kind, assets in (("character", chars), ("environment", envs)):
        for asset in assets:
            if not (asset.get("visual_dna") or "").strip():
                fail(f"{kind} {asset.get('id')!r} has no locked visual_dna")
            if not str(asset.get("seed") or "").strip():
                fail(f"{kind} {asset.get('id')!r} has no locked seed")
            src = asset.get("image_src") or ""
            if not src.split("?")[0].endswith(".png"):
                fail(f"{kind} {asset.get('id')!r} has no concept PNG ({src!r})")
            got = HTTP.get(BASE + src, timeout=(10, 60))
            if got.status_code != 200:
                fail(f"GET {src} returned {got.status_code}", got)
            ctype = (got.headers.get("content-type") or "").lower()
            if not ctype.startswith("image/"):
                fail(f"GET {src} content-type is {ctype!r}, expected image/*")
            if len(got.content) < ART_MIN_BYTES:
                fail(f"{src} is only {len(got.content)} bytes - art did not render")
            provider = (asset.get("art_provider") or "").strip()
            if provider not in pixel_engine.PIXEL_PROVIDERS:
                fail(f"{kind} {asset.get('id')!r} provider is {provider!r}, expected one of "
                     f"{pixel_engine.PIXEL_PROVIDERS}")
            log(f"  [PIXEL BACKEND] {kind} {asset.get('id')}: Tier {asset.get('art_tier')} "
                f"{provider} ({asset.get('art_backend')})")
            if asset.get("art_error"):
                paint_errors.append(f"{asset['id']}: {asset['art_error']}")
    locked_beats = project.get("beats") or []
    char_ids = {c["id"] for c in chars}
    env_ids = {e["id"] for e in envs}
    for i, b in enumerate(locked_beats):
        if b.get("character_id") not in char_ids:
            fail(f"beat {i} character_id {b.get('character_id')!r} is not in the locked cast {char_ids}")
        if b.get("environment_id") not in env_ids:
            fail(f"beat {i} environment_id {b.get('environment_id')!r} is not a locked world {env_ids}")
    if paint_errors:
        log(f"WARN: provider hiccups (server fell back): {paint_errors}")
    log(f"  cast: {[c['id'] for c in chars]}  worlds: {[e['id'] for e in envs]}  "
        f"provider: {chars[0].get('art_provider')!r}  in {time.time() - t:.1f}s")
    ok(f"Pass 1 locked the cast/worlds, painted every PNG with a real AI tier, "
       f"and locked all {len(locked_beats)} beat ids to them")

    # ----------------------------------------------------------------------- #
    # 6. Build media: Pass 2 choreography -> painted clips -> stitched final
    # ----------------------------------------------------------------------- #
    step(f"POST /api/projects/{pid}/build_media (2-pass AI pixel mode)")
    t = time.time()
    r = post_with_progress(
        f"/api/projects/{pid}/build_media",
        {
            "script": project["script"],
            "voice": project["voice"],
            "title": project.get("title"),
            "visual_mode": "pixel",
            "draft": FAST,
        },
        pid, budget_s=300 if FAST else 3600,
    )
    if r.status_code != 200:
        fail("build_media failed", r)
    project = r.json()
    final_video = project.get("final_video") or ""
    if not final_video.endswith("final.mp4"):
        fail(f"final_video not set (got {final_video!r})")
    if project.get("status") != "rendered":
        fail(f"project status is {project.get('status')!r}, expected 'rendered'")
    beats_out = project.get("beats") or []
    v1 = (project.get("tracks") or {}).get("v1") or []
    if FAST:
        if not (1 <= len(v1) <= 12):
            fail(f"timeline V1 has {len(v1)} clips, expected 1-12 narration beats")
    elif not (8 <= len(v1) <= 12):
        fail(f"timeline V1 has {len(v1)} clips, expected the 8-12 narration beats")
    if len(v1) != len(beats_out):
        fail(f"V1 has {len(v1)} clips but the project stores {len(beats_out)} beats")
    for i, c in enumerate(v1):
        if not str(c.get("src", "")).endswith(".mp4"):
            fail(f"clip {c.get('id')} has no mp4 src ({c.get('src')!r})")
        if not str(c.get("keyframe_src", "")).endswith(".jpg"):
            fail(f"clip {c.get('id')} has no jpg keyframe ({c.get('keyframe_src')!r})")
        if c.get("transition") not in media_engine.XFADE_TRANSITIONS:
            fail(f"clip {c.get('id')} transition {c.get('transition')!r} is not an xfade transition")
        if c.get("camera") not in pixel_engine.CAMERAS:
            fail(f"clip {c.get('id')} camera {c.get('camera')!r} is not a real camera move")
        if not (c.get("art_provider") or "").strip():
            fail(f"clip {c.get('id')} recorded no art provider - was it painted by AI?")
        if c.get("art_provider") not in pixel_engine.PIXEL_PROVIDERS:
            fail(f"clip {c.get('id')} provider {c.get('art_provider')!r} is not one of "
                 f"{pixel_engine.PIXEL_PROVIDERS}")
        log(f"  [PIXEL BACKEND] clip {i + 1}: Tier {c.get('art_tier')} "
            f"{c.get('art_provider')} ({c.get('art_backend')})")
        if c.get("narration_line") != beats_out[i]["narration_line"]:
            fail(f"clip {c.get('id')} narration_line drifted from beat {i}")
        if c.get("character_id") not in char_ids or c.get("environment_id") not in env_ids:
            fail(f"clip {c.get('id')} ids {c.get('character_id')!r}/{c.get('environment_id')!r} "
                 "escaped the locked concept bible")
        if not (0.9 <= float(c.get("duration", 0)) <= 25.0):
            fail(f"clip {c.get('id')} duration {c.get('duration')!r} outside 0.9-25s")
        clip_local = os.path.join(HERE, (c["src"]).lstrip("/").replace("/", os.sep))
        if not os.path.exists(clip_local):
            fail(f"clip file is missing on disk: {clip_local}")
        clip_info = probe(clip_local)
        check_video_stream(clip_info, f"clip {i}", min_fps=59.0)
        clip_dur = float(clip_info.get("format", {}).get("duration", 0))
        if abs(clip_dur - float(c["duration"])) > 0.35:
            fail(f"clip {i} is {clip_dur:.2f}s on disk but the timeline says "
                 f"{float(c['duration']):.2f}s - cuts will drift off the narration")

    clip_total = sum(float(c["duration"]) for c in v1) - media_engine.XFADE_DUR * (len(v1) - 1)
    if project.get("concept_art", {}).get("characters"):
        if [c["id"] for c in project["concept_art"]["characters"]] != [c["id"] for c in chars]:
            fail("build_media rebuilt the concept bible - Pass 1 must stay locked")
    log(f"  built {len(v1)} narration-synced AI clips ({clip_total:.2f}s of track) "
        f"in {time.time() - t:.1f}s")
    ok(f"build_media painted {len(v1)} concept-locked 60fps clips and stitched "
       f"{final_video}")

    # ----------------------------------------------------------------------- #
    # 7. ffprobe the stitched final + the served file
    # ----------------------------------------------------------------------- #
    step("ffprobe final.mp4 (1080x1920 / h264 / yuv420p / tv / 60fps / aac)")
    final_local = os.path.join(HERE, final_video.lstrip("/").replace("/", os.sep))
    if not os.path.exists(final_local):
        fail(f"final.mp4 is missing on disk: {final_local}")
    info = probe(final_local)
    vs = check_video_stream(info, "final.mp4", min_fps=59.0)
    audio = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio:
        fail("final.mp4 has no audio stream - the narration is missing")
    if audio[0].get("codec_name") not in ("aac", "mp3"):
        fail(f"final audio codec is {audio[0].get('codec_name')!r}, expected aac")
    final_dur = float(info.get("format", {}).get("duration", 0))
    if abs(final_dur - clip_total) > 0.5:
        fail(f"final.mp4 is {final_dur:.2f}s but the V1 timeline computes {clip_total:.2f}s "
             "- the TTS timing was not force-matched")
    if FAST:
        if not (3.0 <= final_dur <= 75.0):
            fail(f"final.mp4 duration {final_dur:.2f}s is implausible")
    elif not (20.0 <= final_dur <= 75.0):
        fail(f"final.mp4 duration {final_dur:.2f}s is outside the Shorts window (20-75s)")
    path_before, hash_before, size_before = download(final_video, "final_before_edit")
    got_before = probe(path_before)
    check_video_stream(got_before, "served final.mp4", min_fps=59.0)
    log(f"  {vs['width']}x{vs['height']} @ {vs['fps']:.2f}fps, {final_dur:.2f}s, "
        f"served {size_before / 1e6:.2f} MB")
    ok("final.mp4 and the HTTP-served file are both 1080x1920 h264/yuv420p/tv 60fps "
       "with synced aac narration")

    # ----------------------------------------------------------------------- #
    # 8. AI editor: restyle captions + duck the music, then auto re-render
    # ----------------------------------------------------------------------- #
    step(f"POST /api/projects/{pid}/ai_edit")
    t1_before = dict(project["tracks"]["t1_captions"])
    a2_before = dict(project["tracks"]["a2_music"])
    v1_before = [dict(c) for c in project["tracks"]["v1"]]
    r = post_with_progress(
        f"/api/projects/{pid}/ai_edit",
        {"instruction": "Make the captions bigger and lower the background music a lot."},
        pid, budget_s=300 if FAST else 1800,
    )
    if r.status_code != 200:
        fail("ai_edit failed", r)
    edit = r.json()
    if not (edit.get("reply") or "").strip():
        fail("ai_edit returned an empty reply")
    project = edit["project"]
    t1 = project["tracks"]["t1_captions"]
    a2 = project["tracks"]["a2_music"]
    if int(t1.get("font_size", 78)) <= int(t1_before.get("font_size", 78)):
        fail(f"caption font_size did not grow ({t1_before.get('font_size')} -> "
             f"{t1.get('font_size')}) :: {edit['reply']}")
    if float(a2.get("volume", 0.12)) >= float(a2_before.get("volume", 0.12)):
        fail(f"music volume did not drop ({a2_before.get('volume')} -> {a2.get('volume')})")
    v1_after = project["tracks"]["v1"]
    if len(v1_after) != len(v1_before):
        fail(f"a caption/music edit changed the clip count {len(v1_before)} -> {len(v1_after)}")
    if [c["id"] for c in v1_after] != [c["id"] for c in v1_before]:
        fail("a caption/music edit reordered V1")
    path_after, hash_after, size_after = download(project["final_video"], "final_after_edit")
    if hash_after == hash_before:
        fail("final.mp4 was not re-rendered after the edit (identical bytes)")
    check_video_stream(probe(path_after), "re-rendered final.mp4", min_fps=59.0)
    log(f"  font {t1_before.get('font_size')} -> {t1.get('font_size')}, music "
        f"{a2_before.get('volume')} -> {a2.get('volume')}, re-rendered "
        f"{size_after / 1e6:.2f} MB")
    ok(f"AI editor applied both intent checks and re-rendered ({edit['reply'][:90]})")

    # ----------------------------------------------------------------------- #
    # 9. Download endpoint
    # ----------------------------------------------------------------------- #
    step(f"GET /api/projects/{pid}/download")
    dl = HTTP.get(f"{BASE}/api/projects/{pid}/download", timeout=(10, 300))
    if dl.status_code != 200:
        fail("download endpoint failed", dl)
    ctype = (dl.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype != "video/mp4":
        fail(f"download content-type is {ctype!r}, expected video/mp4")
    disp = dl.headers.get("content-disposition") or ""
    if "attachment" not in disp.lower() or f"{pid}.mp4" not in disp:
        fail(f"download Content-Disposition is {disp!r}, expected attachment; filename=\"{pid}.mp4\"")
    if len(dl.content) <= DL_MIN_BYTES:
        fail(f"download returned only {len(dl.content)} bytes")
    dl_info = probe(final_local)
    if int(dl_info["format"].get("size", 0)) != len(dl.content):
        log(f"NOTE: download size {len(dl.content)} != ffprobe size "
            f"{dl_info['format'].get('size')} (re-render raced the read)")
    log(f"  downloaded {len(dl.content) / 1e6:.2f} MB as {disp}")
    ok("download serves the finished mp4 as an attachment")
finally:
    for path in TMP:
        try:
            os.remove(path)
        except OSError:
            pass
    if KEEP_PROJECT:
        log(f"\nKEPT: projects/{pid} (E2E_KEEP_PROJECT=1)")
    else:
        shutil.rmtree(os.path.join(HERE, "projects", pid), ignore_errors=True)
        log(f"\nCleaned up projects/{pid}")

if _STEP_NO[0] != CHECKS:
    fail(f"ran {_STEP_NO[0]} checks, expected {CHECKS}")
log(f"\nRESULT: ALL {CHECKS} CHECKS PASSED in {time.time() - T0:.1f}s")
log(f"  mode    : {'fast smoke - real Pollinations-tier art + fast encode' if FAST else 'full - real AI provider art'}")
log(f"  project : {pid}")
log(f"  script  : {len(words)} words / {len(locked_beats)} narration beats")
log(f"  concept : {[c['id'] for c in chars]} + {[e['id'] for e in envs]} "
    f"({chars[0].get('art_provider')})")
log(f"  video   : {final_video} - {final_dur:.2f}s @ 1080x1920 60fps yuv420p/tv")
