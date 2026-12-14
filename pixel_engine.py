"""Bubblegum-16 palette + shared taxonomy constants.

The legacy Python pixel-art renderer has been removed: every pixel shown in
concept cards, world previews and the final MP4 is painted by the Godot 4.8
stage (`godot_stage/`) from the CC0 asset pack (`asset_pack.py` +
`shared/assets/`). This module only keeps the strict 16-colour palette and the
shared vocabulary (archetypes / props / moods / emotes) that the concept,
stage-script and UI layers validate against.
"""
from functools import lru_cache

BUBBLEGUM_16 = [
    "#16171a", "#7f0622", "#d62411", "#ff8426", "#ffd100", "#fafdff",
    "#ff80a4", "#ff2674", "#94216a", "#430067", "#234975", "#68aed4",
    "#bfff3c", "#10d275", "#007899", "#002859",
]
PALETTE = tuple(c.lower() for c in BUBBLEGUM_16)
PALETTE_RGB = tuple(tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in PALETTE)
BLACK = "#16171a"
WHITE = "#fafdff"

# 3-tone cel-shading ramp for every palette colour: (highlight, mid, shadow).
_RAMPS = {
    "#16171a": ("#234975", "#16171a", "#16171a"),
    "#7f0622": ("#d62411", "#7f0622", "#430067"),
    "#d62411": ("#ff8426", "#d62411", "#7f0622"),
    "#ff8426": ("#ffd100", "#ff8426", "#d62411"),
    "#ffd100": ("#fafdff", "#ffd100", "#ff8426"),
    "#fafdff": ("#fafdff", "#fafdff", "#68aed4"),
    "#ff80a4": ("#fafdff", "#ff80a4", "#ff2674"),
    "#ff2674": ("#ff80a4", "#ff2674", "#94216a"),
    "#94216a": ("#ff2674", "#94216a", "#430067"),
    "#430067": ("#94216a", "#430067", "#16171a"),
    "#234975": ("#68aed4", "#234975", "#002859"),
    "#68aed4": ("#fafdff", "#68aed4", "#234975"),
    "#bfff3c": ("#fafdff", "#bfff3c", "#10d275"),
    "#10d275": ("#bfff3c", "#10d275", "#007899"),
    "#007899": ("#68aed4", "#007899", "#002859"),
    "#002859": ("#234975", "#002859", "#16171a"),
}

BASE_W, BASE_H = 270, 480
OUT_W, OUT_H = 1080, 1920
FPS_OUT = 30

BIOMES = ("cosmos", "abyss", "micro", "alley", "study", "forest", "castle", "dock")
ARCHETYPES = ("detective", "shadow_figure", "scientist", "soldier", "king", "civilian")
PROPS = ("lamp", "letter", "apple", "bomb", "book", "chest", "sword", "skull", "coin", "flask")
MOODS = ("talking", "shocked", "smug", "deadpan")
EMOTES = ("!", "?", "...")


def _hex_to_rgb(h):
    h = str(h).strip().lower().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return (0, 0, 0)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb[:3])


def _parse_color(color):
    if isinstance(color, str):
        return _hex_to_rgb(color)
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        return (int(color[0]), int(color[1]), int(color[2]))
    return (0, 0, 0)


@lru_cache(maxsize=4096)
def _snap_rgb_tuple(rgb):
    r, g, b = rgb
    best = PALETTE_RGB[0]
    best_d = 1 << 60
    for p in PALETTE_RGB:
        d = (p[0] - r) ** 2 * 2 + (p[1] - g) ** 2 * 4 + (p[2] - b) ** 2 * 3
        if d < best_d:
            best_d, best = d, p
    return best


def snap_to_bubblegum(hex_or_rgb):
    """Snap any hex string / RGB tuple to the nearest BUBBLEGUM_16 colour (hex)."""
    return _rgb_to_hex(_snap_rgb_tuple(_parse_color(hex_or_rgb)))


def shade_ramp(hex_color):
    """Return (highlight, mid, shadow) hex strings, all strictly inside BUBBLEGUM_16."""
    mid = snap_to_bubblegum(hex_color)
    if mid not in _RAMPS:
        return (WHITE, mid, BLACK)
    return _RAMPS[mid]


_ARCH_DEFAULTS = {
    "detective": {"primary": "#7f0622", "secondary": "#430067", "skin": "#ff8426",
                  "accent": "#ffd100", "prop": "lamp", "emote": "?"},
    "shadow_figure": {"primary": "#16171a", "secondary": "#430067", "skin": "#94216a",
                      "accent": "#bfff3c", "prop": None, "emote": "!"},
    "scientist": {"primary": "#fafdff", "secondary": "#68aed4", "skin": "#ff80a4",
                  "accent": "#bfff3c", "prop": "flask", "emote": "?"},
    "soldier": {"primary": "#234975", "secondary": "#68aed4", "skin": "#ff8426",
                "accent": "#d62411", "prop": "sword", "emote": "!"},
    "king": {"primary": "#94216a", "secondary": "#7f0622", "skin": "#ff80a4",
             "accent": "#ffd100", "prop": "chest", "emote": "."},
    "civilian": {"primary": "#007899", "secondary": "#68aed4", "skin": "#ffd100",
                 "accent": "#ff8426", "prop": None, "emote": None},
}

_ARCH_ALIASES = {
    "ripper": "shadow_figure", "killer": "shadow_figure", "villain": "shadow_figure",
    "suspect": "shadow_figure", "ghost": "shadow_figure", "assassin": "shadow_figure",
    "cloak": "shadow_figure", "wraith": "shadow_figure",
    "detective": "detective", "investigator": "detective", "police": "detective",
    "inspector": "detective", "reporter": "detective",
    "scientist": "scientist", "doctor": "scientist", "professor": "scientist",
    "engineer": "scientist", "researcher": "scientist", "astronomer": "scientist",
    "soldier": "soldier", "guard": "soldier", "knight": "soldier", "warrior": "soldier",
    "general": "soldier",
    "king": "king", "queen": "king", "royal": "king", "monarch": "king", "ruler": "king",
    "civilian": "civilian", "person": "civilian", "villager": "civilian",
    "astronaut": "civilian", "pilot": "civilian", "child": "civilian",
}
_PROP_ALIASES = {
    "lantern": "lamp", "streetlamp": "lamp", "torch": "lamp",
    "envelope": "letter", "note": "letter", "scroll": "letter", "paper": "letter",
    "fruit": "apple", "bomb": "bomb", "explosive": "bomb",
    "book": "book", "tome": "book", "journal": "book", "diary": "book",
    "treasure": "chest", "box": "chest",
    "blade": "sword", "knife": "sword", "dagger": "sword",
    "skeleton": "skull", "bone": "skull",
    "money": "coin", "gold": "coin", "medal": "coin",
    "potion": "flask", "vial": "flask", "bottle": "flask",
}
