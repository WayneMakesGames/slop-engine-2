"""AI-only pixel-art factory (Dead Cells / Octopath Traveler look).

There is deliberately ZERO procedural drawing in this module: no Pillow
``draw.rectangle`` / ``draw.polygon`` characters, no scene painter, no local draft
renderer, and no stock/photo scraping. Every deliverable frame is produced by one
of four real image-model tiers:

    Tier 0  Optional Colab GPU (SDXL + pixel-art-xl LoRA) via a Gradio share URL.
    Tier 1  Pixel-art-trained Hugging Face Space via ``gradio_client`` (25 s cap).
    Tier 2  Cloudflare Workers AI ``flux-1-schnell`` (needs CF_ACCOUNT_ID/CF_API_TOKEN).
    Tier 3  Keyless Pollinations flux REST endpoint (zero-key backup).

If every available tier fails the call returns a readable error; it never silently
falls back to code-drawn shapes. The winning tier is logged on every scene as
``[PIXEL BACKEND] Tier N OK (...)``.

Art post-process:
    native provider output -> LANCZOS resize to 432x768 (128x128 for isolated
    sprites, letterboxed on a 432x768 card) -> adaptive 64-colour MEDIANCUT quantize
    with dithering OFF (no Floyd-Steinberg speckles) -> NEAREST upscale to 1080x1920.
"""

import base64
import io
import json
import os
import re
import subprocess
import threading
import time
from urllib.parse import quote

import requests
from dotenv import load_dotenv
from PIL import Image

OUT_W = 1080
OUT_H = 1920
OUT_FPS = 60

# Double the old 216x384 logical grid: 432x768 keeps twice the facial/clothing detail
# while still reading as a hand-pixeled game frame at 1080x1920.
ART_GRID_W = 432
ART_GRID_H = 768
ART_UPSCALE = OUT_W / ART_GRID_W  # 2.5x nearest-neighbour to the deliverable
ART_SCALE = ART_UPSCALE           # backwards-compatible name used by tests
ART_COLORS = 64
SPRITE_SIZE = 128

# The one art direction every provider prompt carries. Hand-pixeled realism, not chibi.
ART_STYLE = (
    "high-detail 32-bit pixel art, Dead Cells and Octopath Traveler style, realistic "
    "human anatomy and expressive faces, detailed clothing folds, dramatic chiaroscuro "
    "rim lighting, rich hue-shifted shading, NOT minecraft, NOT voxel, NOT blocky, "
    "NOT chibi, no text"
)
STYLE_SUFFIX = f"{ART_STYLE}, vertical 9:16 composition, no letters, no watermark, no UI"
SPRITE_SUFFIX = (f"{ART_STYLE}, full-body character reference, entire figure from head to toe, "
                 "standing and facing the camera, centered, plain dark backdrop, "
                 "no letters, no watermark, no UI")
NEGATIVE_PROMPT = (
    "blurry, photorealistic, 3d render, low detail, smooth gradient, text, letters, "
    "watermark, ui, minecraft, voxel, blocky, chibi, deformed anatomy"
)

# Kept for legacy project metadata only. Nothing is painted with a fixed palette any
# more: AI frames get a 64-colour adaptive palette computed per image.
BUBBLEGUM_16 = [
    "#16171a", "#7f0622", "#d62411", "#ff8426",
    "#ffd100", "#fafdff", "#ff80a4", "#ff2674",
    "#94216a", "#430067", "#234975", "#68aed4",
    "#bfff3c", "#10d275", "#007899", "#002859",
]

_BG_RGB = [
    (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))
    for h in BUBBLEGUM_16
]

BUBBLEGUM_PALETTE = {
    "name": "Bubblegum 16",
    "colors": list(BUBBLEGUM_16),
    "outline": "#16171a",
    "sky_top": "#002859",
    "sky_bot": "#430067",
    "ground_top": "#234975",
    "ground_bot": "#002859",
    "midground": "#430067",
    "highlight": "#fafdff",
    "shadow": "#16171a",
    "accent1": "#ff2674",
    "accent2": "#ffd100",
    "accent3": "#68aed4",
    "accent4": "#10d275",
    "skin": "#ff80a4",
    "light": "#fafdff",
    "danger": "#d62411",
}

PALETTES = {"Bubblegum 16": dict(BUBBLEGUM_PALETTE)}


def snap_hex_to_bubblegum(hex_str: str, default: str = "#68aed4") -> str:
    """Legacy helper: snaps a stored project hex onto Bubblegum 16 metadata."""
    if not isinstance(hex_str, str):
        return default
    h = hex_str.strip().lower()
    if h in BUBBLEGUM_16:
        return h
    raw = h.lstrip("#")
    if len(raw) == 3:
        raw = "".join(c * 2 for c in raw)
    if len(raw) != 6:
        return default
    try:
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except ValueError:
        return default
    best_idx = 0
    best_dist = 10**9
    for idx, (pr, pg, pb) in enumerate(_BG_RGB):
        d = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if d < best_dist:
            best_dist = d
            best_idx = idx
    return BUBBLEGUM_16[best_idx]


def hex_to_rgba(hex_str: str, default_hex: str = "#68aed4") -> tuple[int, int, int, int]:
    snapped = snap_hex_to_bubblegum(hex_str, default=default_hex)
    return (int(snapped[1:3], 16), int(snapped[3:5], 16), int(snapped[5:7], 16), 255)


def resolve_palette(palette_spec: dict | str | None = None) -> dict:
    """Legacy project palette metadata (no painter consumes it any more)."""
    pal = dict(BUBBLEGUM_PALETTE)
    if isinstance(palette_spec, dict):
        for k in ("sky_top", "sky_bot", "ground_top", "ground_bot", "midground",
                  "accent1", "accent2", "accent3", "accent4", "skin"):
            if k in palette_spec and isinstance(palette_spec[k], str):
                pal[k] = snap_hex_to_bubblegum(palette_spec[k], pal[k])
    pal["name"] = "Bubblegum 16"
    pal["colors"] = list(BUBBLEGUM_16)
    pal["outline"] = "#16171a"
    pal["highlight"] = "#fafdff"
    pal["shadow"] = "#16171a"
    return pal


# --------------------------------------------------------------------------- #
# Provider configuration
# --------------------------------------------------------------------------- #
CAMERAS = ("zoom_in", "zoom_out", "pan_left", "micro_shake")
CAMERA_LABELS = {
    "zoom_in": "Slow push-in (1.04x)",
    "zoom_out": "Slow pull-out (1.04x)",
    "pan_left": "Slow pan left (1.04x)",
    "micro_shake": "2px micro-tremor (0.2s max)",
}
# Legacy aliases are still accepted from older projects, but new beats only use CAMERAS.
CAMERA_ALIASES = {"shake": "micro_shake", "pop": "zoom_in"}

CF_MODEL = "@cf/black-forest-labs/flux-1-schnell"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/" + CF_MODEL
CF_STEPS = 6  # 6 steps is enough at this grid and gives cleaner anatomy than 4.

# Tier 1 order. The originally requested ids are tried first; both are currently
# private (HTTP 401/RUNTIME_ERROR), so the live pixel-art Spaces follow and the
# originals stay as last-resort entries. Override with PIXEL_ART_HF_SPACES=a,b,c.
DEFAULT_SPACES = (
    "Retro-Diffusion/rd-flow-64",
    "nerijs/pixel-art-xl",
    "primerz/pixel-art",
    "Meltedmindz/nerijs-pixel-art-xl",
    "MrKetchupp/nerijs-pixel-art-xl",
)
PIXEL_PROVIDERS = ("colab", "hf-space", "cloudflare", "pollinations")

HTTP_READ_TIMEOUT = float(os.getenv("PIXEL_ART_HTTP_TIMEOUT", "120"))
GRADIO_TIMEOUT = float(os.getenv("PIXEL_ART_GRADIO_TIMEOUT", "25"))
TIER0_COOLDOWN = float(os.getenv("PIXEL_ART_TIER0_COOLDOWN", "300"))
TIER1_COOLDOWN = float(os.getenv("PIXEL_ART_TIER1_COOLDOWN", "300"))
HF_STEPS = int(os.getenv("PIXEL_ART_HF_STEPS", "20"))
# Pollinations' anonymous tier allows ~1 image / 45 s / IP. Serialise Tier 3 and
# honour the provider's "Retry after Ns" so concurrent beats never burn the quota.
POLL_INTERVAL = float(os.getenv("PIXEL_ART_POLL_INTERVAL", "45"))

_TIER0_LOCK = threading.Lock()
_TIER0_DOWN_UNTIL = 0.0
_TIER0_LAST_ERROR = ""
_TIER1_LOCK = threading.Lock()
_TIER1_SPACE = ""
_TIER1_DOWN_UNTIL = 0.0
_TIER1_LAST_ERROR = ""
_POLL_LOCK = threading.Lock()
_POLL_NEXT = 0.0


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "")
    if not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _hf_spaces() -> tuple[str, ...]:
    raw = os.getenv("PIXEL_ART_HF_SPACES", "").strip()
    if raw:
        return tuple(s.strip() for s in raw.split(",") if s.strip())
    return DEFAULT_SPACES


def _tier1_enabled() -> bool:
    return not (_env_flag("PIXEL_ART_DISABLE_HF") or _env_flag("PIXEL_ART_DISABLE_RETRO"))


def _cf_credentials() -> tuple[str, str]:
    load_dotenv(override=True)
    return (os.getenv("CF_ACCOUNT_ID", "").strip(),
            os.getenv("CF_API_TOKEN", "").strip())


def _colab_url() -> str:
    """Optional Tier 0 Gradio share URL (Colab SDXL + pixel-art-xl LoRA)."""
    load_dotenv(override=True)
    return os.getenv("COLAB_PIXEL_URL", "").strip()


def last_build_backend(base_dir: str = ".") -> dict:
    """Which real art backend painted the newest retained rendered build."""
    root = os.path.join(base_dir, "projects")
    best = None
    try:
        entries = os.listdir(root)
    except OSError:
        return {}
    for entry in entries:
        path = os.path.join(root, entry, "project.json")
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not data.get("final_video"):
            continue
        key = str(data.get("updated_at") or "")
        if best is None or key > best[0]:
            best = (key, entry, data)
    if best is None:
        return {}
    _, pid, data = best
    providers: set[str] = set()
    tiers: set[int] = set()
    for clip in (data.get("tracks") or {}).get("v1", []):
        if clip.get("art_provider"):
            providers.add(str(clip["art_provider"]))
        tier = clip.get("art_tier")
        if tier is not None and str(tier).strip() != "":
            try:
                tiers.add(int(tier))
            except (TypeError, ValueError):
                pass
    concept = data.get("concept_art") or {}
    for asset in (concept.get("characters") or []) + (concept.get("environments") or []):
        if asset.get("art_provider"):
            providers.add(str(asset["art_provider"]))
        tier = asset.get("art_tier")
        if tier is not None and str(tier).strip() != "":
            try:
                tiers.add(int(tier))
            except (TypeError, ValueError):
                pass
    return {
        "project": pid,
        "updated_at": best[0],
        "providers": sorted(providers),
        "tiers": sorted(tiers),
    }


def art_provider_status() -> dict:
    """What the Settings modal / bootstrap should report about the art stack."""
    load_dotenv(override=True)
    account, token = _cf_credentials()
    cf_ready = bool(account and token)
    colab_ready = bool(_colab_url())
    tier1 = _tier1_enabled()
    with _TIER0_LOCK:
        tier0_suspended = time.time() < _TIER0_DOWN_UNTIL
        tier0_error = _TIER0_LAST_ERROR
    with _TIER1_LOCK:
        tier1_suspended = time.time() < _TIER1_DOWN_UNTIL
        last_error = _TIER1_LAST_ERROR
    if colab_ready and not tier0_suspended:
        default_provider = "colab"
    elif cf_ready:
        default_provider = "cloudflare"
    elif tier1 and not tier1_suspended:
        default_provider = "hf-space"
    else:
        default_provider = "pollinations"
    return {
        "colab_configured": colab_ready,
        "tier0_configured": colab_ready,
        "tier0_suspended": tier0_suspended,
        "tier0_last_error": tier0_error,
        "cf_configured": cf_ready,
        "gradio_fallback": tier1,
        "tier1_enabled": tier1,
        "tier1_suspended": tier1_suspended,
        "tier1_last_error": last_error,
        "tier2_configured": cf_ready,
        "tier3_keyless": True,
        "default_provider": default_provider,
        "fallback_provider": "pollinations",
        "palette": f"adaptive {ART_COLORS} (Dead Cells / Octopath style, no dither)",
        "pixel_grid": f"{ART_GRID_W}x{ART_GRID_H}",
        "sprite_grid": f"{SPRITE_SIZE}x{SPRITE_SIZE}",
        "art_style": ART_STYLE,
        "cameras": list(CAMERAS),
        "tiers": [
            {"tier": 0, "provider": "colab", "configured": colab_ready,
             "model": "SDXL + pixel-art-xl LoRA", "timeout_s": GRADIO_TIMEOUT},
            {"tier": 1, "provider": "hf-space", "spaces": list(_hf_spaces()),
             "timeout_s": GRADIO_TIMEOUT},
            {"tier": 2, "provider": "cloudflare", "model": CF_MODEL, "steps": CF_STEPS,
             "configured": cf_ready},
            {"tier": 3, "provider": "pollinations", "model": "flux",
             "size": "540x960", "keyless": True},
        ],
        "last_build": last_build_backend(),
    }


# --------------------------------------------------------------------------- #
# Pixel-grid post-process
# --------------------------------------------------------------------------- #
def _fit_vertical(img: Image.Image, width: int, height: int, crop_bottom: int = 0) -> Image.Image:
    """Centre-crop to 9:16 (optionally dropping a provider watermark strip) and resize."""
    img = img.convert("RGB")
    if crop_bottom > 0 and img.height > crop_bottom * 2:
        img = img.crop((0, 0, img.width, img.height - crop_bottom))
    target = width / float(height)
    w, h = img.size
    if w / float(h) > target:
        new_w = max(1, int(round(h * target)))
        left = (w - new_w) // 2
        img = img.crop((left, 0, left + new_w, h))
    else:
        new_h = max(1, int(round(w / target)))
        top = (h - new_h) // 2
        img = img.crop((0, top, w, top + new_h))
    return img.resize((width, height), Image.Resampling.LANCZOS)


def _quantize_no_dither(img: Image.Image, colors: int = ART_COLORS) -> Image.Image:
    return img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT,
                        dither=Image.Dither.NONE).convert("RGB")


def _pixel_grid(img: Image.Image, crop_bottom: int = 0, sprite: bool = False) -> Image.Image:
    """Force model output onto the 432x768 / 128x128 no-dither art lattice.

    Scenes: native crop -> ONE LANCZOS pass to 432x768 -> adaptive 64-colour
    MEDIANCUT with dithering OFF -> NEAREST 2.5x to 1080x1920. No 1080p
    intermediate, so provider detail is resampled exactly once.

    Sprites: native square crop -> LANCZOS 128x128 -> same no-dither quantize ->
    centred on a flat 432x768 card using the sprite's dominant colour (so no extra
    colour is introduced) -> NEAREST 2.5x, so the character card shares the same
    lattice as the scenes.
    """
    img = img.convert("RGB")
    if crop_bottom > 0 and img.height > crop_bottom * 2:
        img = img.crop((0, 0, img.width, img.height - crop_bottom))
    if sprite:
        # Fit the WHOLE provider frame into the 128x128 sprite cell (LANCZOS) and
        # letterbox with a flat dark field. Centre-cropping a vertical generation
        # would cut the head/feet off a full-body character reference.
        small = Image.new("RGB", (SPRITE_SIZE, SPRITE_SIZE), (18, 20, 28))
        fitted = img.copy()
        fitted.thumbnail((SPRITE_SIZE, SPRITE_SIZE), Image.Resampling.LANCZOS)
        small.paste(fitted, ((SPRITE_SIZE - fitted.width) // 2,
                             (SPRITE_SIZE - fitted.height) // 2))
        small = _quantize_no_dither(small)
        counts = small.getcolors(maxcolors=1 << 20) or []
        backdrop = max(counts, key=lambda c: c[0])[1] if counts else (18, 20, 28)
        canvas = Image.new("RGB", (ART_GRID_W, ART_GRID_H), backdrop)
        card = small.resize((ART_GRID_W, ART_GRID_W), Image.Resampling.NEAREST)
        canvas.paste(card, (0, (ART_GRID_H - ART_GRID_W) // 2))
        small = canvas
    else:
        small = _fit_vertical(img, ART_GRID_W, ART_GRID_H)
        small = _quantize_no_dither(small)
    return small.resize((OUT_W, OUT_H), Image.Resampling.NEAREST)



def _image_from_response(res: requests.Response) -> Image.Image:
    """Cloudflare returns {"result":{"image": "<base64>"}}; be liberal about variants."""
    ctype = (res.headers.get("content-type") or "").lower()
    if ctype.startswith("image/"):
        img = Image.open(io.BytesIO(res.content))
        img.load()
        return img.convert("RGB")
    data = res.json()
    if isinstance(data, dict) and data.get("success") is False:
        raise RuntimeError(json.dumps(data.get("errors") or data)[:300])
    payload = data.get("result", data) if isinstance(data, dict) else data
    if isinstance(payload, dict):
        payload = payload.get("image") or payload.get("images") or ""
    if isinstance(payload, list):
        payload = payload[0] if payload else ""
    if isinstance(payload, dict):
        payload = payload.get("image", "")
    if isinstance(payload, (bytes, bytearray)):
        img = Image.open(io.BytesIO(bytes(payload)))
        img.load()
        return img.convert("RGB")
    if isinstance(payload, str) and payload.strip():
        raw = payload.split(",", 1)[-1] if payload.startswith("data:") else payload
        img = Image.open(io.BytesIO(base64.b64decode(raw)))
        img.load()
        return img.convert("RGB")
    raise RuntimeError("provider returned no image bytes")


def _tier1_ready() -> tuple[bool, str]:
    with _TIER1_LOCK:
        return time.time() >= _TIER1_DOWN_UNTIL, _TIER1_LAST_ERROR


def _tier0_ready() -> tuple[bool, str]:
    with _TIER0_LOCK:
        return time.time() >= _TIER0_DOWN_UNTIL, _TIER0_LAST_ERROR


def _tier0_ok():
    global _TIER0_DOWN_UNTIL, _TIER0_LAST_ERROR
    with _TIER0_LOCK:
        _TIER0_DOWN_UNTIL = 0.0
        _TIER0_LAST_ERROR = ""


def _tier0_fail(err: str):
    global _TIER0_DOWN_UNTIL, _TIER0_LAST_ERROR
    with _TIER0_LOCK:
        _TIER0_DOWN_UNTIL = time.time() + TIER0_COOLDOWN
        _TIER0_LAST_ERROR = str(err)[:300]


def _tier1_ok(space: str):
    global _TIER1_SPACE, _TIER1_DOWN_UNTIL, _TIER1_LAST_ERROR
    with _TIER1_LOCK:
        _TIER1_SPACE = space
        _TIER1_DOWN_UNTIL = 0.0
        _TIER1_LAST_ERROR = ""


def _tier1_fail(err: str):
    global _TIER1_DOWN_UNTIL, _TIER1_LAST_ERROR
    with _TIER1_LOCK:
        _TIER1_DOWN_UNTIL = time.time() + TIER1_COOLDOWN
        _TIER1_LAST_ERROR = str(err)[:300]


def _cloudflare_image(prompt: str, seed: int, width: int, height: int,
                      account: str, token: str) -> Image.Image:
    res = requests.post(
        CF_URL.format(account=account),
        headers={"Authorization": f"Bearer {token}"},
        json={
            "prompt": f"{prompt}. {STYLE_SUFFIX}",
            "seed": int(seed),
            "steps": CF_STEPS,
            "width": int(width),
            "height": int(height),
        },
        timeout=(10, HTTP_READ_TIMEOUT),
    )
    if res.status_code != 200:
        raise RuntimeError(f"HTTP {res.status_code}: {(res.text or '')[:240]}")
    return _image_from_response(res)


def _pollinations_image(prompt: str, seed: int, width: int, height: int) -> Image.Image:
    """Zero-key tier: Pollinations flux at 540x960, nologo=true.

    The anonymous tier is limited to about one image every 45 seconds per IP, so
    requests are serialised globally and the provider's retry hint is honoured.
    """
    text = f"{prompt}, {STYLE_SUFFIX}"
    url = (f"https://image.pollinations.ai/prompt/{quote(text, safe='')}"
           f"?model=flux&width={int(width)}&height={int(height)}"
           f"&seed={int(seed)}&nologo=true")
    attempts = 3
    last_error = "unknown error"
    for attempt in range(attempts):
        global _POLL_NEXT
        # Hold the lock across the actual request: releasing it before the HTTP call
        # lets the 3 concurrent beat workers race into the same 45 s anonymous slot.
        with _POLL_LOCK:
            wait = _POLL_NEXT - time.time()
            if wait > 0:
                time.sleep(wait)
            try:
                res = requests.get(
                    url,
                    timeout=(15, min(HTTP_READ_TIMEOUT,
                                     float(os.getenv("PIXEL_ART_POLL_TIMEOUT", "60")))),
                )
            except requests.RequestException as e:
                res = None
                last_error = f"request failed: {e}"
                print(f"[PIXEL BACKEND] Tier 3 request failed ({e}); "
                      f"retrying after {POLL_INTERVAL:.0f}s", flush=True)
                _POLL_NEXT = time.time() + POLL_INTERVAL
            else:
                # The anonymous quota is measured from the COMPLETED request. Reserve
                # the next slot from now, not from when the request started, or a slow
                # render can re-enter before the provider's 45 s window has elapsed.
                _POLL_NEXT = max(_POLL_NEXT, time.time() + POLL_INTERVAL)
                if res.status_code != 200:
                    body = res.text or ""
                    last_error = f"HTTP {res.status_code}: {body[:200]}"
                    match = re.search(r"retry after\s*(\d+)\s*s", body, re.IGNORECASE)
                    retry_s = int(match.group(1)) if match else 10 * (attempt + 1)
                    if res.status_code in (402, 429):
                        # Pollinations' "Retry after 1s" hint is misleading for
                        # FREE_LIMIT: the anonymous window is one image / 45 s / IP.
                        retry_s = max(retry_s, int(round(POLL_INTERVAL)))
                    print(f"[PIXEL BACKEND] Tier 3 rate-limited (HTTP {res.status_code}); "
                          f"retrying in {retry_s}s", flush=True)
                    _POLL_NEXT = max(_POLL_NEXT, time.time() + retry_s + 2)
        if res is None:
            continue
        if res.status_code == 200:
            ctype = (res.headers.get("content-type") or "").lower()
            if not ctype.startswith("image/"):
                last_error = f"non-image response ({ctype or 'unknown'}): {(res.text or '')[:200]}"
            else:
                try:
                    img = Image.open(io.BytesIO(res.content))
                    img.load()
                except Exception as e:
                    last_error = f"undecodable image bytes: {e!r}"
                else:
                    return img.convert("RGB")
        # The next loop iteration waits on _POLL_NEXT; no extra fixed sleep.
    raise RuntimeError(last_error)




def _gradio_client(space: str):
    from gradio_client import Client

    try:
        return Client(space, verbose=False, httpx_kwargs={"timeout": GRADIO_TIMEOUT})
    except TypeError:  # older gradio_client has no httpx_kwargs
        return Client(space, verbose=False)


def _gradio_image_from_result(result) -> Image.Image:
    items = result if isinstance(result, (list, tuple)) else [result]
    for item in items:
        if isinstance(item, Image.Image):
            return item.convert("RGB")
        path = None
        if isinstance(item, dict):
            path = item.get("path") or item.get("url") or item.get("name")
        elif isinstance(item, (str, os.PathLike)):
            path = str(item)
        if not path:
            continue
        if str(path).startswith(("http://", "https://")):
            res = requests.get(str(path), timeout=(10, GRADIO_TIMEOUT))
            res.raise_for_status()
            img = Image.open(io.BytesIO(res.content))
        elif os.path.exists(str(path)):
            img = Image.open(str(path))
        else:
            continue
        img.load()
        return img.convert("RGB")
    raise RuntimeError(f"Space returned no readable image: {str(result)[:200]}")


def _gradio_kwargs(spec: dict, prompt: str, seed: int, width: int, height: int,
                   sprite: bool = False) -> dict | None:
    """Map a Space's introspected parameters onto a safe prompt/seed call.

    Returns None when an endpoint needs a required input we cannot supply, so we
    skip it instead of sending a guessed payload.
    """
    suffix = SPRITE_SUFFIX if sprite else STYLE_SUFFIX
    ratio = "1:1" if sprite else "9:16"
    kwargs: dict = {}
    has_prompt = False
    for p in spec.get("parameters") or []:
        name = str(p.get("parameter_name") or "").strip()
        if not name:
            return None
        low = name.lower()
        ptype = str((p.get("python_type") or {}).get("type") or "")
        optional = bool(p.get("parameter_has_default"))
        if low == "use_negative_prompt":
            kwargs[name] = True
        elif "negative" in low:
            kwargs[name] = NEGATIVE_PROMPT
        elif "prompt" in low:
            kwargs[name] = f"{prompt}, {suffix}"
            has_prompt = True
        elif low == "randomize_seed":
            kwargs[name] = False
        elif low in ("seed", "random_seed"):
            kwargs[name] = int(seed)
        elif low == "width":
            kwargs[name] = int(width)
        elif low == "height":
            kwargs[name] = int(height)
        elif low == "aspect_ratio" and (ratio in ptype or not ptype):
            kwargs[name] = ratio
        elif low in ("steps", "num_inference_steps"):
            kwargs[name] = int(HF_STEPS)
        elif low in ("cfg_scale", "guidance_scale"):
            kwargs[name] = 5.0
        elif low == "style":
            kwargs[name] = "Pixel Art"
        elif not optional:
            return None
    return kwargs if has_prompt else None


def _colab_image(prompt: str, seed: int, is_sprite: bool = False) -> tuple[Image.Image, str]:
    """Tier 0: optional Colab GPU endpoint (SDXL + pixel-art-xl LoRA).

    The Colab notebook exposes ``gen(prompt, seed, w, h)`` through
    ``gr.Interface`` and launches with ``share=True``. We call its positional
    signature exactly as documented: ``predict(prompt, seed, 768, 1344)``. A dead share
    link is suspended for ``PIXEL_ART_TIER0_COOLDOWN`` seconds so it cannot stall
    every frame in the waterfall.
    """
    url = _colab_url()
    if not url:
        raise RuntimeError("COLAB_PIXEL_URL not set in .env")
    ready, last_error = _tier0_ready()
    if not ready:
        raise RuntimeError(f"Tier 0 cooling down ({last_error or 'recent failure'})")
    suffix = SPRITE_SUFFIX if is_sprite else STYLE_SUFFIX
    try:
        client = _gradio_client(url)
        try:
            result = client.predict(f"{prompt}, {suffix}", int(seed), 768, 1344)
        except TypeError:
            # Older Gradio clients require the endpoint name explicitly.
            result = client.predict(f"{prompt}, {suffix}", int(seed), 768, 1344,
                                    api_name="/predict")
        img = _gradio_image_from_result(result)
    except Exception as e:
        detail = f"Colab endpoint failed: {str(e)[:240]}"
        _tier0_fail(detail)
        raise RuntimeError(detail) from e
    _tier0_ok()
    return img, "colab gradio SDXL + pixel-art-xl LoRA"


def _gradio_image(prompt: str, seed: int, width: int, height: int,
                  sprite: bool = False) -> tuple[Image.Image, str]:
    """Tier 1: a pixel-art-trained Hugging Face Space, hard-bounded by GRADIO_TIMEOUT.

    The first working Space is cached; after a full failure Tier 1 is suspended for
    ``PIXEL_ART_TIER1_COOLDOWN`` seconds so a sleeping GPU cannot stall every scene.
    """
    if not _tier1_enabled():
        raise RuntimeError("Tier 1 disabled by PIXEL_ART_DISABLE_HF/PIXEL_ART_DISABLE_RETRO")
    ready, last_error = _tier1_ready()
    if not ready:
        raise RuntimeError(f"Tier 1 cooling down ({last_error or 'recent failure'})")
    with _TIER1_LOCK:
        cached = _TIER1_SPACE
    spaces = []
    for space in ([cached] if cached else []) + list(_hf_spaces()):
        if space and space not in spaces:
            spaces.append(space)
    deadline = time.time() + GRADIO_TIMEOUT
    errors: list[str] = []
    for space in spaces:
        if time.time() >= deadline:
            errors.append(f"{space}: Tier 1 {GRADIO_TIMEOUT:.0f}s budget exhausted")
            break
        try:
            client = _gradio_client(space)
            api = client.view_api(return_format="dict", print_info=False) or {}
        except Exception as e:
            errors.append(f"{space}: unreachable ({str(e)[:160]})")
            continue
        for name, spec in (api.get("named_endpoints") or {}).items():
            kwargs = _gradio_kwargs(spec, prompt, seed, width, height, sprite=sprite)
            if kwargs is None:
                continue
            if time.time() >= deadline:
                errors.append(f"{space} {name}: no time left in the {GRADIO_TIMEOUT:.0f}s budget")
                break
            try:
                result = client.predict(api_name=name, **kwargs)
                img = _gradio_image_from_result(result)
            except Exception as e:
                errors.append(f"{space} {name}: {str(e)[:200]}")
                continue
            _tier1_ok(space)
            return img, space
    detail = " | ".join(errors) or "no usable pixel-art endpoint"
    _tier1_fail(detail)
    raise RuntimeError(detail)



def generate_pixel_art(prompt: str, seed: int, out_png: str,
                       is_sprite: bool = False,
                       prefer_tier: int | None = None) -> dict:
    """Paint one 1080x1920 Dead Cells-style frame from `prompt` via a real model.

    Default waterfall: Tier 0 (optional Colab GPU) -> Tier 1 (pixel-art HF Space)
    -> Tier 2 (Cloudflare flux-1-schnell) -> Tier 3 (keyless Pollinations flux).
    ``prefer_tier`` is only used by explicit draft/fast-preview builds (and the e2e
    smoke test) to start at a chosen tier; it still falls back to the others, and
    the frame is still real AI art, never a code-drawn placeholder.

    Returns {ok, path, provider, backend, tier, seed, grid, colors} or
    {ok: False, error} after all available tiers failed.
    """
    prompt = " ".join(str(prompt or "").split())
    if not prompt:
        return {"ok": False, "error": "Empty pixel-art prompt", "path": out_png, "seed": seed}
    seed = int(seed or 1)
    width, height = (768, 768) if is_sprite else (540, 960)
    order = [1, 2, 3]
    if _colab_url() and _tier0_ready()[0]:
        order.insert(0, 0)
    if prefer_tier in (0, 1, 2, 3):
        order = [int(prefer_tier)] + [t for t in order if t != int(prefer_tier)]
    labels = {
        0: "Colab SDXL pixel-art-xl LoRA",
        1: "HF pixel-art Space",
        2: CF_MODEL,
        3: "Pollinations flux",
    }
    errors: list[str] = []
    for tier in order:
        label = labels[tier]
        try:
            if tier == 0:
                img, backend = _colab_image(prompt, seed, is_sprite=is_sprite)
                provider = "colab"
            elif tier == 1:
                img, backend = _gradio_image(prompt, seed, width, height,
                                             sprite=is_sprite)
                provider = "hf-space"
            elif tier == 2:
                account, token = _cf_credentials()
                if not (account and token):
                    raise RuntimeError("CF_ACCOUNT_ID / CF_API_TOKEN not set in .env")
                img = _cloudflare_image(prompt, seed, width, height, account, token)
                backend = CF_MODEL
                provider = "cloudflare"
            else:
                img = _pollinations_image(prompt, seed, 540, 960)
                backend = "pollinations flux 540x960"
                provider = "pollinations"
            final = _pixel_grid(img, sprite=is_sprite)
            os.makedirs(os.path.dirname(os.path.abspath(out_png)) or ".", exist_ok=True)
            final.save(out_png, format="PNG", optimize=True)
            print(f"[PIXEL BACKEND] Tier {tier} OK ({backend}) -> {out_png} "
                  f"grid={ART_GRID_W}x{ART_GRID_H} colors={ART_COLORS} "
                  f"seed={seed} sprite={bool(is_sprite)}", flush=True)
            return {
                "ok": True,
                "path": out_png,
                "provider": provider,
                "backend": backend,
                "tier": tier,
                "seed": seed,
                "grid": f"{ART_GRID_W}x{ART_GRID_H}",
                "colors": ART_COLORS,
            }
        except Exception as e:
            print(f"[PIXEL BACKEND] Tier {tier} failed ({label}): {e}", flush=True)
            errors.append(f"Tier {tier} ({label}): {e}")
    return {
        "ok": False,
        "path": out_png,
        "seed": seed,
        "error": (
            "All available AI pixel-art tiers failed. No procedural/code-drawn or "
            "stock-photo fallback exists. Tried: " + " | ".join(errors)
            + f" (Tier 0 optional via COLAB_PIXEL_URL; HTTP read timeout "
              f"{HTTP_READ_TIMEOUT:.0f}s, Tier 0/1 budget {GRADIO_TIMEOUT:.0f}s; "
              "override with PIXEL_ART_HTTP_TIMEOUT / PIXEL_ART_GRADIO_TIMEOUT)"
        ),
    }


# --------------------------------------------------------------------------- #
# Camera moves over the AI-painted frame
# --------------------------------------------------------------------------- #
def _camera_motion_filter(camera: str, frames: int, fast: bool = False) -> str:
    """Subtle Ken-Burns camera over the painted 1080x1920 frame.

    Every move is deliberately restrained: a 1.04x slow push or pull, a matching
    slow pan, or a 1.04x push with a 2px micro-tremor that decays inside 0.2 s.
    No speed lines, punch-ins or full-frame shakes exist.

    `fast` (draft renders) runs the camera move on the half-size frame and doubles
    the result back up with a nearest scale; the delivered clip is still 1080x1920.
    """
    frames = max(2, int(frames))
    up_w, up_h = (OUT_W, OUT_H) if fast else (OUT_W * 2, OUT_H * 2)
    cx = "iw/2-(iw/zoom/2)"
    cy = "ih/2-(ih/zoom/2)"
    camera = str(camera or "zoom_in").strip().lower().replace(" ", "_").replace("-", "_")
    camera = CAMERA_ALIASES.get(camera, camera)
    if camera == "zoom_out":
        z = f"max(1.04-{0.04 / frames:.6f}*on,1.0)"
        x, y = cx, cy
    elif camera == "pan_left":
        z = "1.04"
        x = f"(iw-iw/zoom)*(1-on/{frames})"
        y = cy
    elif camera == "micro_shake":
        # 2px at 1080x1920 == 4px on the 2160x3840 canvas (1px on the half-size draft).
        tremor_px = 1 if fast else 4
        tremor_frames = max(1, min(frames, int(round(OUT_FPS * 0.2))))
        z = f"min(1.01+{0.03 / frames:.6f}*on,1.04)"
        x = f"{cx}+if(lt(on,{tremor_frames}),{tremor_px}*sin(on*2.4)*(1-on/{tremor_frames}),0)"
        y = f"{cy}+if(lt(on,{tremor_frames}),{tremor_px}*cos(on*3.1)*(1-on/{tremor_frames}),0)"
    else:  # zoom_in
        z = f"min(1+{0.04 / frames:.6f}*on,1.04)"
        x, y = cx, cy
    if fast:
        pre = f"scale={OUT_W // 2}:{OUT_H // 2}:flags=neighbor,"
        zp_size = f"{OUT_W // 2}x{OUT_H // 2}"
        post = f",scale={OUT_W}:{OUT_H}:flags=neighbor,"
    else:
        pre = f"scale={up_w}:{up_h}:flags=neighbor,"
        zp_size = f"{OUT_W}x{OUT_H}"
        post = ","
    return (
        f"{pre}zoompan=z='{z}':x='{x}':y='{y}':d=1:s={zp_size}:fps={OUT_FPS}"
        f"{post}scale=in_range=auto:out_range=tv,format=yuv420p"
    )



def render_beat_clip_from_art(art_png: str, camera: str, duration: float,
                              out_mp4: str, idx: int = 0, fast: bool = False) -> dict:
    """Animate one AI-painted frame -> 1080x1920 / 60fps / yuv420p (tv) clip + keyframe."""
    duration = max(0.8, float(duration or 3.0))
    if not os.path.exists(art_png) or os.path.getsize(art_png) < 1024:
        return {"ok": False, "error": f"Missing AI beat art: {art_png}"}
    out_dir = os.path.dirname(os.path.abspath(out_mp4)) or "."
    os.makedirs(out_dir, exist_ok=True)
    keyframe_path = os.path.join(out_dir, f"keyframe_{int(idx)}.jpg")
    frames = max(2, int(round(duration * OUT_FPS)))
    vf = _camera_motion_filter(camera, frames, fast=fast)
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(OUT_FPS), "-i", art_png,
        "-vf", vf, "-frames:v", str(frames), "-an",
        "-c:v", "libx264", "-preset", "ultrafast" if fast else "veryfast",
        "-crf", "26" if fast else "16",
        "-pix_fmt", "yuv420p", "-color_range", "tv",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-movflags", "+faststart", out_mp4,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"FFmpeg camera move timed out for clip {idx}"}
    if res.returncode != 0 or not os.path.exists(out_mp4):
        return {"ok": False, "error": (res.stderr or "ffmpeg failed")[-600:]}
    try:
        with Image.open(art_png) as im:
            im.convert("RGB").save(keyframe_path, format="JPEG", quality=92)
    except Exception as e:
        return {"ok": False, "error": f"keyframe save failed: {e!r}"}
    return {"ok": True, "clip_path": out_mp4, "mp4_path": out_mp4,
            "keyframe_path": keyframe_path, "camera": camera}

