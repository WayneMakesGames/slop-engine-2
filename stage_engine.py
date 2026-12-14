"""Sentence-literal stage-script compiler for the Godot 4 Bubblegum-16 stage.

Turns a persisted project (script + WordBoundary timings + locked cast/worlds) into
`stage_script.json`, consumed by `godot_stage/Director.gd`:

    {"title": str, "duration": float, "cast": {id: char}, "beats": [beat, ...]}

One beat == one narrator sentence. `dialogue.text` is that sentence copied verbatim
from the script, and `dialogue.words` carries `[start, end, token]` entries whose
start/end are copied verbatim from the TTS WordBoundary list (never re-timed).
Scene content (biome, actors, bodies, props, particles, lighting, camera, transition)
is derived deterministically from the exact words of the sentence, and every colour
emitted is snapped to BUBBLEGUM_16.
"""
import json
import math
import os
import re
import sys

import pixel_engine as pe

PALETTE = set(pe.PALETTE)
STAGE_BIOMES = ("cosmos", "ocean", "micro", "alley", "study", "forest", "castle", "dock")

# Hard stage rules shared with godot_stage (270x480 base, HUD strip at the bottom).
STAGE_W, STAGE_H = 270, 480
STAGE_HUD_Y, STAGE_HUD_BOTTOM = 356, 474
STAGE_X_MIN, STAGE_X_MAX = 24.0, 246.0
STAGE_Y_MIN, STAGE_Y_MAX = 36.0, 330.0
STAGE_DEFAULT_POS = (135.0, 185.0)
LAND_FLOOR_RECT = [0, 155, 270, 354]


def _snap(c, fallback="#fafdff"):
    fb = fallback if fallback in PALETTE else "#fafdff"
    try:
        out = str(pe.snap_to_bubblegum(c if c else fb)).lower()
        return out if out in PALETTE else fb
    except Exception:
        return fb


def _norm_tok(t):
    return re.sub(r"[^a-z0-9']", "", str(t or "").lower())


def _h01(i, salt=1):
    x = (int(i) * 374761393 + int(salt) * 668265263) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((x ^ (x >> 16)) & 0xFFFFFF) / 16777216.0


_SENT_RE = re.compile(r"[^.!?]+(?:[.!?]+[\"')\]]*|$)")
_ABBREV = {"dr", "mr", "mrs", "ms", "st", "vs", "no", "prof", "sr", "jr"}


def _ends_with_abbrev(sentence):
    m = re.search(r"([A-Za-z]+)\.$", sentence)
    return bool(m and m.group(1).lower() in _ABBREV)


def split_sentences(script):
    """Split narration into exact sentences without altering a single character."""
    text = str(script or "").strip()
    if not text:
        return []
    raw = [m.group(0).strip() for m in _SENT_RE.finditer(text) if m.group(0).strip()]
    out = []
    for part in raw:
        if out and _ends_with_abbrev(out[-1]):
            out[-1] = out[-1] + " " + part
        else:
            out.append(part)
    return out or [text]


def _map_tokens(tokens, words):
    """Map script tokens to WordBoundary indexes; supports one boundary spanning 2-3 tokens."""
    sn = [_norm_tok(w[2] if len(w) > 2 else "") for w in words]
    out = []
    cur = 0
    i = 0
    n = len(tokens)
    while i < n:
        nt = _norm_tok(tokens[i])
        if not nt:
            out.append(None)
            i += 1
            continue
        found = None
        for k in (3, 2):
            if i + k <= n:
                joined = "".join(_norm_tok(t) for t in tokens[i:i + k])
                for j in range(cur, min(len(sn), cur + 6)):
                    if sn[j] == joined:
                        found = (j, k)
                        break
                if found is not None:
                    break
        if found is None:
            for j in range(cur, min(len(sn), cur + 8)):
                if sn[j] == nt:
                    found = (j, 1)
                    break
        if found is None:
            for j in range(cur, len(sn)):
                if sn[j] == nt:
                    found = (j, 1)
                    break
        if found is None:
            out.append(None)
            i += 1
        else:
            j, k = found
            out.append((j, True))
            for _ in range(1, k):
                out.append((j, False))
            cur = j + 1
            i += k
    return out


def sentence_word_times(script, sentences, words, duration):
    """Per-sentence `[[start, end, token], ...]` with WordBoundary times verbatim."""
    words = [w for w in (words or []) if isinstance(w, (list, tuple)) and len(w) >= 3]
    all_tokens = str(script or "").split()
    mapped = _map_tokens(all_tokens, words) if words else [None] * len(all_tokens)
    total = float(duration or 0.0)
    if words:
        total = max(total, max(float(w[1]) for w in words))
    if total <= 0.5:
        total = max(1.5, len(all_tokens) / 2.6 + 0.35)
    cursor = 0
    result = []
    for sent in sentences:
        toks = sent.split()
        idxs = list(range(cursor, min(len(all_tokens), cursor + len(toks))))
        cursor += len(toks)
        known = []
        for pos, k in enumerate(idxs):
            m = mapped[k] if k < len(mapped) else None
            if m is not None and m[1] and m[0] < len(words):
                known.append((pos, float(words[m[0]][0]), float(words[m[0]][1])))
        entries = []
        if not known:
            share = total * (len(toks) / max(1, len(all_tokens)))
            base = total * ((idxs[0] if idxs else 0) / max(1, len(all_tokens)))
            step = share / max(1, len(toks))
            for pos, tok in enumerate(toks):
                a = round(base + step * pos, 3)
                b = round(min(total, base + step * (pos + 1)), 3)
                entries.append([a, b, tok])
        else:
            for pos, tok in enumerate(toks):
                k = idxs[pos] if pos < len(idxs) else None
                m = mapped[k] if (k is not None and k < len(mapped)) else None
                if m is not None and m[0] < len(words):
                    if not m[1]:
                        continue
                    j = m[0]
                    entries.append([float(words[j][0]), float(words[j][1]), str(words[j][2])])
                    continue
                prev = [x for x in known if x[0] < pos]
                nxt = [x for x in known if x[0] > pos]
                if prev:
                    a = prev[-1][2] + 0.06 * (pos - prev[-1][0])
                elif nxt:
                    a = max(0.0, nxt[0][1] - 0.12 * (nxt[0][0] - pos))
                else:
                    a = 0.0
                if nxt:
                    b = nxt[0][1]
                elif prev:
                    b = prev[-1][2] + 0.12 * (pos - prev[-1][0])
                else:
                    b = a + 0.12
                a = max(0.0, a)
                b = max(a + 0.01, b)
                entries.append([round(a, 3), round(b, 3), tok])
        result.append(entries)
    return result, total


_PLURAL_MAP = {"leaves": "leaf", "wolves": "wolf", "lives": "life", "knives": "knife",
               "bodies": "body", "galaxies": "galaxy", "cities": "city", "flies": "fly",
               "waves": "wave", "ties": "tie", "ashes": "ash"}


def word_set(text):
    """Lowercase word stems found in `text` (plural-folded, punctuation dropped)."""
    out = set()
    for raw in re.findall(r"[A-Za-z']+", str(text or "").lower()):
        w = raw.strip("'")
        if not w:
            continue
        out.add(w)
        if w in _PLURAL_MAP:
            out.add(_PLURAL_MAP[w])
        elif w.endswith("ies") and len(w) > 4:
            out.add(w[:-3] + "y")
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 2:
            out.add(w[:-1])
            if w.endswith("es") and len(w) > 3:
                out.add(w[:-2])
    return out


def _has(words, *keys):
    return any(k in words for k in keys)


BIOME_WORDS = {
    "cosmos": {"space", "star", "sun", "quasar", "galaxy", "milky", "cosmos", "cosmic", "universe",
               "planet", "moon", "orbit", "nebula", "hole", "gravity", "comet", "asteroid",
               "year", "billion", "trillion", "telescope", "astronomer", "disk", "jet", "beam",
               "void", "eclipse", "aurora", "saturn", "mars", "gravity", "light-year"},
    "ocean": {"ocean", "sea", "tide", "water", "trench", "abyss", "underwater", "coral", "whale",
              "fish", "shark", "reef", "dive", "diver", "submarine", "kelp", "jellyfish", "current",
              "wave", "shore", "beach", "marine", "plankton", "seabed", "swim"},
    "micro": {"micro", "cell", "bacteria", "microbe", "drop", "slide", "pond", "petri", "molecule",
              "virus", "microscope", "germ", "dna", "organism", "protein", "membrane", "nucleus"},
    "alley": {"alley", "street", "cobblestone", "london", "whitechapel", "killer", "suspect",
              "detective", "inspector", "murder", "gaslamp", "shadow", "foggy", "alleyway",
              "cobble", "stab", "victim", "witness"},
    "study": {"study", "desk", "paper", "book", "scholar", "ink", "pen", "quiet", "library",
              "sheet", "page", "notebook", "formula", "essay", "read", "writer", "office"},
    "forest": {"forest", "tree", "leaf", "trail", "jungle", "wood", "pine", "moss", "vine",
               "branch", "canopy", "sunlight", "root", "bark", "mushroom", "fern", "owl", "deer"},
    "castle": {"castle", "king", "queen", "throne", "gate", "stone", "wall", "hall", "crown",
               "sword", "knight", "herald", "dungeon", "fortress", "monarch", "kingdom",
               "drawbridge", "banner", "armor", "prince", "princess"},
    "dock": {"dock", "harbor", "harbour", "crane", "crate", "ship", "boat", "pier", "anchor",
             "port", "cargo", "sailor", "captain", "lighthouse", "foghorn", "wharf", "deck",
             "container", "tugboat", "fisherman"},
}

_SHOCK_WORDS = {"!", "shock", "shocked", "sudden", "suddenly", "explode", "burst", "tear", "torn",
                "crash", "strike", "slam", "blast", "scream", "roar", "collapse", "shatter",
                "snap", "rip", "shockwave", "alarm", "panic", "doom", "dead"}
_SMUG_WORDS = {"smug", "clever", "fool", "simple", "easy", "obvious", "secret", "hidden", "hide",
               "outlive", "kept", "still", "mine", "win", "won", "rule", "rules", "king"}
_DEADPAN_WORDS = {"quiet", "silent", "still", "cold", "dark", "empty", "nothing", "nobody",
                  "never", "dead", "plain", "flat", "wait", "waits", "watched", "watches"}
_MOTION_WORDS = {"walk", "step", "run", "cross", "sweep", "drift", "fly", "travel", "move", "spin",
                 "turn", "pass", "rush", "race", "swim", "climb", "fall", "rise", "flow", "push",
                 "pull", "chase", "flee", "escape", "escape", "orbit", "circle"}
_IMPACT_WORDS = {"tear", "explode", "burst", "slam", "crash", "crack", "roar", "blast", "strike",
                 "smash", "shatter", "rip", "snap", "erupt", "collide", "impact"}
_BIG_WORDS = {"trillion", "billion", "million", "space", "galaxy", "universe", "cosmos", "vast",
              "deep", "forever", "infinity", "infinite", "giant", "huge", "enormous", "endless"}
_SMALL_WORDS = {"tiny", "small", "drop", "single", "one", "speck", "atom", "cell", "micro",
                "little", "miniature", "dot", "bit", "inch"}


def detect_biome(text, default="cosmos"):
    words = word_set(text)
    scores = {}
    for b, keys in BIOME_WORDS.items():
        n = len(words & keys)
        if n:
            scores[b] = n
    if not scores:
        return default if default in STAGE_BIOMES else "cosmos"
    return max(sorted(scores), key=lambda b: scores[b] + (0.5 if b == default else 0.0))


def pick_mood(text, words, inherited="talking"):
    if "!" in text or len(words & _SHOCK_WORDS) >= 2:
        return "shocked"
    if "?" in text:
        return "deadpan"
    if len(words & _SMUG_WORDS) >= 2:
        return "smug"
    if _has(words, "shock", "shocked", "sudden", "suddenly", "explode", "burst", "tear", "torn",
            "crash", "strike", "slam", "blast", "shatter", "snap", "rip"):
        return "shocked"
    if len(words & _DEADPAN_WORDS) >= 2:
        return "deadpan"
    if inherited in pe.MOODS:
        return inherited
    return "talking"


def pick_action(words, inherited="idle"):
    if words & _MOTION_WORDS:
        return "walk"
    if inherited in ("idle", "walk"):
        return inherited
    return "idle"


_STAR_COLORS = ("#ffd100", "#fafdff", "#68aed4", "#ff8426", "#bfff3c", "#ff80a4")


def _body(bid, style, radius, color, pos, **extra):
    d = {"id": bid, "style": style, "radius": int(max(2, radius)),
         "color": _snap(color), "pos": [round(float(pos[0]), 1), round(float(pos[1]), 1)]}
    d.update(extra)
    return d


def _orbit_body(bid, style, radius, color, parent_id, rx, ry, speed, phase, **extra):
    d = _body(bid, style, radius, color, [0, 0], **extra)
    d["parent_id"] = parent_id
    d["orbit"] = {"rx": round(float(rx), 1), "ry": round(float(ry), 1),
                  "speed": float(speed), "phase": float(phase)}
    return d


def _clamp_pos(pos, x0=None, x1=None, y0=None, y1=None):
    x0 = STAGE_X_MIN if x0 is None else float(x0)
    x1 = STAGE_X_MAX if x1 is None else float(x1)
    y0 = STAGE_Y_MIN if y0 is None else float(y0)
    y1 = STAGE_Y_MAX if y1 is None else float(y1)
    if pos is None or (isinstance(pos, (list, tuple)) and len(pos) < 2):
        return [round(STAGE_DEFAULT_POS[0], 1), round(STAGE_DEFAULT_POS[1], 1)]
    return [round(min(x1, max(x0, float(pos[0]))), 1),
            round(min(y1, max(y0, float(pos[1]))), 1)]


def _absolutize_bodies(bodies):
    """Resolve orbit bodies to absolute anchors (no (0,0) positions ever emitted)."""
    by_id = {}
    for b in bodies:
        pid = b.get("parent_id")
        if pid and pid in by_id:
            base = by_id[pid]
            anchor = base.get("_anchor") or base["pos"]
            b["_anchor"] = [float(anchor[0]), float(anchor[1])]
        else:
            b["_anchor"] = [float(b["pos"][0]), float(b["pos"][1])]
        by_id[b["id"]] = b
    for b in bodies:
        if b.get("parent_id"):
            b["pos"] = [round(float(b["_anchor"][0]), 1), round(float(b["_anchor"][1]), 1)]
        else:
            b["pos"] = _clamp_pos(b["pos"])
        b.pop("_anchor", None)
    return bodies


def _scene_bodies(words, biome, idx):
    out = []
    has_core = False
    if biome == "cosmos":
        if _has(words, "quasar") or (_has(words, "accretion") and _has(words, "disk")):
            has_core = True
            out.append(_body("core", "sun", 21, "#ffd100", [135, 146], pulse=0.05, spin=0.22))
            out.append(_orbit_body("disk_a", "planet", 5, "#ff8426", "core", 62, 26, 0.85, 0))
            out.append(_orbit_body("disk_b", "planet", 4, "#ff2674", "core", 62, 26, 0.85, 120))
            out.append(_orbit_body("disk_c", "planet", 4, "#fafdff", "core", 62, 26, 0.85, 240))
        elif _has(words, "sun", "sunlight"):
            has_core = True
            out.append(_body("sun", "sun", 19, "#ffd100", [135, 146], pulse=0.05, spin=0.16))
        if _has(words, "galaxy", "milky") and not has_core:
            has_core = True
            out.append(_body("galaxy", "sun", 13, "#ff80a4", [135, 150], pulse=0.06, spin=0.3))
            for i in range(4):
                out.append(_orbit_body("arm_%d" % i, "planet", 4 + (i % 2), _STAR_COLORS[i],
                                       "galaxy", 72 + i * 4, 30 + i * 2, 0.32 + 0.08 * i, 45 * i))
        if _has(words, "hole", "singularity", "gravity", "void"):
            tearing = _has(words, "tear", "torn", "rip", "apart")
            out.append(_body("hole", "planet", 16, "#430067", [135, 152], pulse=0.03, spin=0.5))
            for i in range(3):
                out.append(_orbit_body("debris_%d" % i, "planet", 3 + (i % 2), _STAR_COLORS[i],
                                       "hole", 66, 28, 1.5 if tearing else 0.7, 120 * i))
        if _has(words, "star") and not any(b["id"] == "core" for b in out):
            n_stars = 2 + (2 if _has(words, "billion", "trillion", "million", "thousand") else 0)
            for i in range(n_stars):
                sx = round(38 + 194 * _h01(idx * 31 + i, 5), 1)
                sy = round(64 + 132 * _h01(idx * 31 + i, 9), 1)
                out.append(_body("star_%d" % i, "sun", 3 + (i % 2), _STAR_COLORS[i % len(_STAR_COLORS)],
                                 [sx, sy], pulse=0.22, spin=0.4 + 0.2 * i))
        if _has(words, "planet", "earth"):
            ppos = [0, 0] if has_core else [135, 168]
            pb = _body("planet", "earth", 13, "#68aed4", ppos)
            if has_core:
                pb["parent_id"] = "core" if any(b["id"] == "core" for b in out) else ("sun" if any(b["id"] == "sun" for b in out) else "galaxy")
                pb["orbit"] = {"rx": 82.0, "ry": 34.0, "speed": 0.5, "phase": 25.0}
            out.append(pb)
        if _has(words, "moon"):
            # Earth-Moon-Sun: the moon always orbits the planet when one exists.
            parents = [pid for pid in ("planet", "sun", "core", "galaxy")
                       if any(b["id"] == pid for b in out)]
            if parents:
                out.append(_orbit_body("moon", "moon", 7, "#fafdff", parents[0], 22, 12, 1.2, 0))
            else:
                out.append(_body("moon", "moon", 8, "#fafdff", [190, 104], pulse=0.03))
        if _has(words, "comet", "asteroid"):
            cb = _body("comet", "sun", 5, "#68aed4", [0, 0] if has_core else [150, 150], pulse=0.1)
            if has_core:
                par = "core" if any(b["id"] == "core" for b in out) else "sun"
                cb["parent_id"] = par
                cb["orbit"] = {"rx": 92.0, "ry": 38.0, "speed": 1.1, "phase": 60.0}
            out.append(cb)
        if not out and _has(words, "glow", "shine", "light"):
            out.append(_body("glow", "sun", 11, "#ffd100", [135, 168], pulse=0.12))
        if not out:
            out.append(_body("core", "sun", 14, "#ffd100", [135, 150], pulse=0.05))
            out.append(_orbit_body("world", "planet", 9, "#68aed4", "core", 72, 30, 0.45, 30))
    else:
        if _has(words, "moon"):
            out.append(_body("moon", "moon", 9, "#fafdff", [206, 96], pulse=0.03))
        if _has(words, "star") and _has(words, "night", "sky", "dark", "shine", "glow"):
            for i in range(3):
                sx = round(34 + 202 * _h01(idx * 17 + i, 2), 1)
                sy = round(50 + 88 * _h01(idx * 17 + i, 7), 1)
                out.append(_body("star_%d" % i, "sun", 3, _STAR_COLORS[i], [sx, sy], pulse=0.25))
    return _absolutize_bodies(out)


LAND_BIOMES = ("alley", "study", "forest", "castle", "dock")
NON_HUMAN_BIOMES = ("ocean", "cosmos")

HUMAN_WORDS = {
    "human", "humans", "humankind", "mankind", "man", "men", "woman", "women", "person", "people",
    "boy", "girl", "child", "children", "baby", "family", "mother", "father", "son", "daughter",
    "brother", "sister", "friend", "friends", "sailor", "sailors", "diver", "divers", "fisherman",
    "fishermen", "captain", "crew", "scientist", "scientists", "astronaut", "astronauts",
    "cosmonaut", "cosmonauts", "wizard", "wizards", "witch", "king", "queen", "prince", "princess",
    "knight", "detective", "inspector", "police", "officer", "pirate", "pirates", "doctor",
    "astronomer", "astronomers", "researcher", "researchers", "anthropologist", "explorer",
    "explorers", "pilot", "pilots", "soldier", "soldiers", "guard", "guards", "hunter", "hunters",
    "victim", "victims", "witness", "witnesses", "killer", "murderer", "writer", "scholar",
}
_HUMAN_RE = re.compile(
    r"\b(humans?|humankind|mankind|men|women|man|woman|people|person|divers?|sailors?|fisherm[ae]n|"
    r"astronauts?|cosmonauts?|scientists?|wizards?|witches|detectives?|inspectors?|pirates?|"
    r"astronomers?|explorers?|pilots?|soldiers?|knights?|kings?|queens?)\b", re.I)


def has_literal_humans(text, words=None):
    """True only when the sentence literally names humans (so ocean/cosmos stay creature-only)."""
    low = str(text or "").lower()
    if _HUMAN_RE.search(low):
        return True
    if words and (words & HUMAN_WORDS):
        return True
    return False


def _subj(sid, kind, pos, scale=1.0, **extra):
    d = {"id": sid, "kind": kind, "pos": _clamp_pos(pos), "scale": round(float(scale), 2)}
    d.update(extra)
    return d


def _scene_subjects(text, words, biome, idx, global_words=None):
    """Dedicated non-human stars for ocean/cosmos (anglerfish, quasar jets, ...)."""
    out = []
    gwords = global_words or set()
    if biome == "ocean":
        # The anglerfish is the hero whenever the sentence (or the episode) is
        # about its lure / esca / lantern glow — the creature itself never needs
        # to be named literally ("lantern", "esca", "lure" all count).
        angler = (
            _has(words, "anglerfish", "angler", "esca", "lure", "lantern")
            or _has(gwords, "anglerfish", "angler", "esca", "lure")
            or (_has(gwords, "lantern", "glow") and _has(gwords, "fish", "deep", "dark", "abyss"))
        )
        if angler:
            out.append(_subj("angler", "anglerfish", [122 + 5 * (idx % 2), 176], 2.6,
                             facing="left", swim=[20, 7], speed=0.55,
                             lure={"color": "#bfff3c", "energy": 0.55, "scale": 2.4}))
            for i in range(5):
                ang = -0.9 + i * 0.45
                fx = 120 + int(round(math.cos(ang) * (52 + 6 * (i % 2))))
                fy = 176 + int(round(math.sin(ang) * 32)) + (i - 2) * 6
                out.append(_subj("prey_%d" % i, "fish", [fx, fy], 1.9,
                                 target="angler", orbit=[44 - i * 2, 24 + i * 3],
                                 speed=1.15 + 0.14 * i, phase=float(i * 64),
                                 facing="right", delay=0.15 * i))
        else:
            if _has(words, "fish", "school", "minnow", "sardine", "plankton", "prey"):
                for i in range(5):
                    out.append(_subj("fish_%d" % i, "fish",
                                     [52 + i * 26, 98 + (i % 3) * 36], 2.0,
                                     facing="right" if i % 2 == 0 else "left",
                                     swim=[26 + i * 5, 9 + i * 2], speed=0.6 + 0.12 * i,
                                     phase=float(i * 63)))
            if _has(words, "shark"):
                out.append(_subj("shark", "shark", [188, 132], 2.3, facing="left",
                                 swim=[34, 11], speed=0.7))
            if _has(words, "whale"):
                out.append(_subj("whale", "whale", [135, 146], 2.1, facing="left",
                                 swim=[28, 10], speed=0.45))
            if _has(words, "jellyfish", "jelly"):
                out.append(_subj("jelly", "jellyfish", [190, 118], 2.2, bob=8, speed=0.9))
            if _has(words, "octopus", "squid"):
                out.append(_subj("octopus", "octopus", [84, 168], 2.1, bob=4, speed=1.0))
            if _has(words, "turtle"):
                out.append(_subj("turtle", "turtle", [172, 182], 2.2, facing="left",
                                 swim=[22, 8], speed=0.5))
            if _has(words, "submarine", "sub"):
                out.append(_subj("sub", "submarine", [135, 150], 2.3, facing="left",
                                 swim=[20, 8], speed=0.5))
            if not out:
                for i in range(4):
                    out.append(_subj("fish_%d" % i, "fish",
                                     [58 + i * 30, 104 + (i % 2) * 46], 2.0,
                                     facing="right" if i % 2 == 0 else "left",
                                     swim=[24 + i * 4, 8 + i * 2], speed=0.55 + 0.1 * i,
                                     phase=float(i * 57)))
    elif biome == "cosmos":
        if _has(words, "quasar") or (_has(words, "accretion") and _has(words, "disk")):
            out.append(_subj("quasar", "quasar", [135, 150], 2.1, spin=0.9, jets=True))
        if _has(words, "hole", "singularity", "blackhole"):
            out.append(_subj("bh", "black_hole", [135, 152], 2.2, spin=0.6))
        if _has(words, "rocket", "spacecraft", "spaceship", "shuttle"):
            out.append(_subj("rocket", "rocket", [168, 200], 2.0, rise=[0, -28], speed=0.5))
        if _has(words, "satellite", "probe", "telescope"):
            out.append(_subj("satellite", "satellite", [186, 112], 2.0, bob=6, speed=0.7))
        if _has(words, "comet", "meteor", "asteroid") and not out:
            out.append(_subj("comet", "comet", [135, 150], 2.4, swim=[30, 8], speed=0.8))
    return out


def _scene_ground(biome, idx):
    """Land beats get a grounded extruded isometric tile field; ocean/cosmos NEVER do."""
    if biome not in LAND_BIOMES:
        return None
    return {"biome": biome, "cols": 14, "rows": 10, "origin": [135, 155],
            "rect": [0, 155, 270, 354], "seed": 17 + idx * 7}


PROP_WORDS = {
    "lamp": ("lamp", "lantern", "torch", "gaslamp"),
    "letter": ("letter", "envelope", "note", "scroll", "paper"),
    "apple": ("apple", "fruit"),
    "bomb": ("bomb", "explosive", "dynamite"),
    "book": ("book", "tome", "journal", "diary", "page", "notebook"),
    "chest": ("chest", "treasure", "box"),
    "sword": ("sword", "blade", "knife", "dagger"),
    "skull": ("skull", "bone", "skeleton"),
    "coin": ("coin", "gold", "money", "medal"),
    "flask": ("flask", "potion", "vial", "bottle"),
}


def _scene_props(words, idx):
    picks = []
    for p in ("lamp", "letter", "apple", "bomb", "book", "chest", "sword", "skull", "coin", "flask"):
        if any(k in words for k in PROP_WORDS[p]):
            picks.append(p)
    slots = ([56, 304], [214, 304], [86, 320], [184, 320])
    props = []
    for i, p in enumerate(picks[:3]):
        pos = slots[i]
        d = {"prop": p, "pos": [pos[0], pos[1]], "scale": 2.0}
        if p in ("coin", "letter", "flask"):
            d["bob"] = 2.0
            d["freq"] = 2.0
            d["phase"] = float(20 + 40 * i)
        if p == "coin":
            d["spin"] = 1.2
        if p == "bomb":
            d["shake"] = True
        props.append(d)
    return props


def _particle(mode, pos, size, count, color, lifetime=3.0, alpha=0.8, **extra):
    d = {"mode": mode, "pos": [int(pos[0]), int(pos[1])], "size": [int(size[0]), int(size[1])],
         "count": int(count), "color": _snap(color), "lifetime": float(lifetime), "alpha": float(alpha)}
    d.update(extra)
    return d


def _scene_particles(words, biome, idx):
    out = []

    def add(item):
        out.append(item)

    if _has(words, "rain", "storm", "downpour"):
        add(_particle("rain", [135, 130], [340, 320], 70, "#68aed4", 1.3, 0.65))
    if _has(words, "fog", "mist", "haze", "smoke"):
        add(_particle("fog", [135, 228], [360, 200], 14, "#68aed4", 5.0, 0.30, scale=10.0))
    if _has(words, "bubble", "drop", "sea", "ocean", "tide", "water", "wave", "trench", "abyss", "swim"):
        add(_particle("bubble", [135, 240], [300, 260], 22, "#68aed4", 4.0, 0.55))
    if _has(words, "snow", "ice", "frost", "winter", "cold"):
        add(_particle("snow", [135, 150], [340, 300], 34, "#fafdff", 4.0, 0.70))
    if _has(words, "ember", "fire", "flame", "burn", "glow", "bright", "quasar", "spark"):
        hot = "#ff8426" if _has(words, "fire", "flame", "burn", "ember") else "#ffd100"
        add(_particle("ember", [135, 176], [190, 170], 26, hot, 2.6, 0.90))
    if _has(words, "star") or _has(words, "sun", "sunlight") and biome != "cosmos":
        add(_particle("spark", [135, 150], [330, 240], 20, "#fafdff", 3.2, 0.85))
    if _has(words, "dust", "ash", "sand"):
        add(_particle("dust", [135, 250], [340, 180], 24, "#ffd100", 4.0, 0.65))
    if _has(words, "cross", "travel", "fly", "sweep", "streak", "beam", "jet", "shoot", "race", "drift"):
        add(_particle("streak", [135, 140], [350, 190], 18, "#fafdff", 1.6, 0.75))
    if _has(words, "glitter", "magic", "splash", "explode", "burst") and not any(p["mode"] == "spark" for p in out):
        add(_particle("spark", [135, 140], [300, 220], 26, "#ffd100", 1.8, 0.90))
    return out[:4] if out else None


def _scene_lighting(words, biome, idx, subjects=None):
    ambient = "#ffffff"
    dark = _has(words, "night", "midnight", "eclipse", "shadow")
    if dark:
        ambient = "#234975"
    lights = []
    if _has(words, "sun", "quasar", "burn", "bright", "glow", "gold", "star", "fire", "flame", "ember"):
        hot = _has(words, "fire", "flame", "ember") and not _has(words, "sun", "quasar", "gold")
        lights.append({"pos": [135, 150], "color": "#ff8426" if hot else "#ffd100",
                       "energy": 0.45, "scale": 4.6, "flicker": 0.07})
    if _has(words, "moon", "ocean", "sea", "tide", "rain", "lamp", "gaslamp", "lantern"):
        lights.append({"pos": [135, 205], "color": "#68aed4",
                       "energy": 0.35, "scale": 4.2, "flicker": 0.04})
    if biome == "alley":
        lights.append({"pos": [196, 178], "color": "#ffd100",
                       "energy": 0.45, "scale": 4.2, "flicker": 0.18})
    for s in subjects or []:
        if s.get("kind") == "anglerfish":
            lure = s.get("lure") or {}
            sx, sy = float(s["pos"][0]), float(s["pos"][1])
            flip = -1.0 if s.get("facing") == "left" else 1.0
            # lure bulb sits on the forehead stalk (frame-local 56,7 of 64x44)
            lx = sx + (56.0 - 32.0) * flip * float(s.get("scale", 2.6))
            ly = sy + (7.0 - 22.0) * float(s.get("scale", 2.6)) + 6.0
            lights.append({"pos": _clamp_pos([lx, ly]),
                           "color": _snap(lure.get("color", "#bfff3c")),
                           "energy": float(lure.get("energy", 0.55)),
                           "scale": float(lure.get("scale", 2.4)), "flicker": 0.16})
        elif s.get("kind") == "quasar":
            lights.append({"pos": [135, 150], "color": "#ffd100",
                           "energy": 0.5, "scale": 5.0, "flicker": 0.06})
    if dark or lights:
        d = {"lights": lights[:3]}
        if ambient != "#ffffff":
            d["ambient"] = ambient
        return d
    return None


_REVEAL_WORDS = {"suddenly", "sudden", "burst", "strike", "explode", "tear", "shock", "shocked",
                 "reveal", "revealed", "appear", "appears", "flash", "slam", "shatter", "roar",
                 "crack", "erupt", "blaze", "ignite"}


def _scene_camera(words, idx, subjects=None, actors=None, biome="cosmos"):
    subjects = subjects or []
    actors = actors or []
    cam = {"pos": [135, 210], "zoom": 1.0, "zoom_to": 1.05, "drift": [0.0, -4.0], "ease": "smooth"}
    if _has(words, "tiny", "small", "speck", "atom", "cell", "drop", "micro", "single", "little"):
        cam["zoom"] = 1.26
        cam["zoom_to"] = 1.12
    elif _has(words, "trillion", "billion", "million", "space", "galaxy", "universe", "cosmos",
              "vast", "infinite", "endless", "forever", "deep"):
        cam["zoom"] = 0.98
        cam["zoom_to"] = 0.90
        cam["drift"] = [0.0, -6.0]
    elif _has(words, "huge", "giant", "enormous", "colossal"):
        cam["zoom"] = 0.96
        cam["zoom_to"] = 0.90
    else:
        cam["zoom"] = 1.02
        cam["zoom_to"] = 1.08
    if _has(words, "cross", "travel", "fly", "sweep", "pass", "past", "through", "across",
            "drift", "move", "run", "flow", "swim"):
        d = -1.0 if idx % 2 else 1.0
        cam["drift"] = [round(12.0 * d, 1), -5.0]
    # ---- cinematic reveals: eased cubic whip-zoom ----
    if words & _REVEAL_WORDS:
        cam["zoom"] = 1.32
        cam["zoom_to"] = 1.02
        cam["ease"] = "whip"
        cam["whip"] = True
    # ---- target tracking (follows swimming fish / walking detective) ----
    hero_subject = None
    for s in subjects:
        if s.get("kind") in ("anglerfish", "quasar", "black_hole", "whale", "submarine", "shark", "rocket"):
            hero_subject = s
            break
    if hero_subject is None and subjects:
        hero_subject = subjects[0]
    if hero_subject is not None:
        cam["track"] = {"type": "subject", "id": hero_subject["id"], "offset": [0.0, 16.0]}
    else:
        for a in actors:
            if a.get("from") and a.get("to"):
                cam["track"] = {"type": "actor", "id": a["id"], "offset": [0.0, 12.0]}
                break
    if _has(words, "tear", "explode", "burst", "slam", "crash", "crack", "roar", "blast",
            "strike", "smash", "shatter", "rip", "erupt", "collide"):
        cam["shake"] = 2.4
    elif _has(words, "sudden", "suddenly", "shock", "shocked", "alarm", "panic"):
        cam["shake"] = 1.4
    if _has(words, "shake", "tremble", "quake", "rumble", "rattle"):
        cam["rumble"] = 0.4
    return cam


def _scene_transition(text, words, idx, n):
    if idx == 0 or idx >= n - 1:
        return "fade"
    if _has(words, "suddenly", "flash", "explode", "burst", "strike", "slam", "shatter", "tear") or text.rstrip().endswith("!"):
        return "flash"
    if re.match(r"^(but|then|now|meanwhile|soon|yet|so)\b", text.strip(), re.I):
        return "cut"
    return "fade"


# movement vector (dx, dy) -> 8-way isometric sheet row (N, NE, E, SE, S, SW, W, NW)
DIR8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def dir8_from_delta(dx, dy):
    """Pick one of the 8 sprite directions (N..NW) from a screen-space vector.

    DIR8 is ordered clockwise with N (screen up, -90 deg) at index 0, so
    atan2(dy, dx) + 90 deg maps straight onto the row index.
    """
    import math
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return "S"
    ang = math.degrees(math.atan2(dy, dx))  # 0 = east, 90 = south (screen y down)
    idx = (int(round(ang / 45.0)) + 2) % 8
    return DIR8[idx]


def _scene_actors(text, words, biome, idx, ann, cast, speaker_id, mood, action, facing):
    # ocean / cosmos never spawn standing humans unless the sentence literally names humans
    if biome in NON_HUMAN_BIOMES and not has_literal_humans(text, words):
        return []
    low = text.lower()
    order = [speaker_id] + [cid for cid in sorted(cast) if cid != speaker_id]
    used = [speaker_id]
    for cid in order[1:]:
        name = str((cast.get(cid) or {}).get("name") or "").strip().lower()
        if name and name in low:
            used.append(cid)
            break
    hop = mood == "shocked"
    if len(used) > 1:
        slots = [(88, 322), (182, 322)]
    else:
        slots = [(96, 322)] if facing == "right" else [(174, 322)]
    out = []
    for i, cid in enumerate(used):
        pos = slots[i] if i < len(slots) else (60 + 60 * i, 322)
        d = {"id": cid, "pos": [pos[0], pos[1]],
             "flip_h": (facing == "left") if i == 0 else (facing == "right"),
             "anim": action}
        face_dir = "SE" if d["flip_h"] is False else "SW"
        if action == "walk":
            # isometric diagonal walk-in; Director auto-picks 8-way dir from (to - from)
            if d["flip_h"]:
                start = [pos[0] + 46, pos[1] - 23]
            else:
                start = [pos[0] - 46, pos[1] - 23]
            d["from"] = [round(float(start[0]), 1), round(float(start[1]), 1)]
            d["to"] = [pos[0], pos[1]]
            d["walk_dur"] = 0.95
            d["enter"] = "left" if not d["flip_h"] else "right"
            d["fps"] = 8.0
            d["dir"] = dir8_from_delta(pos[0] - start[0], pos[1] - start[1])
        else:
            d["dir"] = face_dir
        if hop and i == 0:
            d["hop"] = True
        out.append(d)
    return out


def _norm_archetype(raw):
    a = str(raw or "civilian").strip().lower()
    aliases = getattr(pe, "_ARCH_ALIASES", {}) or {}
    a = aliases.get(a, a)
    return a if a in pe.ARCHETYPES else "civilian"


def _norm_prop(raw):
    p = str(raw or "").strip().lower()
    aliases = getattr(pe, "_PROP_ALIASES", {}) or {}
    p = aliases.get(p, p)
    return p if p in pe.PROPS else ""


def build_cast(project):
    concept = project.get("concept_art") if isinstance(project.get("concept_art"), dict) else {}
    cast = {}
    for i, ch in enumerate(concept.get("characters") or []):
        if not isinstance(ch, dict):
            continue
        cid = str(ch.get("id") or ("char_%d" % (i + 1)))
        cast[cid] = {
            "id": cid,
            "name": str(ch.get("name") or "FIGURA").strip()[:24] or "FIGURA",
            "archetype": _norm_archetype(ch.get("archetype")),
            "primary": _snap(ch.get("primary"), "#68aed4"),
            "secondary": _snap(ch.get("secondary"), "#002859"),
            "accent": _snap(ch.get("accent"), "#ffd100"),
            "prop": _norm_prop(ch.get("prop")),
        }
    if not cast:
        for b in project.get("beats") or []:
            if not isinstance(b, dict):
                continue
            cid = str(b.get("character_id") or "char_1")
            if cid in cast:
                continue
            cast[cid] = {
                "id": cid,
                "name": str(b.get("speaker") or cid.upper())[:24],
                "archetype": "civilian",
                "primary": _snap("#68aed4"),
                "secondary": _snap("#002859"),
                "accent": _snap(b.get("accent"), "#ffd100"),
                "prop": _norm_prop(b.get("prop")),
            }
    if not cast:
        cast["narrator"] = {
            "id": "narrator", "name": "NARRATOR", "archetype": "civilian",
            "primary": _snap("#68aed4"), "secondary": _snap("#002859"),
            "accent": _snap("#ffd100"), "prop": "",
        }
    return cast


def _ann_for(project, s_start, s_end, i, chars, envs):
    best = None
    best_ov = 0.05
    char_ids = [c.get("id") for c in chars]
    for b in project.get("beats") or []:
        if not isinstance(b, dict):
            continue
        try:
            ov = min(s_end, float(b.get("end", 0.0))) - max(s_start, float(b.get("start", 0.0)))
        except Exception:
            continue
        if ov > best_ov:
            best_ov = ov
            best = b
    if best is not None:
        cid = str(best.get("character_id") or "")
        if char_ids and cid not in char_ids:
            cid = str(char_ids[i % len(char_ids)])
        return {
            "character_id": cid,
            "environment_id": str(best.get("environment_id") or ""),
            "mood": str(best.get("mood") or "talking"),
            "action": str(best.get("action") or "idle"),
            "facing": str(best.get("facing") or ("right" if i % 2 == 0 else "left")),
            "name": str(best.get("speaker") or ""),
        }
    if chars:
        ch = chars[i % len(chars)]
        return {"character_id": str(ch.get("id") or "char_1"),
                "environment_id": str(envs[0].get("id") or "") if envs else "",
                "mood": str(ch.get("mood") or "talking"), "action": "idle",
                "facing": "right" if i % 2 == 0 else "left", "name": str(ch.get("name") or "")}
    return {"character_id": "", "environment_id": "", "mood": "talking",
            "action": "idle", "facing": "right" if i % 2 == 0 else "left", "name": ""}


def build_stage_script(project):
    """Compile a project dict into the sentence-synced `stage_script.json` dict."""
    project = project if isinstance(project, dict) else {}
    script = str(project.get("script") or "").strip()
    sentences = split_sentences(script)
    art = project.get("artifacts") if isinstance(project.get("artifacts"), dict) else {}
    words = []
    for w in art.get("words") or []:
        if isinstance(w, (list, tuple)) and len(w) >= 3:
            try:
                words.append([float(w[0]), float(w[1]), str(w[2])])
            except Exception:
                continue
    times, total = sentence_word_times(script, sentences, words, float(art.get("duration") or 0.0))
    cast = build_cast(project)
    concept = project.get("concept_art") if isinstance(project.get("concept_art"), dict) else {}
    chars = [c for c in (concept.get("characters") or []) if isinstance(c, dict)]
    envs = [e for e in (concept.get("environments") or []) if isinstance(e, dict)]
    default_biome = "cosmos"
    if envs:
        eb = str(envs[0].get("biome") or "").strip().lower()
        eb = {"abyss": "ocean"}.get(eb, eb)
        default_biome = eb if eb in STAGE_BIOMES else "cosmos"

    n = len(sentences)
    starts, ends = [], []
    for entries in times:
        if entries:
            starts.append(min(float(e[0]) for e in entries))
            ends.append(max(float(e[1]) for e in entries))
        else:
            starts.append(None)
            ends.append(None)
    for i in range(n):
        if starts[i] is None:
            starts[i] = starts[i - 1] if i > 0 and starts[i - 1] is not None else 0.0
            ends[i] = ends[i - 1] if i > 0 and ends[i - 1] is not None else starts[i] + 0.5

    beats = []
    global_words = word_set(script)
    b_start = 0.0
    for i, sent in enumerate(sentences):
        if i < n - 1:
            b_end = max(b_start + 0.5, float(starts[i + 1]))
        else:
            b_end = max(b_start + 0.5, float(total), float(ends[i]))
        b_end = round(b_end, 3)
        b_start = round(b_start, 3)
        duration = round(max(0.5, b_end - b_start), 3)
        ann = _ann_for(project, b_start, b_end, i, chars, envs)
        wset = word_set(sent)
        inherited_biome = default_biome
        eid = ann.get("environment_id")
        for e in envs:
            if e.get("id") == eid:
                eb = str(e.get("biome") or "").strip().lower()
                eb = {"abyss": "ocean"}.get(eb, eb)
                if eb in STAGE_BIOMES:
                    inherited_biome = eb
                break
        biome = detect_biome(sent, inherited_biome)
        mood = pick_mood(sent, wset, ann.get("mood", "talking"))
        action = pick_action(wset, ann.get("action", "idle"))
        facing = ann.get("facing") if ann.get("facing") in ("left", "right") else ("right" if i % 2 == 0 else "left")
        speaker_id = str(ann.get("character_id") or "")
        if speaker_id not in cast:
            speaker_id = sorted(cast)[0] if cast else "narrator"
        ch = cast.get(speaker_id) or {"name": "NARRATOR", "accent": "#ffd100"}
        entries = times[i] if i < len(times) else []
        subjects = _scene_subjects(sent, wset, biome, i, global_words=global_words)
        actors = _scene_actors(sent, wset, biome, i, ann, cast, speaker_id, mood, action, facing)
        transition = _scene_transition(sent, wset, i, n)
        transition_dur = round(2.0 / 30.0, 4) if transition == "flash" else 0.3
        camera = _scene_camera(wset, i, subjects=subjects, actors=actors, biome=biome)
        beats.append({
            "id": "beat_%02d" % (i + 1),
            "idx": i,
            "start": b_start,
            "end": b_end,
            "duration": duration,
            "biome": biome,
            "transition": transition,
            "transition_dur": transition_dur,
            "dialogue": {
                "speaker": str(ch.get("name") or "NARRATOR"),
                "speaker_id": speaker_id,
                "text": sent,
                "mood": mood,
                "accent": ch.get("accent", "#ffd100"),
                "words": [[float(e[0]), float(e[1]), str(e[2])] for e in entries],
                "time_offset": b_start,
            },
            "actors": actors,
            "subjects": subjects,
            "ground": _scene_ground(biome, i),
            "props": _scene_props(wset, i),
            "bodies": _scene_bodies(wset, biome, i),
            "lighting": _scene_lighting(wset, biome, i, subjects=subjects),
            "particles": _scene_particles(wset, biome, i),
            "camera": camera,
        })
        b_start = b_end
    title = str(project.get("title") or "").strip() or "Untitled Short"
    return {
        "version": 1,
        "engine": "godot-stage-bubblegum16",
        "title": title,
        "duration": round(float(beats[-1]["end"]) if beats else float(total), 3),
        "fps": 30,
        "stage": {
            "w": STAGE_W, "h": STAGE_H, "hud_y": STAGE_HUD_Y, "hud_bottom": STAGE_HUD_BOTTOM,
            "x_min": STAGE_X_MIN, "x_max": STAGE_X_MAX,
            "y_min": STAGE_Y_MIN, "y_max": STAGE_Y_MAX,
            "default_pos": list(STAGE_DEFAULT_POS),
            "subject_y_min": STAGE_Y_MIN, "subject_y_max": STAGE_Y_MAX,
            "land_floor_rect": list(LAND_FLOOR_RECT),
        },
        "beat_lock": "word_boundary",
        "script": script,
        "cast": cast,
        "beats": beats,
    }


def _preview_biome(raw):
    b = str(raw or "").strip().lower()
    b = {"abyss": "ocean"}.get(b, b)
    if b in STAGE_BIOMES:
        return b
    return "study"


def build_preview_script(env, seed=0):
    """Compile a single-beat stage script that previews one locked world.

    Rendered by Godot Movie Maker (`godot_engine.render_preview_png`) for the
    Screen 2.5 world card. Land biomes get the edge-to-edge extruded CC0 tile
    field (x 0..270, y 155..354); ocean spawns the anglerfish with orbiting
    bait fish; cosmos spawns a quasar with polar jets plus Earth-Moon-Sun
    orbits; micro shows a drifting planet microbe. Ocean/cosmos/micro never get
    floor tiles. No dialogue is emitted so the HUD stays hidden.
    """
    env = env if isinstance(env, dict) else {}
    biome = _preview_biome(env.get("biome"))
    idx = abs(int(seed or 0)) % 97
    name = str(env.get("name") or env.get("id") or biome).strip()
    dna = str(env.get("visual_dna") or "").strip()
    words = word_set(f"{name} {dna} {biome}")
    pwords = set(words) | set(BIOME_WORDS.get(biome, ()))
    subjects = []
    bodies = []
    if biome == "ocean":
        subj_words = set(pwords) | {"anglerfish", "fish", "lure", "lantern", "abyss", "deep", "dark", "ocean"}
        subjects = _scene_subjects("anglerfish lure fish abyss deep dark ocean", subj_words, "ocean", idx)
        if not any(s.get("kind") == "anglerfish" for s in subjects):
            subjects = [_subj("angler", "anglerfish", [135, 176], 2.6, facing="left",
                              swim=[20, 7], speed=0.55,
                              lure={"color": "#bfff3c", "energy": 0.55, "scale": 2.4})]
        pwords |= {"ocean", "abyss", "water"}
    elif biome == "cosmos":
        cwords = set(pwords) | {"quasar", "accretion", "disk", "earth", "moon", "sun", "star"}
        subs = _scene_subjects("quasar accretion disk", cwords, "cosmos", idx)
        subjects = [s for s in subs if s.get("kind") == "quasar"]
        if not subjects:
            subjects = [_subj("quasar", "quasar", [135, 150], 2.1, spin=0.9, jets=True)]
        bodies = _scene_bodies({"quasar", "earth", "moon", "sun", "accretion", "disk"},
                               "cosmos", idx)
    elif biome == "micro":
        subjects = [_subj("microbe", "planet", [135, 168], 2.6, bob=8, speed=1.0)]
        pwords |= {"micro", "cell", "drop"}
    props = _scene_props(pwords, idx) if biome in LAND_BIOMES else []
    particles = _scene_particles(pwords, biome, idx)
    lighting = _scene_lighting(pwords, biome, idx, subjects=subjects)
    dx = 5.0 if idx % 2 == 0 else -5.0
    camera = {"pos": [135, 210], "zoom": 1.0, "zoom_to": 1.05,
              "drift": [dx, -3.0], "ease": "smooth"}
    beat = {
        "id": "preview_01",
        "idx": 0,
        "start": 0.0,
        "end": 1.2,
        "duration": 1.2,
        "biome": biome,
        "transition": "cut",
        "transition_dur": 0.0,
        "dialogue": {"speaker": "", "speaker_id": "", "text": "", "mood": "talking",
                     "accent": "#ffd100", "words": [], "time_offset": 0.0,
                     "portrait": False},
        "actors": [],
        "subjects": subjects,
        "ground": _scene_ground(biome, idx),
        "props": props,
        "bodies": bodies,
        "lighting": lighting,
        "particles": particles,
        "camera": camera,
    }
    return {
        "version": 1,
        "engine": "godot-stage-bubblegum16",
        "preview": True,
        "title": name or biome,
        "duration": 1.2,
        "fps": 30,
        "stage": {
            "w": STAGE_W, "h": STAGE_H, "hud_y": STAGE_HUD_Y, "hud_bottom": STAGE_HUD_BOTTOM,
            "x_min": STAGE_X_MIN, "x_max": STAGE_X_MAX,
            "y_min": STAGE_Y_MIN, "y_max": STAGE_Y_MAX,
            "default_pos": list(STAGE_DEFAULT_POS),
            "subject_y_min": STAGE_Y_MIN, "subject_y_max": STAGE_Y_MAX,
            "land_floor_rect": list(LAND_FLOOR_RECT),
        },
        "beat_lock": "word_boundary",
        "script": "",
        "cast": {},
        "beats": [beat],
    }


def write_stage_script(project, out_path, also_godot=True, base_dir=None):
    """Write the compiled script to `out_path` and (optionally) godot_stage/stage_script.json."""
    data = build_stage_script(project)
    payload = json.dumps(data, ensure_ascii=False, indent=1)
    out_abs = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write(payload)
    targets = [out_abs]
    if also_godot:
        root = base_dir or os.path.dirname(os.path.abspath(__file__))
        gp = os.path.abspath(os.path.join(root, "godot_stage", "stage_script.json"))
        if gp != out_abs:
            os.makedirs(os.path.dirname(gp), exist_ok=True)
            with open(gp, "w", encoding="utf-8") as f:
                f.write(payload)
            targets.append(gp)
    return data, targets


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    project_path = None
    out_path = None
    godot = True
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--project" and i + 1 < len(args):
            project_path = args[i + 1]
            i += 2
        elif a == "--out" and i + 1 < len(args):
            out_path = args[i + 1]
            i += 2
        elif a == "--no-godot":
            godot = False
            i += 1
        elif not a.startswith("-") and project_path is None:
            project_path = a
            i += 1
        else:
            i += 1
    if not project_path:
        print("usage: python stage_engine.py <project.json> [--out stage_script.json] [--no-godot]")
        return 2
    with open(project_path, encoding="utf-8") as f:
        proj = json.load(f)
    if out_path is None:
        out_path = os.path.join(os.path.dirname(os.path.abspath(project_path)), "stage_script.json")
    data, targets = write_stage_script(proj, out_path, also_godot=godot)
    beats = data.get("beats") or []
    print("stage_script beats=%d duration=%.3f -> %s" % (
        len(beats), float(data.get("duration") or 0.0), ", ".join(targets)))
    for b in beats:
        print("  %s [%.3f-%.3f] %s %s/%s words=%d" % (
            b.get("id"), float(b.get("start", 0)), float(b.get("end", 0)),
            b.get("biome"), b.get("transition"), (b.get("dialogue") or {}).get("mood", ""),
            len((b.get("dialogue") or {}).get("words") or [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
