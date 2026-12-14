"""Strict art-grid check: 1080x1920, uniform 5x5 cells, <=48 adaptive colours, no dither noise.

Runs fully offline by painting with the deterministic local draft renderer, then
verifies the Dead Cells-style post-process:
  * exactly 216x384 logical pixels upscaled with nearest-neighbour (5x5 cells), and
  * at most ART_COLORS adaptive colours (sprite cards add one flat backdrop),
    which is only possible with dithering disabled - Floyd-Steinberg noise would
    explode the colour count and destroy the cel-shaded clusters.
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


def _pixels(img: Image.Image) -> list:
    """Pillow >= 11 exposes get_flattened_data(); older versions only getdata()."""
    fn = getattr(img, "get_flattened_data", None) or img.getdata
    return list(fn())


failures = []
expected_size = (pe.ART_GRID_W * pe.ART_SCALE, pe.ART_GRID_H * pe.ART_SCALE)
for path, color_budget in ((scene_path, pe.ART_COLORS), (sprite_path, pe.ART_COLORS + 1)):
    im = Image.open(path).convert("RGB")
    if im.size != expected_size:
        failures.append(f"{path} size {im.size}, expected {expected_size}")
    colors = {color for _count, color in im.getcolors(maxcolors=1 << 24)}
    cells = im.resize((pe.ART_GRID_W, pe.ART_GRID_H), Image.Resampling.NEAREST)
    rebuilt = cells.resize(im.size, Image.Resampling.NEAREST)
    uniform = _pixels(im) == _pixels(rebuilt)
    print(os.path.basename(path), im.size, "colors", len(colors),
          f"(budget {color_budget})", f"{pe.ART_SCALE}x{pe.ART_SCALE} cells", uniform)
    if len(colors) > color_budget:
        failures.append(f"{path} has {len(colors)} colours (budget {color_budget}) - dithering is on")
    if not uniform:
        failures.append(f"{path} is not a uniform {pe.ART_SCALE}x{pe.ART_SCALE} grid upscale")
print("outputs:", OUT_DIR)
if failures:
    raise SystemExit(f"FAILED: {failures}")
print(f"PASS: crisp {pe.ART_GRID_W}x{pe.ART_GRID_H} grid, <= {pe.ART_COLORS} adaptive colours, "
      f"no dither noise, 1080x1920 nearest upscale")

