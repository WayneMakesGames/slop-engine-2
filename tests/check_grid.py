"""Strict art-grid check: 1080x1920, 432x768/128x128 lattice, <=64 colours, no dither noise.

Runs fully offline by feeding a synthetic high-detail image through the same
`pixel_engine._pixel_grid` post-process used for real AI output, then verifies:
  * the logical grid is 432x768 (128x128 for sprites) and the deliverable 1080x1920,
  * at most ART_COLORS adaptive colours (sprite cards reuse a dominant-colour backdrop),
    which is only possible with dithering disabled - Floyd-Steinberg noise would
    explode the colour count and destroy the cel-shaded clusters,
  * every output pixel is an exact NEAREST upscale of the logical grid,
  * the procedural painters/local draft renderer are gone.
"""
import inspect
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image

import pixel_engine as pe

OUT_DIR = os.path.join(tempfile.gettempdir(), "slop-engine-2-grid")
os.makedirs(OUT_DIR, exist_ok=True)

# Deterministic, high-detail fixture: smooth gradients in all three channels give
# far more source colours than the 64-colour budget, so a dithered quantizer would
# blow past it immediately.
base = Image.effect_noise((540, 960), 70).convert("RGB")
r = base.getchannel("R")
g = base.getchannel("G").rotate(90, expand=False)
b = Image.linear_gradient("L").resize((540, 960))
fixture = Image.merge("RGB", (r, g, b))

scene = pe._pixel_grid(fixture)
sprite = pe._pixel_grid(fixture, sprite=True)
scene_path = os.path.join(OUT_DIR, "scene.png")
sprite_path = os.path.join(OUT_DIR, "sprite.png")
scene.save(scene_path)
sprite.save(sprite_path)


def _pixels(img: Image.Image) -> list:
    """Pillow >= 11 exposes get_flattened_data(); older versions only getdata()."""
    fn = getattr(img, "get_flattened_data", None) or img.getdata
    return list(fn())


failures = []
expected_size = (pe.OUT_W, pe.OUT_H)
if (pe.ART_GRID_W, pe.ART_GRID_H) != (432, 768):
    failures.append(f"art grid is {pe.ART_GRID_W}x{pe.ART_GRID_H}, expected 432x768")
if pe.SPRITE_SIZE != 128:
    failures.append(f"sprite grid is {pe.SPRITE_SIZE}, expected 128")
if pe.ART_COLORS != 64:
    failures.append(f"colour budget is {pe.ART_COLORS}, expected 64")
for path, im in ((scene_path, scene), (sprite_path, sprite)):
    if im.size != expected_size:
        failures.append(f"{path} size {im.size}, expected {expected_size}")
    colors = {color for _count, color in im.getcolors(maxcolors=1 << 24)}
    cells = im.resize((pe.ART_GRID_W, pe.ART_GRID_H), Image.Resampling.NEAREST)
    rebuilt = cells.resize(im.size, Image.Resampling.NEAREST)
    uniform = _pixels(im) == _pixels(rebuilt)
    print(os.path.basename(path), im.size, "colors", len(colors),
          f"(budget {pe.ART_COLORS})", f"{pe.ART_GRID_W}x{pe.ART_GRID_H} lattice", uniform)
    if len(colors) > pe.ART_COLORS:
        failures.append(f"{path} has {len(colors)} colours (budget {pe.ART_COLORS}) - dithering is on")
    if not uniform:
        failures.append(f"{path} is not an exact NEAREST upscale of the "
                        f"{pe.ART_GRID_W}x{pe.ART_GRID_H} grid")

# The blocky procedural fallback and local draft painter must not exist.
retired = ("draw_sprite_64", "draw_sprite_frame", "render_scene_frame", "render_scene_frames",
           "render_scene_gif", "render_scene_mp4", "render_sprite_preview", "_local_image",
           "_draw_background", "_draw_human", "_draw_vehicle", "_draw_animal", "_draw_prop")
leftovers = [name for name in retired if hasattr(pe, name)]
if leftovers:
    failures.append(f"procedural painters still exposed: {leftovers}")
if "prefer_local" in inspect.signature(pe.generate_pixel_art).parameters:
    failures.append("generate_pixel_art still accepts prefer_local (code-drawn fallback)")
if "is_sprite" not in inspect.signature(pe.generate_pixel_art).parameters:
    failures.append("generate_pixel_art is missing the is_sprite parameter")
if tuple(pe.CAMERAS) != ("zoom_in", "zoom_out", "pan_left", "micro_shake"):
    failures.append(f"CAMERAS is {pe.CAMERAS!r}, expected the calm 4-move vocabulary")
for phrase in ("Dead Cells", "Octopath Traveler", "realistic human anatomy",
               "expressive faces", "NOT minecraft", "NOT voxel", "NOT blocky",
               "NOT chibi", "no text"):
    if phrase not in pe.ART_STYLE:
        failures.append(f"ART_STYLE is missing {phrase!r}")

print("outputs:", OUT_DIR)
if failures:
    raise SystemExit(f"FAILED: {failures}")
print(f"PASS: exact {pe.ART_GRID_W}x{pe.ART_GRID_H} / {pe.SPRITE_SIZE}x{pe.SPRITE_SIZE} lattice, "
      f"<= {pe.ART_COLORS} adaptive colours, no dither noise, 1080x1920 nearest upscale, "
      "no procedural painters")

