import base64
import hashlib
import io
import json
import math
import os
import random
import subprocess
import threading

import requests
from dotenv import load_dotenv
from PIL import Image, ImageChops, ImageDraw

NATIVE_W = 270
NATIVE_H = 480
OUT_W = 1080
OUT_H = 1920
SPRITE_SIZE = 64
# Dead Cells-style art grid: AI frames are downsampled to 216x384 (a human character
# naturally reads ~64-80px tall there), quantized to 48 adaptive colours with dithering
# OFF so shading lands in crisp cel-shaded clusters instead of noisy gradients, then
# nearest-upscaled x5 to the 1080x1920 deliverable.
ART_GRID_W = 216
ART_GRID_H = 384
ART_SCALE = 5
ART_COLORS = 48

# The one art direction every provider prompt carries. Hand-pixeled realism, not chibi:
# anatomical proportions, chiaroscuro rim light and hue-shifted shadow ramps.
ART_STYLE = (
    "Dead Cells and Blasphemous inspired pixel art, realistic human proportions, dramatic "
    "chiaroscuro rim lighting, rich hue-shifted shading, atmospheric dark environment, crisp "
    "hand-pixeled look, no chibi, no cartoon, no blurry gradients, no text"
)

_CAST_LOCK = threading.Lock()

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

# Hue-shifted shadow & highlight ramps strictly inside Bubblegum 16
_RAMP_SHADOW = {
    "#ffd100": "#ff8426",
    "#ff8426": "#d62411",
    "#d62411": "#7f0622",
    "#7f0622": "#430067",
    "#ff80a4": "#ff2674",
    "#ff2674": "#94216a",
    "#94216a": "#430067",
    "#430067": "#16171a",
    "#68aed4": "#234975",
    "#234975": "#002859",
    "#007899": "#002859",
    "#002859": "#16171a",
    "#bfff3c": "#10d275",
    "#10d275": "#007899",
    "#fafdff": "#68aed4",
    "#16171a": "#16171a",
}

_RAMP_HIGHLIGHT = {
    "#ffd100": "#fafdff",
    "#ff8426": "#ffd100",
    "#d62411": "#ff8426",
    "#7f0622": "#d62411",
    "#ff80a4": "#fafdff",
    "#ff2674": "#ff80a4",
    "#94216a": "#ff2674",
    "#430067": "#94216a",
    "#68aed4": "#fafdff",
    "#234975": "#68aed4",
    "#007899": "#68aed4",
    "#002859": "#234975",
    "#bfff3c": "#fafdff",
    "#10d275": "#bfff3c",
    "#fafdff": "#fafdff",
    "#16171a": "#234975",
}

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

PALETTES = {
    "Bubblegum 16": dict(BUBBLEGUM_PALETTE),
}


def snap_hex_to_bubblegum(hex_str: str, default: str = "#68aed4") -> str:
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
    pal = dict(BUBBLEGUM_PALETTE)
    if isinstance(palette_spec, dict):
        for k in ("sky_top", "sky_bot", "ground_top", "ground_bot", "midground", "accent1", "accent2", "accent3", "accent4", "skin"):
            if k in palette_spec and isinstance(palette_spec[k], str):
                pal[k] = snap_hex_to_bubblegum(palette_spec[k], pal[k])
    pal["name"] = "Bubblegum 16"
    pal["colors"] = list(BUBBLEGUM_16)
    pal["outline"] = "#16171a"
    pal["highlight"] = "#fafdff"
    pal["shadow"] = "#16171a"
    return pal


def cast_library_path(base_dir: str = ".") -> str:
    shared_dir = os.path.join(base_dir, "shared")
    os.makedirs(shared_dir, exist_ok=True)
    return os.path.join(shared_dir, "cast_library.json")


def load_cast_library(base_dir: str = ".") -> dict:
    path = cast_library_path(base_dir)
    with _CAST_LOCK:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                pass
        return {}


def save_to_cast_library(sprite_def: dict, palette: dict | None = None, base_dir: str = ".") -> dict:
    path = cast_library_path(base_dir)
    sid = str(sprite_def.get("sprite_id", "")).strip()
    if not sid:
        raise ValueError("sprite_id is required")
    entry = dict(sprite_def)
    entry["palette"] = resolve_palette(palette)
    entry["vetted"] = True
    with _CAST_LOCK:
        data = {}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        data = loaded
            except Exception:
                data = {}
        data[sid] = entry
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    return data


def add_outline(img: Image.Image, outline_hex: str = "#16171a") -> Image.Image:
    """Adds a crisp 1px #16171a silhouette outline around all opaque pixels."""
    w, h = img.size
    src = img.load()
    out = img.copy()
    dst = out.load()
    outline_col = hex_to_rgba("#16171a")

    for y in range(h):
        for x in range(w):
            if src[x, y][3] == 0:
                for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                    if 0 <= nx < w and 0 <= ny < h and src[nx, ny][3] > 0:
                        dst[x, y] = outline_col
                        break
    return out


_STROKE_SHAPES = ("rect", "ellipse", "line", "poly")


def draw_sprite_64(sprite_spec: dict) -> Image.Image:
    """Draws a strict 64x64 RGBA sprite from declarative parts, then adds the 1px #16171a outline.

    sprite_spec["parts"] entries: {"shape": "rect|ellipse|line|poly", "coords": [...], "color": "#hex"}
      - rect / ellipse coords = [x0, y0, x1, y1] (inclusive Pillow bbox)
      - line coords = [x0, y0, x1, y1, ...] (polyline, optional "width")
      - poly coords = [x0, y0, x1, y1, x2, y2, ...] (filled, >= 3 points)
    Every colour is hard-snapped to BUBBLEGUM_16 before it touches the canvas.
    """
    img = Image.new("RGBA", (SPRITE_SIZE, SPRITE_SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for part in sprite_spec.get("parts", []) or []:
        if not isinstance(part, dict):
            continue
        shape = str(part.get("shape", "rect")).strip().lower()
        if shape not in _STROKE_SHAPES:
            continue
        try:
            coords = [int(round(float(v))) for v in (part.get("coords") or [])]
        except (TypeError, ValueError):
            continue
        col = hex_to_rgba(str(part.get("color", "#fafdff")))
        if shape in ("rect", "ellipse") and len(coords) >= 4:
            x0, y0, x1, y1 = coords[:4]
            if x1 < x0:
                x0, x1 = x1, x0
            if y1 < y0:
                y0, y1 = y1, y0
            if shape == "rect":
                _rect(d, x0, y0, x1, y1, col)
            else:
                d.ellipse([x0, y0, x1, y1], fill=col)
        elif shape == "line" and len(coords) >= 4:
            d.line(coords, fill=col, width=max(1, int(part.get("width", 1))))
        elif shape == "poly" and len(coords) >= 6:
            d.polygon(coords, fill=col)
    return add_outline(img)


def _rect(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int, int]):
    if x1 >= x0 and y1 >= y0:
        draw.rectangle([x0, y0, x1, y1], fill=col)


def _sprite_colors(sprite_def: dict, palette: dict) -> dict:
    cols = sprite_def.get("colors", {}) if isinstance(sprite_def.get("colors"), dict) else {}
    p_hex = snap_hex_to_bubblegum(cols.get("primary", palette["accent1"]), palette["accent1"])
    s_hex = snap_hex_to_bubblegum(cols.get("secondary", palette["accent3"]), palette["accent3"])
    d_hex = snap_hex_to_bubblegum(cols.get("skin_or_detail", palette["skin"]), palette["skin"])
    a_hex = snap_hex_to_bubblegum(cols.get("accent", palette["accent2"]), palette["accent2"])
    return {
        "primary": hex_to_rgba(p_hex),
        "primary_hi": hex_to_rgba(_RAMP_HIGHLIGHT.get(p_hex, "#fafdff")),
        "primary_sh": hex_to_rgba(_RAMP_SHADOW.get(p_hex, "#16171a")),
        "secondary": hex_to_rgba(s_hex),
        "secondary_hi": hex_to_rgba(_RAMP_HIGHLIGHT.get(s_hex, "#fafdff")),
        "secondary_sh": hex_to_rgba(_RAMP_SHADOW.get(s_hex, "#16171a")),
        "detail": hex_to_rgba(d_hex),
        "detail_sh": hex_to_rgba(_RAMP_SHADOW.get(d_hex, "#94216a")),
        "accent": hex_to_rgba(a_hex),
        "accent_hi": hex_to_rgba(_RAMP_HIGHLIGHT.get(a_hex, "#fafdff")),
        "eye_dark": hex_to_rgba("#16171a"),
        "eye_white": hex_to_rgba("#fafdff"),
        "boot": hex_to_rgba("#16171a"),
        "boot_hi": hex_to_rgba("#234975"),
        "spark": hex_to_rgba("#ffd100"),
    }


def _draw_human(sprite_def: dict, palette: dict, anim: str, frame_idx: int) -> Image.Image:
    c = _sprite_colors(sprite_def, palette)
    traits = sprite_def.get("traits", {}) if isinstance(sprite_def.get("traits"), dict) else {}
    hat = str(traits.get("hat", "none")).lower()
    hair = str(traits.get("hair", "short")).lower()
    glasses = str(traits.get("glasses", "none")).lower()
    held = str(traits.get("held_item", "none")).lower()

    w, h = SPRITE_SIZE, SPRITE_SIZE
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    bob = 0
    head_dx = 0
    leg_l_dx, leg_l_dy = 0, 0
    leg_r_dx, leg_r_dy = 0, 0
    arm_l_dy, arm_r_dy = 0, 0
    arm_r_dx = 0
    mouth_open = False
    blink = False
    wide_eyes = False

    phase = frame_idx % 8
    if anim == "idle":
        bob = 2 if (frame_idx // 5) % 2 == 1 else 0
        blink = (frame_idx % 24) == 0
    elif anim == "run":
        bob = -2 if phase in (1, 2, 5, 6) else 1
        head_dx = 2
        if phase < 4:
            leg_l_dx, leg_l_dy = 4, -2
            leg_r_dx, leg_r_dy = -4, 0
            arm_l_dy, arm_r_dy = -4, 2
        else:
            leg_l_dx, leg_l_dy = -4, 0
            leg_r_dx, leg_r_dy = 4, -2
            arm_l_dy, arm_r_dy = 2, -4
    elif anim == "jolt":
        bob = -5 if phase < 4 else -2
        wide_eyes = True
        mouth_open = True
        arm_l_dy, arm_r_dy = -7, -7
        leg_l_dy, leg_r_dy = -2, -2
    elif anim == "talk":
        bob = -1 if phase % 4 < 2 else 0
        mouth_open = (phase % 2 == 0)
        arm_r_dy = -5 if phase < 4 else -2
        arm_r_dx = 3 if phase < 4 else 1
    elif anim == "duck":
        bob = 8
        leg_l_dy, leg_r_dy = -4, -4
    elif anim == "drive":
        bob = 1 if phase % 2 == 0 else 0

    cx = 32
    hy = 9 + bob
    ty = 26 + bob
    ly = 44 + bob

    # Distinct articulated legs + shaded boots
    if anim != "duck":
        _rect(d, cx - 8 + leg_l_dx, ly + leg_l_dy, cx - 3 + leg_l_dx, min(56, ly + 11 + leg_l_dy), c["secondary"])
        _rect(d, cx - 8 + leg_l_dx, ly + leg_l_dy, cx - 7 + leg_l_dx, min(56, ly + 11 + leg_l_dy), c["secondary_hi"])
        _rect(d, cx - 8 + leg_l_dx, min(57, ly + 12 + leg_l_dy), cx - 1 + leg_l_dx, min(60, ly + 15 + leg_l_dy), c["boot"])
        _rect(d, cx - 7 + leg_l_dx, min(57, ly + 12 + leg_l_dy), cx - 4 + leg_l_dx, min(58, ly + 13 + leg_l_dy), c["boot_hi"])

        _rect(d, cx + 2 + leg_r_dx, ly + leg_r_dy, cx + 7 + leg_r_dx, min(56, ly + 11 + leg_r_dy), c["secondary_sh"])
        _rect(d, cx + 2 + leg_r_dx, min(57, ly + 12 + leg_r_dy), cx + 9 + leg_r_dx, min(60, ly + 15 + leg_r_dy), c["boot"])
        _rect(d, cx + 3 + leg_r_dx, min(57, ly + 12 + leg_r_dy), cx + 6 + leg_r_dx, min(58, ly + 13 + leg_r_dy), c["boot_hi"])
    else:
        _rect(d, cx - 10, 50, cx - 2, 58, c["secondary"])
        _rect(d, cx + 2, 50, cx + 10, 58, c["secondary_sh"])

    # Back arm
    _rect(d, cx - 14, ty + 2 + arm_l_dy, cx - 9, ty + 14 + arm_l_dy, c["primary_sh"])
    _rect(d, cx - 14, ty + 14 + arm_l_dy, cx - 9, ty + 17 + arm_l_dy, c["detail"])

    # Torso / Coat with 2-tone shading, collar, lapels & belt
    _rect(d, cx - 9, ty, cx + 9, ty + 18, c["primary"])
    _rect(d, cx - 9, ty, cx - 6, ty + 18, c["primary_hi"])
    _rect(d, cx + 5, ty + 2, cx + 9, ty + 18, c["primary_sh"])
    _rect(d, cx - 3, ty + 1, cx + 3, ty + 11, c["secondary"])
    _rect(d, cx - 9, ty + 15, cx + 9, ty + 17, c["accent"])
    _rect(d, cx - 1, ty + 15, cx + 1, ty + 17, c["eye_white"])

    # Head + 2-tone cheek shadow
    hx = cx - 8 + head_dx
    _rect(d, hx, hy, hx + 16, hy + 16, c["detail"])
    _rect(d, hx, hy, hx + 3, hy + 14, c["eye_white"])  # specular brow highlight
    _rect(d, hx, hy + 12, hx + 16, hy + 16, c["detail_sh"])

    # Hair
    if hair != "bald":
        _rect(d, hx, hy - 2, hx + 16, hy + 3, c["accent"])
        if hair == "long":
            _rect(d, hx - 2, hy, hx, hy + 12, c["accent"])

    # Hat
    if hat in ("fedora", "cowboy"):
        _rect(d, hx - 4, hy + 1, hx + 20, hy + 3, c["primary_sh"])
        _rect(d, hx, hy - 6, hx + 16, hy + 1, c["primary"])
        _rect(d, hx + 1, hy - 5, hx + 5, hy - 2, c["primary_hi"])
        _rect(d, hx, hy - 1, hx + 16, hy, c["accent"])
    elif hat == "cap":
        _rect(d, hx, hy - 4, hx + 16, hy + 2, c["accent"])
        _rect(d, hx + 4, hy, hx + 20, hy + 2, c["accent_hi"])
    elif hat == "helmet":
        _rect(d, hx - 2, hy - 4, hx + 18, hy + 6, c["secondary"])
        _rect(d, hx + 2, hy - 2, hx + 14, hy + 2, c["eye_white"])

    # Expressive Eyes (#fafdff highlights + #16171a pupils)
    if not blink:
        if wide_eyes:
            _rect(d, hx + 3, hy + 6, hx + 6, hy + 9, c["eye_white"])
            _rect(d, hx + 11, hy + 6, hx + 14, hy + 9, c["eye_white"])
            _rect(d, hx + 4, hy + 7, hx + 5, hy + 8, c["eye_dark"])
            _rect(d, hx + 12, hy + 7, hx + 13, hy + 8, c["eye_dark"])
        else:
            _rect(d, hx + 3, hy + 7, hx + 5, hy + 9, c["eye_white"])
            _rect(d, hx + 11, hy + 7, hx + 13, hy + 9, c["eye_white"])
            _rect(d, hx + 4, hy + 8, hx + 5, hy + 9, c["eye_dark"])
            _rect(d, hx + 12, hy + 8, hx + 13, hy + 9, c["eye_dark"])
            if glasses in ("sunglasses", "round"):
                gcol = c["eye_dark"] if glasses == "sunglasses" else c["accent"]
                _rect(d, hx + 2, hy + 6, hx + 7, hy + 9, gcol)
                _rect(d, hx + 10, hy + 6, hx + 15, hy + 9, gcol)
                _rect(d, hx + 7, hy + 7, hx + 10, hy + 7, gcol)
                d.point((hx + 3, hy + 7), fill=c["eye_white"])
                d.point((hx + 11, hy + 7), fill=c["eye_white"])

    # Mouth
    if mouth_open:
        _rect(d, hx + 6, hy + 12, hx + 10, hy + 14, hex_to_rgba("#7f0622"))
    else:
        _rect(d, hx + 6, hy + 12, hx + 10, hy + 13, c["detail_sh"])

    # Front arm + held prop
    ax = cx + 10 + arm_r_dx
    ay = ty + 2 + arm_r_dy
    _rect(d, ax, ay, ax + 5, ay + 12, c["primary"])
    _rect(d, ax, ay, ax + 1, ay + 12, c["primary_hi"])
    _rect(d, ax, ay + 12, ax + 5, ay + 15, c["detail"])
    if held == "flashlight":
        _rect(d, ax + 4, ay + 11, ax + 10, ay + 13, c["accent"])
        _rect(d, ax + 10, ay + 9, ax + 12, ay + 15, c["spark"])
    elif held == "briefcase":
        _rect(d, ax - 1, ay + 14, ax + 8, ay + 21, c["accent"])
        _rect(d, ax + 1, ay + 15, ax + 6, ay + 16, c["accent_hi"])
    elif held == "clipboard":
        _rect(d, ax + 2, ay + 7, ax + 8, ay + 15, c["eye_white"])

    # Jolt spark
    if anim == "jolt" and phase < 5:
        _rect(d, cx + 12, hy - 6, cx + 14, hy - 2, c["spark"])
        _rect(d, cx + 12, hy, cx + 14, hy + 1, c["eye_white"])

    if anim == "fall":
        img = img.rotate(-72, resample=Image.NEAREST, expand=False)

    return add_outline(img)


def _draw_vehicle(sprite_def: dict, palette: dict, anim: str, frame_idx: int) -> Image.Image:
    c = _sprite_colors(sprite_def, palette)
    traits = sprite_def.get("traits", {}) if isinstance(sprite_def.get("traits"), dict) else {}
    vtype = str(traits.get("vehicle_type", "car")).lower()
    siren = bool(traits.get("siren", "police" in vtype or "sheriff" in str(sprite_def.get("name", "")).lower()))
    headlights = bool(traits.get("headlights", True))

    w, h = SPRITE_SIZE, SPRITE_SIZE
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    rumble = 1 if (anim in ("drive", "run") and frame_idx % 2 == 1) else 0
    if anim == "jolt" and frame_idx % 6 < 3:
        rumble = -3

    by = 20 + rumble
    if vtype == "helicopter":
        _rect(d, 16, by + 6, 46, by + 20, c["primary"])
        _rect(d, 18, by + 7, 40, by + 11, c["primary_hi"])
        _rect(d, 36, by + 8, 48, by + 16, c["secondary"])
        _rect(d, 38, by + 9, 43, by + 11, c["eye_white"])
        _rect(d, 4, by + 11, 18, by + 15, c["primary_sh"])
        _rect(d, 4, by + 6, 8, by + 17, c["accent"])
        _rect(d, 20, by + 24, 44, by + 26, c["secondary_sh"])
        _rect(d, 24, by + 20, 26, by + 24, c["secondary_sh"])
        _rect(d, 38, by + 20, 40, by + 24, c["secondary_sh"])
        rotor_w = 26 if frame_idx % 2 == 0 else 12
        _rect(d, 32 - rotor_w, by + 1, 32 + rotor_w, by + 3, c["accent"])
        _rect(d, 30, by + 3, 34, by + 6, c["secondary_sh"])
        return add_outline(img)

    # Sculpted 64x64 Retro Car / Truck
    cabin_x1 = 36 if vtype == "truck" else 43
    _rect(d, 14, by, cabin_x1, by + 12, c["primary"])
    _rect(d, 16, by + 1, cabin_x1 - 3, by + 4, c["primary_hi"])
    # Windshield & rear window with #fafdff pixel shine
    _rect(d, 17, by + 4, 26, by + 10, c["secondary"])
    _rect(d, 29, by + 4, cabin_x1 - 3, by + 10, c["secondary"])
    _rect(d, 31, by + 5, 34, by + 7, c["eye_white"])

    # Lower body + door seam + shading
    _rect(d, 6, by + 11, 57, by + 23, c["primary"])
    _rect(d, 6, by + 11, 57, by + 13, c["primary_hi"])
    _rect(d, 6, by + 19, 57, by + 23, c["primary_sh"])
    _rect(d, 27, by + 12, 28, by + 20, c["primary_sh"])
    _rect(d, 4, by + 21, 9, by + 24, c["secondary_sh"])
    _rect(d, 54, by + 21, 59, by + 24, c["secondary_sh"])

    if siren:
        scol = hex_to_rgba("#d62411") if (frame_idx // 2) % 2 == 0 else hex_to_rgba("#68aed4")
        _rect(d, 26, by - 4, 32, by - 1, scol)

    if headlights:
        _rect(d, 55, by + 13, 58, by + 17, c["spark"])
        _rect(d, 57, by + 14, 58, by + 16, c["eye_white"])
    _rect(d, 5, by + 14, 8, by + 17, hex_to_rgba("#d62411"))

    # Round 11x11 wheels with rotating Bubblegum 16 spokes
    for wx in (17, 45):
        _rect(d, wx - 4, by + 18, wx + 4, by + 28, c["eye_dark"])
        _rect(d, wx - 5, by + 20, wx + 5, by + 26, c["eye_dark"])
        _rect(d, wx - 2, by + 21, wx + 2, by + 25, c["secondary_hi"])
        _rect(d, wx - 1, by + 22, wx + 1, by + 24, c["eye_white"])
        sp = frame_idx % 4
        pts = [(wx, by + 21), (wx + 2, by + 23), (wx, by + 25), (wx - 2, by + 23)]
        d.point(pts[sp], fill=c["secondary_sh"])

    return add_outline(img)


def _draw_animal(sprite_def: dict, palette: dict, anim: str, frame_idx: int) -> Image.Image:
    c = _sprite_colors(sprite_def, palette)
    traits = sprite_def.get("traits", {}) if isinstance(sprite_def.get("traits"), dict) else {}
    species = str(traits.get("species", "") or sprite_def.get("name", "")).lower()

    w, h = SPRITE_SIZE, SPRITE_SIZE
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    bob = -2 if (anim in ("run", "jolt") and frame_idx % 4 < 2) else 0
    if anim == "idle" and (frame_idx // 5) % 2 == 1:
        bob = 2

    if any(k in species for k in ("shrimp", "fish", "crab", "shark", "whale")):
        _rect(d, 14, 24 + bob, 44, 38 + bob, c["primary"])
        _rect(d, 18, 22 + bob, 40, 27 + bob, c["primary_hi"])
        _rect(d, 20, 34 + bob, 42, 38 + bob, c["primary_sh"])
        _rect(d, 6, 26 + bob, 14, 38 + bob, c["secondary"])
        strike = 6 if (anim in ("jolt", "run") and frame_idx % 4 < 2) else 0
        _rect(d, 40 + strike, 30 + bob, 52 + strike, 40 + bob, c["accent"])
        _rect(d, 41 + strike, 31 + bob, 49 + strike, 34 + bob, c["accent_hi"])
        _rect(d, 38, 16 + bob, 43, 22 + bob, c["eye_white"])
        _rect(d, 40, 18 + bob, 42, 20 + bob, c["eye_dark"])
    else:
        stride = 4 if (anim == "run" and frame_idx % 4 < 2) else 0
        _rect(d, 14, 26 + bob, 42, 40 + bob, c["primary"])
        _rect(d, 16, 26 + bob, 38, 30 + bob, c["primary_hi"])
        _rect(d, 38, 16 + bob, 52, 30 + bob, c["primary"])
        _rect(d, 40, 11 + bob, 45, 16 + bob, c["secondary"])
        _rect(d, 46, 20 + bob, 49, 23 + bob, c["eye_white"])
        _rect(d, 47, 21 + bob, 49, 23 + bob, c["eye_dark"])
        _rect(d, 7, 22 + bob - (frame_idx % 3), 14, 27 + bob, c["secondary"])
        _rect(d, 17 + stride, 40 + bob, 22 + stride, 52 + bob, c["primary_sh"])
        _rect(d, 34 - stride, 40 + bob, 39 - stride, 52 + bob, c["primary_sh"])

    return add_outline(img)


def _draw_prop(sprite_def: dict, palette: dict, anim: str, frame_idx: int) -> Image.Image:
    c = _sprite_colors(sprite_def, palette)
    traits = sprite_def.get("traits", {}) if isinstance(sprite_def.get("traits"), dict) else {}
    ptype = str(traits.get("prop_type", "") or sprite_def.get("name", "")).lower()

    w, h = SPRITE_SIZE, SPRITE_SIZE
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pulse = 1 if (frame_idx // 4) % 2 == 0 else 0

    if any(k in ptype for k in ("bubble", "flash", "sun", "energy", "spark")):
        _rect(d, 16, 16, 48, 48, c["secondary"])
        _rect(d, 20, 20, 44, 44, c["accent_hi"] if pulse else c["accent"])
        _rect(d, 22, 22, 29, 29, c["eye_white"])
    elif any(k in ptype for k in ("tree", "pine", "bush")):
        _rect(d, 27, 40, 36, 56, c["secondary_sh"])
        _rect(d, 12, 30, 52, 42, c["primary_sh"])
        _rect(d, 16, 18, 48, 32, c["primary"])
        _rect(d, 22, 8, 42, 20, c["primary_hi"])
    elif any(k in ptype for k in ("lamp", "post", "sign")):
        _rect(d, 29, 20, 34, 56, c["secondary_sh"])
        _rect(d, 20, 10, 44, 20, c["accent_hi"] if pulse else c["accent"])
        _rect(d, 24, 12, 40, 16, c["eye_white"])
    else:
        _rect(d, 12, 16, 52, 50, c["primary"])
        _rect(d, 14, 18, 50, 24, c["primary_hi"])
        _rect(d, 12, 42, 52, 50, c["primary_sh"])
        _rect(d, 18, 29, 46, 35, c["accent"])
        _rect(d, 28, 27, 36, 37, c["eye_white"])

    return add_outline(img)


def draw_sprite_frame(sprite_def: dict, palette: dict, anim: str = "idle", frame_idx: int = 0) -> Image.Image:
    kind = str(sprite_def.get("kind", "human")).lower()
    if kind == "vehicle":
        return _draw_vehicle(sprite_def, palette, anim, frame_idx)
    if kind == "animal":
        return _draw_animal(sprite_def, palette, anim, frame_idx)
    if kind == "prop":
        return _draw_prop(sprite_def, palette, anim, frame_idx)
    return _draw_human(sprite_def, palette, anim, frame_idx)


def _draw_background(
    canvas: Image.Image,
    bg_style: str,
    sky_hex: str,
    ground_hex: str,
    palette: dict,
    scroll_px: int,
    frame_idx: int,
):
    d = ImageDraw.Draw(canvas)
    sky_top = hex_to_rgba(palette.get("sky_top", "#002859"), "#002859")
    sky_bot_hex = snap_hex_to_bubblegum(sky_hex or palette.get("sky_bot", "#430067"), "#430067")
    sky_bot = hex_to_rgba(sky_bot_hex)
    g_top_hex = snap_hex_to_bubblegum(ground_hex or palette.get("ground_top", "#234975"), "#234975")
    g_top = hex_to_rgba(g_top_hex)
    g_bot = hex_to_rgba(_RAMP_SHADOW.get(g_top_hex, "#002859"))
    g_hi = hex_to_rgba(_RAMP_HIGHLIGHT.get(g_top_hex, "#68aed4"))
    mid_hex = snap_hex_to_bubblegum(palette.get("midground", "#430067"), "#430067")
    mid = hex_to_rgba(mid_hex)
    mid_hi = hex_to_rgba(_RAMP_HIGHLIGHT.get(mid_hex, "#94216a"))
    hi = hex_to_rgba("#fafdff")
    gold = hex_to_rgba("#ffd100")

    horizon_y = 308
    # Classic stepped pixel sky bands strictly in Bubblegum 16
    band_cols = [sky_top, hex_to_rgba(_RAMP_HIGHLIGHT.get("#002859", "#234975")), sky_bot]
    step_h = horizon_y // len(band_cols) + 1
    for b, bcol in enumerate(band_cols):
        _rect(d, 0, b * step_h, NATIVE_W - 1, min(horizon_y, (b + 1) * step_h), bcol)

    # Stars & Moon
    if bg_style in ("night_road", "pine_woods", "city"):
        for sx, sy in ((30, 40), (80, 28), (144, 62), (208, 34), (242, 84), (60, 112), (178, 96)):
            twinkle = hi if (frame_idx + sx) % 12 != 0 else hex_to_rgba("#68aed4")
            _rect(d, (sx - scroll_px // 4) % NATIVE_W, sy, ((sx - scroll_px // 4) % NATIVE_W) + 1, sy + 1, twinkle)
        mx = (210 - scroll_px // 6) % NATIVE_W
        _rect(d, mx, 38, mx + 14, 52, hi)
        _rect(d, mx + 4, 40, mx + 15, 50, sky_top)

    if bg_style == "pine_woods":
        for i in range(-1, 8):
            tx = (i * 48 - scroll_px // 2) % (NATIVE_W + 60) - 30
            _rect(d, tx + 12, horizon_y - 68, tx + 17, horizon_y, mid)
            _rect(d, tx + 3, horizon_y - 52, tx + 26, horizon_y - 20, mid)
            _rect(d, tx + 8, horizon_y - 72, tx + 21, horizon_y - 44, mid_hi)
    elif bg_style == "city":
        heights = (95, 140, 78, 162, 114, 128)
        for i, bh in enumerate(heights):
            bx = (i * 50 - scroll_px // 2) % (NATIVE_W + 50) - 25
            _rect(d, bx, horizon_y - bh, bx + 42, horizon_y, mid)
            for wy in range(horizon_y - bh + 12, horizon_y - 12, 18):
                for wx in range(bx + 7, bx + 36, 12):
                    if (wx + wy) % 3 != 0:
                        _rect(d, wx, wy, wx + 5, wy + 7, gold)
    elif bg_style == "lab":
        _rect(d, 0, 0, NATIVE_W - 1, horizon_y, sky_bot)
        for gx in range(0, NATIVE_W, 32):
            _rect(d, gx, 0, gx, horizon_y, mid_hi)
        for gy in range(0, horizon_y, 32):
            _rect(d, 0, gy, NATIVE_W - 1, gy, mid_hi)
        _rect(d, 26, horizon_y - 70, 108, horizon_y - 14, mid)
        _rect(d, 32, horizon_y - 64, 102, horizon_y - 26, hex_to_rgba("#10d275"))
    elif bg_style == "diner":
        _rect(d, 0, 30, NATIVE_W - 1, 196, mid_hi)
        _rect(d, 20, 56, 250, 178, sky_bot)
        _rect(d, 20, 52, 250, 56, hex_to_rgba("#ff2674"))
    elif bg_style == "ocean":
        for rx in (44, 132, 204):
            _rect(d, rx, 0, rx + 12, 180, hex_to_rgba("#007899"))
        for bx, by in ((42, 240), (112, 164), (216, 210), (164, 112)):
            yy = (by - frame_idx * 4) % horizon_y
            _rect(d, bx, yy, bx + 4, yy + 4, hi)

    # Ground plane
    _rect(d, 0, horizon_y, NATIVE_W - 1, NATIVE_H - 1, g_top)
    _rect(d, 0, horizon_y + 64, NATIVE_W - 1, NATIVE_H - 1, g_bot)
    _rect(d, 0, horizon_y, NATIVE_W - 1, horizon_y + 3, g_hi)

    if bg_style == "night_road":
        _rect(d, 0, horizon_y + 32, NATIVE_W - 1, NATIVE_H - 44, hex_to_rgba("#234975"))
        for i in range(-1, 6):
            dx = (i * 64 - scroll_px) % (NATIVE_W + 64) - 32
            _rect(d, dx, horizon_y + 78, dx + 30, horizon_y + 84, gold)
    elif bg_style == "diner":
        for ty in range(horizon_y, NATIVE_H, 24):
            for tx in range(0, NATIVE_W, 24):
                if ((tx // 24) + (ty // 24)) % 2 == 0:
                    _rect(d, tx, ty, min(NATIVE_W - 1, tx + 23), min(NATIVE_H - 1, ty + 23), g_hi)


def render_scene_frame(
    scene_choreo: dict,
    sprite_map: dict,
    palette: dict,
    t: float,
    frame_idx: int,
) -> Image.Image:
    pal = resolve_palette(palette)
    bg_style = str(scene_choreo.get("bg_style", "night_road")).lower()
    sky_hex = str(scene_choreo.get("sky_hex", pal["sky_bot"]))
    ground_hex = str(scene_choreo.get("ground_hex", pal["ground_top"]))
    fx = str(scene_choreo.get("fx", "none")).lower()
    camera = str(scene_choreo.get("camera", "static")).lower()
    actors = scene_choreo.get("actors", []) or []

    moving = camera == "pan_left" or any(str(a.get("anim", "")).lower() in ("drive", "run") for a in actors)
    scroll_px = frame_idx * 6 if moving else 0

    canvas = Image.new("RGBA", (NATIVE_W, NATIVE_H), hex_to_rgba("#16171a"))
    _draw_background(canvas, bg_style, sky_hex, ground_hex, pal, scroll_px, frame_idx)

    d = ImageDraw.Draw(canvas)
    shadow_col = hex_to_rgba("#16171a")
    beam_col = hex_to_rgba("#ffd100")
    dust_col = hex_to_rgba("#fafdff")

    sorted_actors = sorted(actors, key=lambda a: float(a.get("y", 0.72)))
    for act in sorted_actors:
        sid = str(act.get("sprite_id", ""))
        sp_def = sprite_map.get(sid)
        if not sp_def:
            continue
        anim = str(act.get("anim", "idle")).lower()
        x_start = float(act.get("x_start", 0.3))
        x_end = float(act.get("x_end", x_start))
        y_norm = float(act.get("y", 0.72))
        scale = max(1, min(3, int(round(float(act.get("scale", 2))))))
        flip = bool(act.get("flip", False))

        x_norm = x_start + (x_end - x_start) * t
        px = int(x_norm * NATIVE_W)
        py = int(max(0.45, min(0.92, y_norm)) * NATIVE_H)

        sp_img = draw_sprite_frame(sp_def, pal, anim=anim, frame_idx=frame_idx)
        if flip:
            sp_img = sp_img.transpose(Image.FLIP_LEFT_RIGHT)
        sw, sh = sp_img.size
        while scale > 1 and sw * scale > 210:
            scale -= 1
        scaled = sp_img.resize((sw * scale, sh * scale), Image.NEAREST)

        # Crisp opaque Bubblegum-16 ground contact shadow
        sh_w = max(14, scaled.width // 3)
        _rect(d, px - sh_w, py - 2, px + sh_w, py + 2, shadow_col)

        # Headlight beam for vehicles in night/city/woods (dithered golden pixels)
        if str(sp_def.get("kind", "")).lower() == "vehicle" and bg_style in ("night_road", "city", "pine_woods"):
            beam_dir = -1 if flip else 1
            bx = px + beam_dir * (scaled.width // 2)
            x_lo = max(0, min(bx, bx + beam_dir * 56))
            x_hi = min(NATIVE_W - 1, max(bx, bx + beam_dir * 56))
            y_lo = max(0, py - scaled.height // 2)
            y_hi = min(NATIVE_H - 1, py - 4)
            for by_px in range(y_lo, y_hi, 3):
                for bx_px in range(x_lo, x_hi, 3):
                    d.point((bx_px, by_px), fill=beam_col)

        # Opaque Bubblegum-16 dust puffs
        if anim in ("run", "drive", "fall") or fx == "dust":
            dir_back = 1 if flip or (x_end < x_start) else -1
            for k in range(3):
                dx = px + dir_back * (18 + ((frame_idx * 4 + k * 12) % 36))
                dy = py - 4 - (k % 2) * 5
                r_sz = 4 - (k % 2)
                _rect(d, dx - r_sz, dy - r_sz, dx + r_sz, dy + r_sz, dust_col)

        canvas.alpha_composite(scaled, (px - scaled.width // 2, py - scaled.height))

    # Particle FX (100% opaque pixels). Speed lines are gone: the frame sells motion
    # through actor animation and composition, never screen-filling white streaks.
    if fx == "rain":
        rain_col = hex_to_rgba("#68aed4")
        for k in range(22):
            rx = (k * 23 + frame_idx * 7) % NATIVE_W
            ry = (k * 41 + frame_idx * 20) % NATIVE_H
            d.line([(rx, ry), (rx - 4, ry + 11)], fill=rain_col, width=1)
    elif fx == "flash" and frame_idx % 12 < 2:
        _rect(d, 0, 0, NATIVE_W - 1, NATIVE_H - 1, hex_to_rgba("#fafdff"))

    # One clean, slow 1.04x push-in. No hard-crop zooms and no full-frame shake.
    if camera == "zoom_in":
        z = 1.0 + 0.04 * t
        cw, ch = int(NATIVE_W / z), int(NATIVE_H / z)
        x0 = (NATIVE_W - cw) // 2
        y0 = (NATIVE_H - ch) // 2
        canvas = canvas.crop((x0, y0, x0 + cw, y0 + ch)).resize((NATIVE_W, NATIVE_H), Image.NEAREST)

    return canvas.convert("RGB")


def render_scene_frames(
    scene_choreo: dict,
    sprite_map: dict,
    duration: float = 3.5,
    fps: int = 24,
    palette: dict | str | None = None,
) -> list[Image.Image]:
    """Pre-renders one scene as a list of 1080x1920 frames (native 270x480 + NEAREST upscale).

    Memory heavy (~6 MB per frame), so long scenes should stream through render_scene_mp4()
    instead of buffering the whole frame list in RAM.
    """
    fps = max(1, int(fps or 24))
    n_frames = max(1, int(math.ceil(duration * fps)))
    pal = resolve_palette(palette)
    frames: list[Image.Image] = []
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        native = render_scene_frame(scene_choreo, sprite_map, pal, t, i)
        frames.append(native.resize((OUT_W, OUT_H), Image.NEAREST))
    return frames


def render_sprite_preview(sprite_def: dict, palette: dict | str | None = None, out_path: str | None = None, zoom: int = 4) -> str:
    """Writes a 256x256 NEAREST-scaled PNG preview (64px sprite x zoom=4).

    Accepts both the pipeline form (sprite_def, palette, out_path, zoom) and the
    short form (sprite_spec, out_png).
    """
    if isinstance(palette, (str, os.PathLike)) and out_path is None:
        out_path = str(palette)
        palette = None
    if not out_path:
        raise ValueError("out_path is required")
    zoom = max(1, int(zoom or 4))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    pal = resolve_palette(palette)
    sp = draw_sprite_frame(sprite_def, pal, anim="idle", frame_idx=0)

    size = SPRITE_SIZE * zoom
    bg = Image.new("RGBA", (size, size), hex_to_rgba("#16171a"))
    bd = ImageDraw.Draw(bg)
    c2 = hex_to_rgba("#002859")
    step = max(2, zoom)
    for y in range(0, size, step):
        for x in range(0, size, step):
            if ((x // step) + (y // step)) % 2 == 0:
                bd.rectangle(
                    [x, y, min(size - 1, x + step - 1), min(size - 1, y + step - 1)],
                    fill=c2,
                )
    bg.alpha_composite(sp.resize((size, size), Image.NEAREST), (0, 0))
    bg.save(out_path, format="PNG")
    return out_path


def render_scene_gif(
    scene_choreo: dict,
    sprite_map: dict,
    palette: dict | str | None = None,
    out_path: str | None = None,
    duration: float = 2.5,
    fps: int = 12,
) -> str:
    """Writes a looping 12fps storyboard .gif.

    Accepts both the pipeline form (choreo, sprites_map, palette, out_path) and the
    short form (choreo, sprites_map, out_gif, duration=...).
    """
    if isinstance(palette, (str, os.PathLike)) and out_path is None:
        out_path = str(palette)
        palette = None
    if not out_path:
        raise ValueError("out_path is required")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    fps = max(4, int(fps or 12))
    n_frames = max(12, int(round(duration * fps)))
    frames = []
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        frames.append(render_scene_frame(scene_choreo, sprite_map, palette, t, i))
    frames[0].save(
        out_path,
        save_all=True,
        append_images=frames[1:],
        duration=int(1000 / fps),
        loop=0,
        optimize=False,
    )
    return out_path


def render_scene_mp4(
    scene_choreo: dict,
    sprite_map: dict,
    palette: dict | str | None = None,
    idx: int | float = 0,
    duration: float | None = None,
    out_dir: str | None = None,
    anim_fps: int = 20,
    out_fps: int = 60,
) -> dict:
    """Streams native Bubblegum-16 frames into a 60fps yuv420p / crf 16 clip via FFmpeg.

    Accepts both the pipeline form (choreo, sprites_map, palette, idx, duration, out_dir)
    and the short form (choreo, sprites_map, out_mp4[, duration=...]).
    """
    if isinstance(palette, (str, os.PathLike)):
        out_mp4 = str(palette)
        if duration is None and isinstance(idx, (int, float)) and not isinstance(idx, bool):
            duration = float(idx)
        idx = 0
        out_dir = os.path.dirname(os.path.abspath(out_mp4)) or "."
        clip_path = out_mp4
    else:
        if not out_dir:
            raise ValueError("out_dir is required")
        out_dir = str(out_dir)
        clip_path = os.path.join(out_dir, f"clip_{int(idx)}.mp4")

    duration = float(duration if duration is not None else 3.5)
    os.makedirs(out_dir, exist_ok=True)
    keyframe_path = os.path.join(out_dir, f"keyframe_{int(idx)}.jpg")

    anim_fps = max(4, int(anim_fps or 20))
    out_fps = max(anim_fps, int(out_fps or 60))
    n_frames = max(20, int(math.ceil(duration * anim_fps)))
    mid_idx = n_frames // 2

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{OUT_W}x{OUT_H}", "-r", str(anim_fps), "-i", "-",
        "-vf", f"fps={out_fps},format=yuv420p",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p",
        clip_path,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n_frames):
            t = i / max(1, n_frames - 1)
            native_frame = render_scene_frame(scene_choreo, sprite_map, palette, t, i)
            up_frame = native_frame.resize((OUT_W, OUT_H), Image.NEAREST)
            if i == mid_idx:
                up_frame.save(keyframe_path, format="JPEG", quality=92)
            proc.stdin.write(up_frame.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        ret = proc.wait()
        if ret != 0:
            return {"ok": False, "error": stderr[-500:]}
    except Exception as e:
        proc.kill()
        return {"ok": False, "error": str(e)}
    finally:
        try:
            if proc.stderr:
                proc.stderr.close()
        except Exception:
            pass
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass

    return {"ok": True, "clip_path": clip_path, "mp4_path": clip_path, "keyframe_path": keyframe_path}




# --------------------------------------------------------------------------- #
# AI pixel-art factory: Cloudflare Workers AI (flux-1-schnell) with the
# Retro-Diffusion/rd-flow-64 HF Space as the only fallback.
#
# ZERO photo/stock scraping: every deliverable frame is painted by one of those
# two models from the locked concept bible (character/environment visual DNA +
# a fixed seed) in a Dead Cells / Blasphemous art direction, then forced onto a
# crisp hand-pixeled grid:
#   LANCZOS downsample to 216x384 (9:16 scene) or 64x64 (character sprite)
#   -> adaptive 48-colour quantize with dithering OFF (clean cel-shaded clusters)
#   -> NEAREST upscale back to 1080x1920.
# --------------------------------------------------------------------------- #
OUT_FPS = 60
CAMERAS = ("zoom_in", "zoom_out", "pan_left", "shake", "pop")
CAMERA_LABELS = {
    "zoom_in": "Slow push-in (1.06x)",
    "zoom_out": "Slow pull-out (1.06x)",
    "pan_left": "Slow pan left (1.04x)",
    "shake": "Subtle 2px tremor",
    "pop": "Gentle push-in (1.05x)",
}

CF_MODEL = "@cf/black-forest-labs/flux-1-schnell"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/" + CF_MODEL
GRADIO_SPACE = "Retro-Diffusion/rd-flow-64"

# Every network hop is explicitly bounded: a dead provider must surface as a
# readable error in the build log instead of a request that hangs for minutes.
HTTP_READ_TIMEOUT = float(os.getenv("PIXEL_ART_HTTP_TIMEOUT", "120"))
GRADIO_TIMEOUT = float(os.getenv("PIXEL_ART_GRADIO_TIMEOUT", "120"))

STYLE_SUFFIX = (
    f"{ART_STYLE}, vertical 9:16 composition, no letters, no watermark, no UI"
)


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "")
    if not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def art_provider_status() -> dict:
    """What the Settings modal / bootstrap should report about the art stack."""
    load_dotenv(override=True)
    cf_ready = bool(os.getenv("CF_ACCOUNT_ID", "").strip() and os.getenv("CF_API_TOKEN", "").strip())
    retro_ready = not _env_flag("PIXEL_ART_DISABLE_RETRO")
    return {
        "cf_configured": cf_ready,
        "gradio_fallback": retro_ready,
        "default_provider": "cloudflare" if cf_ready else ("retro-diffusion" if retro_ready else ""),
        "palette": f"adaptive {ART_COLORS} (Dead Cells style)",
        "pixel_grid": f"{ART_GRID_W}x{ART_GRID_H}",
        "sprite_grid": f"{SPRITE_SIZE}x{SPRITE_SIZE}",
        "art_style": ART_STYLE,
    }


def _fit_vertical(img: Image.Image, width: int, height: int, crop_bottom: int = 0) -> Image.Image:
    """Centre-crop to 9:16 (dropping an unwanted provider watermark) and resize."""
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


def _pixel_grid(img: Image.Image, crop_bottom: int = 0, sprite: bool = False) -> Image.Image:
    """Downsample model output into crisp Dead Cells-style pixel clusters.

    Scenes: centre-crop to 9:16 at native resolution -> one LANCZOS pass straight to
    216x384 (a human figure reads ~64-80px tall) -> adaptive 48-colour quantize with
    dithering OFF (cel-shaded clusters instead of Floyd-Steinberg noise) -> NEAREST
    x5 to 1080x1920. No 1080p intermediate, so provider detail is never resampled twice.

    Sprites: native square crop -> LANCZOS 64x64 (rd-flow-64's native grid) -> the same
    no-dither adaptive quantize -> centred on a 216x384 card -> NEAREST x5, so the
    character reference sits on the same 5x5 lattice as the scenes.
    """
    img = img.convert("RGB")
    if crop_bottom > 0 and img.height > crop_bottom * 2:
        img = img.crop((0, 0, img.width, img.height - crop_bottom))
    if sprite:
        side = min(img.size)
        left = (img.width - side) // 2
        top = (img.height - side) // 2
        small = img.crop((left, top, left + side, top + side)).resize(
            (SPRITE_SIZE, SPRITE_SIZE), Image.Resampling.LANCZOS)
        small = small.quantize(colors=ART_COLORS, method=Image.Quantize.MEDIANCUT,
                               dither=Image.Dither.NONE).convert("RGB")
        bg = BUBBLEGUM_PALETTE["sky_bot"]
        canvas = Image.new("RGB", (ART_GRID_W, ART_GRID_H),
                           (int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)))
        sprite_card = small.resize((ART_GRID_W, ART_GRID_W), Image.Resampling.NEAREST)
        canvas.paste(sprite_card, (0, (ART_GRID_H - ART_GRID_W) // 2))
        small = canvas
    else:
        small = _fit_vertical(img, ART_GRID_W, ART_GRID_H)
        small = small.quantize(colors=ART_COLORS, method=Image.Quantize.MEDIANCUT,
                               dither=Image.Dither.NONE).convert("RGB")
    return small.resize((OUT_W, OUT_H), Image.Resampling.NEAREST)


# Palettes for the offline draft renderer (no network, deterministic per seed).
DRAFT_PALETTES = (
    ("#1b1035", "#3d1b5e", "#7a2f8f", "#e0417a", "#ffb03a", "#fff3c4"),
    ("#07203a", "#0f4a5c", "#2f8f8a", "#ffd166", "#ef476f", "#f7f7ff"),
    ("#2a1030", "#5c1f4a", "#b03060", "#ff7a59", "#ffd23f", "#eef7ff"),
)


def _local_image(prompt: str, seed: int, width: int, height: int) -> Image.Image:
    """Deterministic offline pixel art for draft renders (tests/CI) - zero network.

    Same prompt + seed always paints the same frame, so a draft build is
    reproducible and can never stall on a provider queue.
    """
    digest = hashlib.sha256(f"{prompt}|{int(seed)}".encode("utf-8")).digest()
    rng = random.Random(int.from_bytes(digest[:8], "big"))
    palette = DRAFT_PALETTES[digest[8] % len(DRAFT_PALETTES)]
    w, h = max(32, int(width)), max(32, int(height))
    img = Image.new("RGB", (w, h), palette[0])
    draw = ImageDraw.Draw(img)
    horizon = int(h * (0.5 + 0.14 * (digest[9] / 255.0)))
    band_h = max(1, horizon // 4)
    for band in range(4):
        top = band * band_h
        draw.rectangle([0, top, w, min(horizon, top + band_h)], fill=palette[min(band, 2)])
    r = max(6, w // 9)
    cx = int(w * (0.22 + 0.56 * (digest[10] / 255.0)))
    draw.ellipse([cx - r, horizon - 2 * r, cx + r, horizon], fill=palette[4])
    draw.rectangle([0, horizon, w, h], fill=palette[1])
    for i in range(5 + digest[11] % 4):
        bw = max(4, w // rng.randint(8, 18))
        bh = int((h - horizon) * rng.uniform(0.14, 0.55))
        bx = rng.randint(0, max(1, w - bw))
        draw.rectangle([bx, h - bh, bx + bw, h], fill=palette[2 + (i % 2)])
    body_w = max(8, w // 7)
    body_x = int(w * (0.28 + 0.44 * (digest[12] / 255.0)))
    body_top = int(h * (0.52 + 0.08 * (digest[13] / 255.0)))
    draw.rectangle([body_x - body_w // 2, body_top, body_x + body_w // 2, h - h // 12],
                   fill=palette[5])
    draw.ellipse([body_x - body_w // 2, body_top - body_w, body_x + body_w // 2, body_top + 4],
                 fill=palette[5])
    return img




def _image_from_response(res: requests.Response) -> Image.Image:
    """Cloudflare returns {"result":{"image": "<base64>"}}; be liberal about variants."""
    ctype = (res.headers.get("content-type") or "").lower()
    if ctype.startswith("image/"):
        return Image.open(io.BytesIO(res.content))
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
        return Image.open(io.BytesIO(bytes(payload)))
    if isinstance(payload, str) and payload.strip():
        raw = payload.split(",", 1)[-1] if payload.startswith("data:") else payload
        return Image.open(io.BytesIO(base64.b64decode(raw)))
    raise RuntimeError("provider returned no image bytes")


def _cloudflare_image(prompt: str, seed: int, width: int, height: int,
                      account: str, token: str) -> Image.Image:
    res = requests.post(
        CF_URL.format(account=account),
        headers={"Authorization": f"Bearer {token}"},
        json={"prompt": f"{prompt}. {STYLE_SUFFIX}", "seed": int(seed), "steps": 4},
        timeout=(10, HTTP_READ_TIMEOUT),
    )
    if res.status_code != 200:
        raise RuntimeError(f"HTTP {res.status_code}: {(res.text or '')[:240]}")
    return _image_from_response(res)


def _gradio_image(prompt: str, seed: int, width: int, height: int) -> Image.Image:
    """Retro-Diffusion/rd-flow-64 HF Space, introspected so API renames don't break us."""
    from gradio_client import Client

    try:
        client = Client(GRADIO_SPACE, verbose=False, httpx_kwargs={"timeout": GRADIO_TIMEOUT})
    except TypeError:  # older gradio_client has no httpx_kwargs
        client = Client(GRADIO_SPACE, verbose=False)
    try:
        api = client.view_api(return_format="dict", print_info=False) or {}
    except Exception as e:
        raise RuntimeError(f"HF Space {GRADIO_SPACE} unreachable: {e!r}"[:300]) from e
    for name, spec in (api.get("named_endpoints") or {}).items():
        params = spec.get("parameters") or []
        names = [str(p.get("parameter_name") or p.get("label") or "").lower() for p in params]
        if not any("prompt" in n for n in names):
            continue
        kwargs = {}
        for n in names:
            if "prompt" in n:
                kwargs[n] = f"{prompt}, {STYLE_SUFFIX}"
            elif "seed" in n:
                kwargs[n] = int(seed)
            elif "width" in n:
                kwargs[n] = int(width)
            elif "height" in n:
                kwargs[n] = int(height)
        try:
            result = client.predict(api_name=name, **kwargs)
        except Exception as e:
            raise RuntimeError(f"HF Space {GRADIO_SPACE} {name} failed: {e!r}"[:300]) from e
        for item in (result if isinstance(result, (list, tuple)) else [result]):
            path = item.get("path") if isinstance(item, dict) else item
            if isinstance(path, str) and os.path.exists(path):
                with Image.open(path) as im:
                    return im.convert("RGB").copy()
    raise RuntimeError("Retro-Diffusion space did not return an image")


def _art_providers():
    """The only two allowed visual sources: Cloudflare flux-1-schnell, then rd-flow-64."""
    load_dotenv(override=True)
    account = os.getenv("CF_ACCOUNT_ID", "").strip()
    token = os.getenv("CF_API_TOKEN", "").strip()
    providers = []
    if account and token:
        providers.append(("cloudflare",
                          lambda p, s, w, h: _cloudflare_image(p, s, w, h, account, token)))
    if not _env_flag("PIXEL_ART_DISABLE_RETRO"):
        providers.append(("retro-diffusion", _gradio_image))
    return providers


def generate_pixel_art(prompt: str, seed: int, out_png: str,
                       width: int = 576, height: int = 1024,
                       prefer_local: bool = False, sprite: bool = False) -> dict:
    """Paint one 1080x1920 Dead Cells-style pixel-art frame from `prompt`.

    Visual sources are exclusively Cloudflare Workers AI flux-1-schnell (needs
    CF_ACCOUNT_ID + CF_API_TOKEN) and the Retro-Diffusion/rd-flow-64 HF Space.
    There is no photo, stock, scraped or web-image fallback: if both models fail
    this returns ok=False with the provider errors. Art is LANCZOS-downsampled to
    a 216x384 scene grid (64x64 for `sprite=True`) and quantized to 48 adaptive
    colours with dithering disabled, then nearest-upscaled to 1080x1920 so
    shading stays in crisp cel-shaded clusters. `prefer_local=True` paints the
    deterministic offline draft frame (instant, no network) for draft builds and CI.
    Returns {ok, path, provider, seed} or {ok: False, error}.
    """
    prompt = " ".join(str(prompt or "").split())
    if not prompt:
        return {"ok": False, "error": "Empty pixel-art prompt", "path": out_png, "seed": seed}
    seed = int(seed or 1)
    if prefer_local:
        try:
            draft = _pixel_grid(_local_image(prompt, seed, int(width), int(height)), sprite=sprite)
            os.makedirs(os.path.dirname(os.path.abspath(out_png)) or ".", exist_ok=True)
            draft.save(out_png, format="PNG", optimize=True)
            return {"ok": True, "path": out_png, "provider": "local-draft", "seed": seed}
        except Exception as e:
            print(f"[pixel_engine] local draft art failed: {e}", flush=True)
    errors = []
    for name, fn in _art_providers():
        try:
            img = fn(prompt, seed, int(width), int(height))
            final = _pixel_grid(img, sprite=sprite)
            os.makedirs(os.path.dirname(os.path.abspath(out_png)) or ".", exist_ok=True)
            final.save(out_png, format="PNG", optimize=True)
            return {"ok": True, "path": out_png, "provider": name, "seed": seed}
        except Exception as e:
            print(f"[pixel_engine] {name} pixel art failed: {e}", flush=True)
            errors.append(f"{name}: {e}")
    return {
        "ok": False,
        "path": out_png,
        "seed": seed,
        "error": (
            "All AI pixel-art providers failed. Add a free Cloudflare Workers AI Account ID "
            "and API Token in Settings (or CF_ACCOUNT_ID / CF_API_TOKEN in .env) for the "
            "primary flux-1-schnell path, or leave Retro-Diffusion/rd-flow-64 enabled "
            "(PIXEL_ART_DISABLE_RETRO unset). Photo/stock fallbacks were removed. Tried: "
            + " | ".join(errors)
            + f" (per-request read timeout {HTTP_READ_TIMEOUT:.0f}s; override with "
              "PIXEL_ART_HTTP_TIMEOUT / PIXEL_ART_GRADIO_TIMEOUT)"
        ),
    }



def _camera_motion_filter(camera: str, frames: int, fast: bool = False) -> str:
    """Subtle Ken-Burns camera over the painted 1080x1920 frame.

    Every move is deliberately restrained: a 1.04-1.06x slow push, a matching slow
    pull-out, or a 1.04x pan. `shake` is no longer a full-frame shake - it is a 2px
    micro-tremor that decays inside 0.25s on top of a clean push-in, so impacts read
    as weight instead of a broken screen.

    `fast` (draft renders) runs the camera move on the half-size frame and doubles the result
    back up with a nearest scale: pixel art is blocky, so it looks the same for a quarter of
    the zoompan cost, and the delivered clip stays exactly 1080x1920.
    """
    frames = max(2, int(frames))
    up_w, up_h = (OUT_W, OUT_H) if fast else (OUT_W * 2, OUT_H * 2)
    cx = "iw/2-(iw/zoom/2)"
    cy = "ih/2-(ih/zoom/2)"
    camera = str(camera or "zoom_in").lower()
    if camera == "zoom_out":
        z = f"max(1.06-{0.06 / frames:.6f}*on,1.0)"
        x, y = cx, cy
    elif camera == "pan_left":
        z = "1.04"
        x = f"(iw-iw/zoom)*(1-on/{frames})"
        y = cy
    elif camera == "shake":
        # 2px at 1080x1920 == 4px on the 2160x3840 zoompan canvas (1px on the half-size draft).
        tremor_px = 1 if fast else 4
        tremor_frames = max(1, min(frames, int(round(OUT_FPS * 0.25))))
        z = f"min(1.01+{0.03 / frames:.6f}*on,1.04)"
        x = f"{cx}+if(lt(on,{tremor_frames}),{tremor_px}*sin(on*2.4)*(1-on/{tremor_frames}),0)"
        y = f"{cy}+if(lt(on,{tremor_frames}),{tremor_px}*cos(on*3.1)*(1-on/{tremor_frames}),0)"
    elif camera == "pop":
        # Retired punch-in: a gentle 1.05x push keeps old projects clean.
        z = f"min(1+{0.05 / frames:.6f}*on,1.05)"
        x, y = cx, cy
    else:  # zoom_in
        z = f"min(1+{0.06 / frames:.6f}*on,1.06)"
        x, y = cx, cy
    if fast:
        # Pixel art survives a nearest 2x upscale untouched, so a draft camera move can run
        # zoompan on the half-size frame (4x cheaper) and double the result back up.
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
    """Animate one painted frame -> 1080x1920 / 60fps / yuv420p (tv) clip + keyframe."""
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

