"""CC0 isometric asset pack builder for the Bubblegum-16 Godot stage.

Reads the downloaded CC0 packs in ``shared/assets/cc0_*`` (Kenney Isometric
Miniature Dungeon / Library + Isometric Landscape + Isometric Plants, fetched
from OpenGameArt under CC0 1.0) and derives palette-pure PNGs consumed by
``godot_stage/StageAssets.gd``:

  * ``tiles_<biome>.png``   - 8x4 atlas of 40x30 isometric tiles (2:1 top
                              diamond + extruded, shaded side faces) built from
                              the real CC0 landscape tiles, snapped to
                              Bubblegum-16.
  * ``actor_<arch>.png``    - 4 frame columns x 8 direction rows (N, NE, E, SE,
                              S, SW, W, NW) of 40x54 frames (160x432 sheet).
  * ``creature_<kind>.png`` - 4 frame horizontal sheets for dedicated
                              non-human subjects (anglerfish, fish, quasar,
                              black_hole, rocket, submarine, ...).
  * ``manifest.json``       - pack provenance, CC0 licence and counts.

Usage:  python asset_pack.py
"""
import glob
import json
import math
import os
import random

from PIL import Image, ImageDraw

import pixel_engine as pe

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "shared", "assets")

PAL_HEX = list(pe.PALETTE)
PAL_RGB = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in PAL_HEX]
(BLACK, DARKRED, RED, ORANGE, GOLD, WHITE, PINK, HOTPINK,
 PURPLE, DEEPPURPLE, NAVY, SKY, LIME, GREEN, TEAL, DARKBLUE) = PAL_RGB

TILE_W, TILE_H, TILE_TOP, TILE_COLS, TILE_ROWS = 40, 30, 20, 8, 4

DIRS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
ACTOR_FW, ACTOR_FH = 40, 54

PACKS = [
    ("cc0_dungeon", "Isometric Miniature Dungeon (Kenney, CC0)",
     "https://opengameart.org/content/isometric-miniature-dungeon"),
    ("cc0_library", "Isometric Miniature Library (Kenney, CC0)",
     "https://opengameart.org/content/isometric-miniature-library"),
    ("cc0_landscape", "Isometric Landscape (Kenney, CC0)",
     "https://opengameart.org/content/isometric-landscape"),
    ("cc0_plants", "Isometric Plants Pack (CC0)",
     "https://opengameart.org/content/free-isometric-plants-pack"),
    ("cc0_city", "Isometric City (CC0)",
     "https://opengameart.org/content/isometric-city"),
]


def _dist2(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def snap_rgb(rgb):
    best = PAL_RGB[0]
    bd = 1 << 30
    for p in PAL_RGB:
        d = _dist2(p, rgb)
        if d < bd:
            bd, best = d, p
    return best


def snap_image(img, alpha_cut=28):
    """Nearest-colour quantise an RGBA image to the 16-colour Bubblegum-16 palette."""
    img = img.convert("RGBA")
    px = img.load()
    w, h = img.size
    cache = {}
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a < alpha_cut:
                px[x, y] = (0, 0, 0, 0)
                continue
            key = (r >> 3, g >> 3, b >> 3)
            c = cache.get(key)
            if c is None:
                c = snap_rgb((r, g, b))
                cache[key] = c
            px[x, y] = (c[0], c[1], c[2], 255 if a > 150 else 150)
    return img


def _rgba(col, a=255):
    return (col[0], col[1], col[2], a)


def _mix(a, b, t):
    return tuple(int(round(a[i] * (1.0 - t) + b[i] * t)) for i in range(3))


# --------------------------------------------------------------------------
# Isometric tilesets (real CC0 landscape tiles -> Bubblegum-16 atlas)
# --------------------------------------------------------------------------

BIOME_TILES = {
    # top, left face (shaded), right face (lit), accent
    "forest": (GREEN, TEAL, LIME, DARKBLUE),
    "alley": (NAVY, BLACK, DARKBLUE, SKY),
    "study": (PURPLE, DEEPPURPLE, HOTPINK, GOLD),
    "castle": (DEEPPURPLE, BLACK, DARKRED, HOTPINK),
    "dock": (ORANGE, DARKRED, GOLD, DEEPPURPLE),
}


def _procedural_cell(top, left, right, accent, variant=0):
    cell = Image.new("RGBA", (TILE_W, TILE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(cell)
    cx, hw, hh = TILE_W // 2, TILE_W // 2 - 1, TILE_TOP // 2
    top_pts = [(cx, 0), (cx + hw, hh), (cx, hh * 2), (cx - hw, hh)]
    l_pts = [(cx - hw, hh), (cx, hh * 2), (cx, hh * 2 + 8), (cx - hw, hh + 8)]
    r_pts = [(cx, hh * 2), (cx + hw, hh), (cx + hw, hh + 8), (cx, hh * 2 + 8)]
    d.polygon(l_pts, fill=_rgba(left))
    d.polygon(r_pts, fill=_rgba(right))
    d.polygon(top_pts, fill=_rgba(top))
    hi = _mix(top, WHITE, 0.35)
    lo = _mix(top, BLACK, 0.35)
    d.line([(cx - hw, hh), (cx, 0), (cx + hw, hh)], fill=_rgba(hi))
    d.line([(cx, hh * 2), (cx - hw, hh)], fill=_rgba(lo))
    d.line([(cx, hh * 2), (cx + hw, hh)], fill=_rgba(lo))
    rnd = random.Random(1000 + variant * 37 + sum(top))
    for _ in range(4 + variant % 3):
        px = cx + rnd.randint(-hw + 5, hw - 5)
        py = hh + rnd.randint(-hh + 5, hh - 5)
        if abs(px - cx) / max(1, hw) + abs(py - hh) / max(1, hh) < 0.85:
            d.point((px, py), fill=_rgba(accent))
    return cell


def _stats(im):
    small = im.convert("RGBA").resize((24, 16))
    px = small.load()
    n = 0
    r = g = b = 0.0
    green = blue = warm = sat = 0.0
    for y in range(16):
        for x in range(24):
            pr, pg, pb, pa = px[x, y]
            if pa < 50:
                continue
            n += 1
            r += pr
            g += pg
            b += pb
            mx, mn = max(pr, pg, pb), min(pr, pg, pb)
            if pg > pr * 1.04 and pg > pb * 1.15:
                green += 1.0
            if pb > pr * 1.10 and pb >= pg * 0.95:
                blue += 1.0
            if pr > pb * 1.15 and pr >= pg * 0.95:
                warm += 1.0
            if mx > 0:
                sat += (mx - mn) / float(mx)
    if n == 0:
        return {"green": 0, "blue": 0, "warm": 0, "grey": 1, "bright": 0.5, "n": 0}
    bright = (r + g + b) / (3.0 * 255.0 * n)
    return {"green": green / n, "blue": blue / n, "warm": warm / n,
            "grey": 1.0 - sat / n, "bright": bright, "n": n}


BIOME_SCORE = {
    "forest": lambda s: s["green"] * 2.4 + (1.0 - s["blue"]) * 0.4 - s["grey"] * 0.3,
    "alley": lambda s: s["grey"] * 1.9 + (0.4 - abs(s["bright"] - 0.36)) - s["green"] * 1.2,
    "study": lambda s: s["warm"] * 1.7 + s["grey"] * 0.5 - s["green"] * 0.8,
    "castle": lambda s: s["grey"] * 1.5 + (1.0 - s["bright"]) * 1.4 - s["green"] * 1.4,
    "dock": lambda s: s["blue"] * 2.3 + s["warm"] * 0.35 - s["green"] * 0.5,
}


def _tile_cell_from_cc0(im):
    im = im.convert("RGBA")
    bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    w, h = im.size
    target_h = TILE_H - 4
    target_w = max(4, min(TILE_W, int(round(w * target_h / float(max(1, h))))))
    im = im.resize((target_w, target_h), Image.LANCZOS)
    im = snap_image(im)
    cell = Image.new("RGBA", (TILE_W, TILE_H), (0, 0, 0, 0))
    cell.alpha_composite(im, ((TILE_W - target_w) // 2, TILE_H - target_h))
    return cell


def build_tilesets():
    srcs = []
    for path in sorted(glob.glob(os.path.join(ASSETS_DIR, "cc0_landscape", "PNG", "*.png"))):
        try:
            im = Image.open(path)
        except Exception:
            continue
        if im.size[0] < 48 or im.size[1] < 32:
            continue
        srcs.append((path, im))
    stats = []
    for path, im in srcs:
        st = _stats(im)
        if st["n"] > 200:
            stats.append((path, im, st))
    built = {}
    for biome in ("alley", "study", "forest", "castle", "dock"):
        scoref = BIOME_SCORE[biome]
        ranked = sorted(stats, key=lambda t: -scoref(t[2]))
        atlas = Image.new("RGBA", (TILE_W * TILE_COLS, TILE_H * TILE_ROWS), (0, 0, 0, 0))
        picked = 0
        used = set()
        for r in range(TILE_ROWS):
            for c in range(TILE_COLS):
                idx = r * TILE_COLS + c
                cell = None
                while picked < len(ranked):
                    cand = ranked[picked]
                    picked += 1
                    if cand[0] in used:
                        continue
                    used.add(cand[0])
                    cell = _tile_cell_from_cc0(cand[1])
                    break
                if cell is None:
                    top, left, right, acc = BIOME_TILES[biome]
                    cell = _procedural_cell(top, left, right, acc, idx)
                atlas.alpha_composite(cell, (c * TILE_W, r * TILE_H))
        out = os.path.join(ASSETS_DIR, "tiles_%s.png" % biome)
        atlas.save(out)
        built[biome] = {"src_tiles": len(used), "atlas": list(atlas.size),
                        "png": os.path.basename(out)}
    return built


# --------------------------------------------------------------------------
# 8-way directional actor sheets (4-frame walk cycle per direction)
# --------------------------------------------------------------------------

ARCH_LOOK = {
    "detective": {"coat": 0.88, "hat": "brim", "hair": DARKBLUE, "coat_fix": None},
    "shadow_figure": {"coat": 1.0, "hat": "top", "hair": DEEPPURPLE, "coat_fix": DEEPPURPLE},
    "scientist": {"coat": 0.74, "hat": "none", "hair": SKY, "coat_fix": WHITE},
    "soldier": {"coat": 0.80, "hat": "helm", "hair": NAVY, "coat_fix": None},
    "king": {"coat": 1.0, "hat": "crown", "hair": GOLD, "coat_fix": None},
    "civilian": {"coat": 0.66, "hat": "none", "hair": DARKRED, "coat_fix": None},
}

# direction index -> (facing_x, front_ness)
DIR_VIEW = {
    0: (0, -1.0), 1: (1, -0.55), 2: (1, 0.0), 3: (1, 0.6),
    4: (0, 1.0), 5: (-1, 0.6), 6: (-1, 0.0), 7: (-1, -0.55),
}


def _hex_rgb(h, fallback=SKY):
    h = str(h or "").strip()
    if len(h) == 7 and h.startswith("#"):
        try:
            return (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))
        except Exception:
            return fallback
    return fallback


def _actor_colors(arch, spec):
    look = ARCH_LOOK.get(arch, ARCH_LOOK["civilian"])
    prim = snap_rgb(_hex_rgb(spec.get("primary"), SKY))
    sec = snap_rgb(_hex_rgb(spec.get("secondary"), DARKBLUE))
    acc = snap_rgb(_hex_rgb(spec.get("accent"), GOLD))
    coat = look["coat_fix"] or prim
    hat = DEEPPURPLE if arch == "shadow_figure" else sec
    return {
        "coat": coat, "trim": acc, "legs": sec, "boot": BLACK,
        "hat": hat, "hair": look["hair"], "skin": DEEPPURPLE if arch == "shadow_figure" else PINK,
        "eye": acc if arch == "shadow_figure" else BLACK,
        "dark": BLACK, "acc": acc, "sec": sec, "prim": prim,
    }


def _draw_actor(frame, arch, c, dir_idx, f):
    d = ImageDraw.Draw(frame)
    facing, front = DIR_VIEW[dir_idx]
    look = ARCH_LOOK.get(arch, ARCH_LOOK["civilian"])
    step = (0, 1, 0, -1)[f]
    bob = (0, -1, 0, -1)[f]
    cx = 20

    def R(x0, y0, x1, y1, col):
        if x0 > x1:
            x0, x1 = x1, x0
        if y0 > y1:
            y0, y1 = y1, y0
        d.rectangle([x0, y0, x1, y1], fill=_rgba(col))

    stride = int(round(facing * step * 2)) if facing != 0 else 0
    # ---- legs & boots (walk cycle) ----
    leg_top = 41 + bob
    if look["coat"] >= 0.86 and arch != "king":
        R(cx - 6 + stride, 48, cx - 2 + stride, 52, c["boot"])
        R(cx + 2 - stride, 48, cx + 6 - stride, 52, c["boot"])
    else:
        lx_l, lx_r = cx - 6 + stride, cx + 2 - stride
        R(lx_l, leg_top, lx_l + 3, 51, c["legs"])
        R(lx_r, leg_top, lx_r + 3, 51, c["legs"])
        R(lx_l - 1, 50, lx_l + 4, 52, c["boot"])
        R(lx_r - 1, 50, lx_r + 4, 52, c["boot"])
        if step > 0:
            R(lx_l + 1, leg_top, lx_l + 2, 49, c["dark"])

    # ---- torso / coat ----
    top = 24 + bob
    if arch == "king":
        cw = 10 if facing == 0 else 9
        R(cx - cw, top + 1, cx + cw, 53, c["sec"])
        R(cx - 7, top + 2, cx + 7, 50, c["coat"])
        R(cx - 7, 44, cx + 7, 45, c["trim"])
        R(cx - 4, 46, cx + 4, 52, c["sec"])
    elif look["coat"] >= 0.86:
        R(cx - 7, top, cx + 7, 42, c["coat"])
        R(cx - 8, 42, cx + 8, 49, c["coat"])
        R(cx - 3, top, cx + 3, 46, c["sec"] if arch == "detective" else c["coat"])
        if arch == "detective":
            R(cx - 6, top, cx + 6, top + 2, c["trim"])
            R(cx - 8, 46, cx + 8, 47, c["dark"])
    elif arch == "soldier":
        R(cx - 9, top, cx + 9, top + 4, c["sec"])
        R(cx - 7, top + 1, cx + 7, 43, c["coat"])
        R(cx - 5, top + 3, cx + 5, 40, c["sec"])
        R(cx - 1, top + 3, cx + 1, 40, c["acc"])
    else:
        R(cx - 7, top, cx + 7, 42 if arch != "scientist" else 45, c["coat"])
        R(cx - 7, 40, cx + 7, 41, c["sec"])
        R(cx - 1, 40, cx + 1, 41, c["acc"])
        if arch == "scientist":
            R(cx - 7, 41, cx + 7, 45, WHITE)
            R(cx - 2, top + 3, cx + 2, top + 8, c["acc"])

    # ---- arms (swing opposite to legs) ----
    arm_sw = -stride
    arm_y0 = top + 2
    R(cx - 10 + arm_sw, arm_y0, cx - 8 + arm_sw, arm_y0 + 12, c["coat"])
    R(cx + 8 + arm_sw, arm_y0, cx + 10 + arm_sw, arm_y0 + 12, c["coat"])
    R(cx - 10 + arm_sw, arm_y0 + 12, cx - 8 + arm_sw, arm_y0 + 14, c["skin"])
    R(cx + 8 + arm_sw, arm_y0 + 12, cx + 10 + arm_sw, arm_y0 + 14, c["skin"])

    # ---- head ----
    hy = 13 + bob
    sx = facing if (facing != 0 and abs(front) < 0.9) else 0
    R(cx - 6 + sx, hy, cx + 6 + sx, hy + 10, c["skin"])
    if front > 0.3:
        R(cx - 4 + sx, hy, cx + 4 + sx, hy + 3, c["hair"])
        if front < 0.9:
            R(cx - 2 + facing * 2, hy + 5, cx - 1 + facing * 2, hy + 6, c["eye"])
            R(cx + 1 + facing * 2, hy + 5, cx + 2 + facing * 2, hy + 6, c["eye"])
            R(cx - 3 + facing * 3, hy + 8, cx - 2 + facing * 3, hy + 8, c["dark"])
        else:
            R(cx - 3, hy + 5, cx - 2, hy + 6, c["eye"])
            R(cx + 2, hy + 5, cx + 3, hy + 6, c["eye"])
            R(cx - 1, hy + 8, cx + 1, hy + 8, c["dark"])
    elif abs(front) <= 0.1 and facing != 0:
        # side profile: hair at the back, nose bump, one eye
        R(cx - facing * 4, hy, cx - facing * 2, hy + 4, c["hair"])
        R(cx + facing * 5, hy + 4, cx + facing * 6, hy + 7, c["skin"])
        ex = cx + facing * 2
        R(ex, hy + 4, ex, hy + 5, c["eye"])
        R(cx - facing, hy + 7, cx + facing, hy + 8, c["dark"])
    else:
        # back views: hair covers the head; 3/4 back shows a cheek pixel
        R(cx - 6, hy, cx + 6, hy + 6, c["hair"])
        if front > -0.9:
            R(cx + facing * 5, hy + 5, cx + facing * 6, hy + 8, c["skin"])

    # ---- hats / hair silhouettes ----
    hat = look["hat"]
    if hat == "brim":
        R(cx - 10 + sx, hy - 1, cx + 10 + sx, hy + 1, c["hat"])
        R(cx - 6 + sx, hy - 6, cx + 6 + sx, hy - 2, c["hat"])
        R(cx - 6 + sx, hy - 3, cx + 6 + sx, hy - 3, c["trim"])
    elif hat == "top":
        R(cx - 8 + sx, hy - 1, cx + 8 + sx, hy + 1, c["hat"])
        R(cx - 5 + sx, hy - 10, cx + 5 + sx, hy - 2, c["hat"])
        R(cx - 5 + sx, hy - 4, cx + 5 + sx, hy - 4, c["acc"])
    elif hat == "helm":
        R(cx - 7, hy - 3, cx + 7, hy + 2, c["sec"])
        R(cx - 7, hy + 1, cx + 7, hy + 2, c["trim"])
        R(cx - 1, hy - 5, cx + 1, hy - 3, c["trim"])
    elif hat == "crown":
        R(cx - 7, hy - 4, cx + 7, hy - 1, GOLD)
        for kx in (-7, -3, 0, 3, 7):
            R(cx + kx - 1, hy - 7, cx + kx + 1, hy - 4, GOLD)
        R(cx - 1, hy - 4, cx + 1, hy - 3, HOTPINK)
    elif arch == "scientist":
        R(cx - 4 + sx, hy + 3, cx + 4 + sx, hy + 4, c["acc"])
        R(cx - 3 + sx, hy + 3, cx - 3 + sx, hy + 3, c["dark"])
        R(cx + 3 + sx, hy + 3, cx + 3 + sx, hy + 3, c["dark"])

    if arch == "shadow_figure" and front > 0.3 and front < 0.9:
        R(cx - 2 + facing * 2, hy + 5, cx - 1 + facing * 2, hy + 6, c["eye"])
        R(cx + 1 + facing * 2, hy + 5, cx + 2 + facing * 2, hy + 6, c["eye"])


def build_actor_sheet(arch, spec):
    sheet = Image.new("RGBA", (ACTOR_FW * 4, ACTOR_FH * len(DIRS)), (0, 0, 0, 0))
    c = _actor_colors(arch, spec)
    for di in range(len(DIRS)):
        for f in range(4):
            fr = Image.new("RGBA", (ACTOR_FW, ACTOR_FH), (0, 0, 0, 0))
            _draw_actor(fr, arch, c, di, f)
            fr = snap_image(fr)
            sheet.alpha_composite(fr, (f * ACTOR_FW, di * ACTOR_FH))
    return sheet


ACTOR_SPECS = {
    "detective": {"primary": "#234975", "secondary": "#68aed4", "accent": "#ffd100"},
    "shadow_figure": {"primary": "#430067", "secondary": "#ff2674", "accent": "#bfff3c"},
    "scientist": {"primary": "#fafdff", "secondary": "#68aed4", "accent": "#ffd100"},
    "soldier": {"primary": "#234975", "secondary": "#68aed4", "accent": "#ffd100"},
    "king": {"primary": "#94216a", "secondary": "#ff2674", "accent": "#ffd100"},
    "civilian": {"primary": "#ff80a4", "secondary": "#234975", "accent": "#68aed4"},
}


def build_actors():
    out = {}
    for arch, spec in ACTOR_SPECS.items():
        sheet = build_actor_sheet(arch, spec)
        path = os.path.join(ASSETS_DIR, "actor_%s.png" % arch)
        sheet.save(path)
        out[arch] = {"png": os.path.basename(path), "sheet": list(sheet.size),
                     "dirs": list(DIRS), "frames": 4}
    return out


# --------------------------------------------------------------------------
# Dedicated non-human subjects (4-frame horizontal sheets)
# --------------------------------------------------------------------------

def _frame(w, h):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def _ell(d, cx, cy, rx, ry, col, a=255):
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=_rgba(col, a))


def _tri(d, pts, col, a=255):
    d.polygon(pts, fill=_rgba(col, a))


def _line(d, pts, col, width=1, a=255):
    d.line(pts, fill=_rgba(col, a), width=width)


def _draw_fish(im, fidx, c1, c2, eye_col=BLACK):
    d = ImageDraw.Draw(im)
    wy = (0, -1, 0, 1)[fidx]
    _tri(d, [(3, 6 + wy), (1, 2 + wy), (6, 6)], c2)
    _tri(d, [(3, 6 - wy), (1, 10 + wy), (6, 6)], c2)
    _ell(d, 11, 6, 6, 4, c1)
    _ell(d, 12, 7, 4, 2, c2)
    _ell(d, 15, 4, 1, 1, eye_col)
    d.point((14, 3), fill=_rgba(WHITE))


def _frame_fish(f):
    im, _ = _frame(20, 12)
    _draw_fish(im, f, SKY, NAVY)
    return im


def _frame_angler(f):
    im, d = _frame(64, 44)
    wob = (0, 1, 2, 1)[f]
    jaw = (0, 2, 3, 1)[f]
    # tail fin
    _tri(d, [(8, 24 + wob), (2, 16 + wob), (7, 24), (2, 32 - wob)], PURPLE)
    _tri(d, [(9, 24 + wob), (5, 21 + wob), (9, 26)], HOTPINK)
    # body
    _ell(d, 32, 25, 20, 15, DEEPPURPLE)
    _ell(d, 29, 31, 14, 8, PURPLE)
    _ell(d, 25, 22, 9, 5, HOTPINK, 170)
    for sp in ((22, 19), (30, 17), (38, 23), (24, 30), (35, 33)):
        _ell(d, sp[0], sp[1], 2, 2, LIME)
    # jaw + teeth
    _tri(d, [(43, 27), (62, 30 + jaw), (43, 37)], DARKRED)
    _tri(d, [(43, 28), (60, 30 + jaw), (43, 33)], BLACK)
    for tx in range(45, 60, 3):
        _tri(d, [(tx, 29 + int((tx - 45) * jaw / 15)), (tx + 2, 29 + int((tx - 45) * jaw / 15)), (tx + 1, 34 + int((tx - 45) * jaw / 15))], WHITE)
    # eye
    _ell(d, 43, 20, 3, 3, WHITE)
    _ell(d, 44, 20, 1, 2, BLACK)
    # glowing lure stalk
    tip_x = 56 - wob * 2
    tip_y = 7 + wob
    _line(d, [(37, 12), (44, 6), (50, 5), (tip_x, tip_y)], NAVY, 2)
    _ell(d, tip_x, tip_y, 5, 5, LIME, 70)
    _ell(d, tip_x, tip_y, 3, 3, LIME)
    _ell(d, tip_x, tip_y, 1, 1, WHITE)
    # fins
    _tri(d, [(26, 38), (22, 43), (32, 39)], PURPLE)
    _tri(d, [(34, 38), (38, 43), (40, 36)], PURPLE)
    return im


def _frame_shark(f):
    im, d = _frame(44, 24)
    wob = (0, 1, 2, 1)[f]
    _tri(d, [(6, 12 + wob), (1, 5 + wob), (8, 12), (1, 19 - wob)], NAVY)
    _ell(d, 23, 12, 16, 7, SKY)
    _ell(d, 22, 16, 12, 3, WHITE)
    _tri(d, [(20, 6), (26, 1 + wob), (29, 7)], NAVY)
    _ell(d, 34, 14, 6, 3, WHITE)
    for tx in range(32, 38, 2):
        d.point((tx, 14), fill=_rgba(NAVY))
    _ell(d, 35, 9, 1, 1, BLACK)
    return im


def _frame_whale(f):
    im, d = _frame(72, 36)
    wob = (0, 1, 2, 1)[f]
    _tri(d, [(10, 18 + wob), (2, 6 + wob), (12, 17), (2, 30 - wob)], NAVY)
    _ell(d, 38, 19, 26, 13, NAVY)
    _ell(d, 36, 25, 22, 7, SKY)
    _ell(d, 40, 24, 18, 5, WHITE)
    for gx in range(26, 56, 4):
        d.point((gx, 27), fill=_rgba(NAVY))
    _ell(d, 59, 22, 8, 3, SKY)
    _ell(d, 57, 15, 2, 2, WHITE)
    _ell(d, 58, 15, 1, 1, BLACK)
    _tri(d, [(34, 26), (26, 35), (40, 28)], NAVY)
    return im


def _frame_jelly(f):
    im, d = _frame(28, 36)
    pulse = (0, 1, 2, 1)[f]
    _ell(d, 14, 14, 10 - pulse, 8 + pulse // 2, HOTPINK, 90)
    _ell(d, 14, 13, 9 - pulse, 7, PINK)
    _ell(d, 14, 12, 6, 4, HOTPINK)
    _ell(d, 11, 10, 2, 2, WHITE)
    _ell(d, 18, 13, 2, 2, WHITE)
    for i, tx in enumerate((7, 11, 15, 19, 23)):
        wob = int(round(math.sin(f * 1.6 + i * 1.1) * 2))
        _line(d, [(tx, 20), (tx + wob, 26), (tx - wob, 32)], HOTPINK, 1, 220)
    return im


def _frame_octopus(f):
    im, d = _frame(40, 36)
    wob = (0, 1, 0, -1)[f]
    _ell(d, 20, 15, 11, 10, PURPLE)
    _ell(d, 20, 18, 8, 6, HOTPINK)
    _ell(d, 15, 14, 2, 3, WHITE)
    _ell(d, 25, 14, 2, 3, WHITE)
    _ell(d, 15, 15, 1, 1, BLACK)
    _ell(d, 25, 15, 1, 1, BLACK)
    for i, tx in enumerate((8, 13, 19, 26, 32)):
        a = wob * (1 if i % 2 == 0 else -1)
        _line(d, [(tx, 24), (tx + a * 2, 29), (tx - a, 34)], PURPLE, 2)
        _ell(d, tx - a, 34, 1, 1, LIME)
    return im


def _frame_turtle(f):
    im, d = _frame(36, 24)
    wob = (0, 1, 0, -1)[f]
    _ell(d, 16, 13, 12, 8, GREEN)
    _ell(d, 16, 12, 10, 6, LIME)
    for sx, sy in ((10, 10), (16, 8), (22, 10), (13, 15), (19, 15)):
        _ell(d, sx, sy, 2, 1, GREEN)
    _ell(d, 30, 12 + wob, 4, 3, SKY)
    _ell(d, 32, 11 + wob, 1, 1, BLACK)
    _tri(d, [(8, 15), (3, 22 + wob), (12, 19)], SKY)
    _tri(d, [(20, 17), (24, 23 - wob), (26, 16)], SKY)
    return im


def _frame_submarine(f):
    im, d = _frame(56, 28)
    bob = (0, 1, 0, -1)[f]
    _ell(d, 27, 16 + bob, 21, 8, GOLD)
    _ell(d, 27, 18 + bob, 19, 5, ORANGE)
    _tri(d, [(14, 9 + bob), (26, 9 + bob), (22, 4 + bob)], DARKRED)
    _line(d, [(24, 9 + bob), (24, 3 + bob), (28, 3 + bob)], RED, 2)
    for px_ in (16, 24, 32):
        _ell(d, px_, 15 + bob, 3, 3, NAVY)
        _ell(d, px_, 15 + bob, 2, 2, SKY)
        d.point((px_, 14 + bob), fill=_rgba(WHITE))
    # propeller
    _tri(d, [(48, 12 + bob), (54, 8 + bob), (53, 16 + bob)], RED)
    _tri(d, [(48, 20 + bob), (54, 24 + bob), (53, 16 + bob)], RED)
    _line(d, [(6, 16 + bob), (2, 13 + bob)], SKY)
    _line(d, [(6, 16 + bob), (1, 17 + bob)], SKY)
    return im


def _frame_rocket(f):
    im, d = _frame(32, 52)
    fl = (0, 1, 2, 1)[f]
    # flame
    _tri(d, [(16, 40), (11 - fl, 50), (16, 46 + fl)], GOLD)
    _tri(d, [(16, 41), (14, 48 + fl), (18 + fl, 47)], ORANGE)
    # fins
    _tri(d, [(9, 28), (4, 42), (11, 38)], RED)
    _tri(d, [(23, 28), (28, 42), (21, 38)], RED)
    # body
    _ell(d, 16, 22, 7, 16, WHITE)
    _tri(d, [(16, 1), (9, 16), (23, 16)], HOTPINK)
    _ell(d, 16, 22, 5, 4, SKY)
    _ell(d, 16, 22, 3, 3, NAVY)
    _line(d, [(16, 34), (16, 42)], NAVY, 2)
    _line(d, [(12, 36), (20, 36)], RED, 2)
    return im


def _frame_satellite(f):
    im, d = _frame(40, 28)
    bob = (0, 1, 0, -1)[f]
    _ell(d, 20, 14 + bob, 5, 5, GOLD)
    _ell(d, 20, 14 + bob, 2, 2, ORANGE)
    for sx in (3, 30):
        d.rectangle([sx, 10 + bob, sx + 7, 18 + bob], fill=_rgba(SKY))
        d.rectangle([sx, 10 + bob, sx + 7, 18 + bob], outline=_rgba(NAVY))
        _line(d, [(sx + 2, 10 + bob), (sx + 2, 18 + bob)], NAVY)
        _line(d, [(sx + 5, 10 + bob), (sx + 5, 18 + bob)], NAVY)
        _line(d, [(sx, 14 + bob), (sx + 7, 14 + bob)], NAVY)
    _line(d, [(9, 14 + bob), (15, 14 + bob)], NAVY)
    _line(d, [(25, 14 + bob), (30, 14 + bob)], NAVY)
    _line(d, [(20, 9 + bob), (20, 4 + bob)], WHITE)
    _ell(d, 20, 3 + bob, 2, 1, HOTPINK)
    return im


def _frame_star(f):
    im, d = _frame(16, 16)
    k = (1, 2, 1, 0)[f]
    _ell(d, 8, 8, 6 + k, 6 + k, GOLD, 70)
    _line(d, [(8, 1), (8, 15)], GOLD)
    _line(d, [(1, 8), (15, 8)], GOLD)
    _line(d, [(4, 4), (12, 12)], ORANGE)
    _line(d, [(12, 4), (4, 12)], ORANGE)
    _ell(d, 8, 8, 2 + (k > 0), 2 + (k > 0), WHITE)
    return im


def _frame_comet(f):
    im, d = _frame(28, 18)
    wob = (0, 1, 0, -1)[f]
    _tri(d, [(22, 9), (1, 3 + wob), (8, 9), (1, 15 - wob)], HOTPINK, 200)
    _tri(d, [(22, 9), (6, 6 + wob), (10, 9), (6, 12 - wob)], GOLD, 220)
    _ell(d, 22, 9, 4, 4, WHITE)
    _ell(d, 22, 9, 2, 2, GOLD)
    return im


def _frame_quasar(f):
    im, d = _frame(64, 64)
    ang = f * math.pi / 4.0
    # accretion disk rings
    _ell(d, 32, 32, 28, 12, DEEPPURPLE, 150)
    _ell(d, 32, 32, 24, 10, PURPLE, 190)
    _ell(d, 32, 32, 19, 8, HOTPINK, 210)
    _ell(d, 32, 32, 13, 5, ORANGE, 230)
    _ell(d, 32, 32, 8, 3, GOLD)
    # orbiting hot spots
    for k in range(3):
        a = ang + k * 2.094
        hx = int(32 + math.cos(a) * 21)
        hy = int(32 + math.sin(a) * 8.5)
        _ell(d, hx, hy, 2, 2, WHITE)
    # bright core
    _ell(d, 32, 32, 7, 7, GOLD, 110)
    _ell(d, 32, 32, 4, 4, WHITE)
    _ell(d, 32, 32, 2, 2, WHITE)
    return im


def _frame_black_hole(f):
    im, d = _frame(64, 64)
    ang = f * math.pi / 4.0
    # bright accretion ring then event horizon hole
    _ell(d, 32, 32, 26, 24, DEEPPURPLE, 180)
    _ell(d, 32, 32, 23, 21, PURPLE, 220)
    _ell(d, 32, 32, 20, 18, HOTPINK, 240)
    _ell(d, 32, 32, 17, 15, ORANGE, 230)
    for k in range(4):
        a = ang + k * 1.571
        hx = int(32 + math.cos(a) * 22)
        hy = int(32 + math.sin(a) * 20)
        _ell(d, hx, hy, 2, 2, GOLD)
    # lensed photon ring arc
    _line(d, [(14, 20), (22, 11), (32, 8), (42, 11), (50, 20)], GOLD, 1, 220)
    _ell(d, 32, 32, 15, 13, BLACK)
    _ell(d, 32, 32, 12, 10, BLACK)
    return im


def _frame_planet(f):
    im, d = _frame(48, 48)
    # tilted ring behind
    _ell(d, 24, 26, 22, 7, LIME, 110)
    _ell(d, 24, 24, 16, 16, TEAL)
    _ell(d, 24, 24, 15, 15, SKY)
    # rotating continents
    for k in range(3):
        a = f * 1.5708 + k * 2.094
        cx_ = int(24 + math.cos(a) * 9)
        cy_ = int(24 + math.sin(a) * 6)
        _ell(d, cx_, cy_, 4, 3, GREEN)
        _ell(d, cx_ + 1, cy_ - 1, 2, 1, LIME)
    _ell(d, 19, 18, 4, 3, WHITE, 150)
    _ell(d, 21, 16, 2, 1, WHITE)
    # front half of ring
    _line(d, [(3, 28), (12, 33), (24, 35), (36, 33), (45, 28)], LIME, 1, 210)
    _line(d, [(8, 31), (24, 37), (40, 31)], GOLD, 1, 160)
    return im


CREATURE_SHEETS = {
    "anglerfish": (64, 44, _frame_angler),
    "fish": (20, 12, _frame_fish),
    "shark": (44, 24, _frame_shark),
    "whale": (72, 36, _frame_whale),
    "jellyfish": (28, 36, _frame_jelly),
    "octopus": (40, 36, _frame_octopus),
    "turtle": (36, 24, _frame_turtle),
    "submarine": (56, 28, _frame_submarine),
    "rocket": (32, 52, _frame_rocket),
    "satellite": (40, 28, _frame_satellite),
    "star": (16, 16, _frame_star),
    "comet": (28, 18, _frame_comet),
    "quasar": (64, 64, _frame_quasar),
    "black_hole": (64, 64, _frame_black_hole),
    "planet": (48, 48, _frame_planet),
}


def build_creatures():
    out = {}
    for kind, (fw, fh, fn) in CREATURE_SHEETS.items():
        sheet = Image.new("RGBA", (fw * 4, fh), (0, 0, 0, 0))
        for f in range(4):
            fr = fn(f)
            fr = snap_image(fr)
            sheet.alpha_composite(fr, (f * fw, 0))
        snap = snap_image(sheet)
        path = os.path.join(ASSETS_DIR, "creature_%s.png" % kind)
        snap.save(path)
        out[kind] = {"png": os.path.basename(path), "frame": [fw, fh], "frames": 4}
    return out


# --------------------------------------------------------------------------
# Manifest + CLI
# --------------------------------------------------------------------------

def _pack_info():
    packs = []
    for folder, name, url in PACKS:
        d = os.path.join(ASSETS_DIR, folder)
        if not os.path.isdir(d):
            continue
        pngs = 0
        for _, _, files in os.walk(d):
            pngs += sum(1 for f in files if f.lower().endswith(".png"))
        packs.append({"dir": folder, "name": name, "license": "CC0 1.0",
                      "source": url, "pngs": pngs})
    return packs


def build_manifest(tiles, actors, creatures):
    png_count = 0
    for _, _, files in os.walk(ASSETS_DIR):
        png_count += sum(1 for f in files if f.lower().endswith(".png"))
    data = {
        "license": "CC0 1.0 Universal (public domain, commercial-safe)",
        "generated_by": "asset_pack.py",
        "palette": "Bubblegum-16",
        "packs": _pack_info(),
        "tiles": tiles,
        "actors": actors,
        "creatures": creatures,
        "png_count": png_count,
    }
    with open(os.path.join(ASSETS_DIR, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    return data


def asset_count(assets_dir=ASSETS_DIR):
    """Count PNGs available to the Godot stage (mirrors manifest.png_count)."""
    n = 0
    for _, _, files in os.walk(assets_dir):
        n += sum(1 for f in files if f.lower().endswith(".png"))
    return n


def main():
    os.makedirs(ASSETS_DIR, exist_ok=True)
    tiles = build_tilesets()
    actors = build_actors()
    creatures = build_creatures()
    manifest = build_manifest(tiles, actors, creatures)
    print("tilesets: %s" % ", ".join("%s(%d)" % (k, v["src_tiles"]) for k, v in tiles.items()))
    print("actors: %d 8-way sheets  creatures: %d sheets" % (len(actors), len(creatures)))
    print("packs: %d  png_count: %d" % (len(manifest["packs"]), manifest["png_count"]))


if __name__ == "__main__":
    main()
