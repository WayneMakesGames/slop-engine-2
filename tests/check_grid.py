"""Strict palette/grid check: 1080x1920, uniform 10x10 cells, zero off-palette pixels.

Runs fully offline by painting with the deterministic local draft renderer, then
verifies every pixel belongs to Aseprite Bubblegum 16 and that the image is exactly
a 108x192 logical grid upscaled with nearest-neighbour.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image

import pixel_engine as pe

OUT_DIR = os.path.join(tempfile.gettempdir(), "slop-engine-2-checks")
os.makedirs(OUT_DIR, exist_ok=True)
scene_path = os.path.join(OUT_DIR, "scene.png")
sprite_path = os.path.join(OUT_DIR, "sprite.png")

scene = pe.generate_pixel_art("isaac newton sleeping under an apple tree", "7", scene_path, prefer_local=True)
sprite = pe.generate_pixel_art("isaac newton portrait", "9", sprite_path, prefer_local=True, sprite=True)
print(scene)
print(sprite)

allowed = {(int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)) for h in pe.BUBBLEGUM_16}


def _pixels(img: Image.Image) -> list:
    """Pillow >= 11 exposes get_flattened_data(); older versions only getdata()."""
    fn = getattr(img, "get_flattened_data", None) or img.getdata
    return list(fn())


failures = []
for path in (scene_path, sprite_path):
    im = Image.open(path).convert("RGB")
    if im.size != (pe.PIXEL_GRID_W * 10, pe.PIXEL_GRID_H * 10):
        failures.append(f"{path} size {im.size}")
    colors = {color for _count, color in im.getcolors(maxcolors=1 << 24)}
    off_palette = colors - allowed
    cells = im.resize((pe.PIXEL_GRID_W, pe.PIXEL_GRID_H), Image.Resampling.NEAREST)
    rebuilt = cells.resize((im.size[0], im.size[1]), Image.Resampling.NEAREST)
    uniform = _pixels(im) == _pixels(rebuilt)
    print(os.path.basename(path), im.size, "colors", len(colors),
          "off-palette", len(off_palette), "10x10 cells", uniform)
    if off_palette:
        failures.append(f"{path} off-palette {sorted(off_palette)[:4]}")
    if not uniform:
        failures.append(f"{path} is not a uniform 10x10 grid upscale")
print("outputs:", OUT_DIR)
if failures:
    raise SystemExit(f"FAILED: {failures}")
print("PASS: strict Bubblegum-16 palette on a 108x192 grid at 1080x1920")
