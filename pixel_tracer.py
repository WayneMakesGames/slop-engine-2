"""Smart Bubblegum-16 pixel tracer for real media (Slop Engine 4).

CPU-only (Pillow + NumPy, no scipy/torch). Three styles:

  * ``photo``       - clean 1080x1920 cover-crop with a slight contrast polish.
  * ``retro32``     - cover-crop, pre-clean, downscale to the pixel grid,
                      adaptive 32-colour median-cut, NEAREST upscale.
  * ``bubblegum16`` - cover-crop, edge-preserving pre-clean, Sobel silhouette
                      ink mask, CIELAB nearest-colour snap to BUBBLEGUM_16 with
                      subtle 4x4 Bayer dithering, NEAREST upscale.

CLI:
    python pixel_tracer.py --image in.jpg --out out.png --style bubblegum16
    python pixel_tracer.py --video in.mp4 --out out.mp4 --style bubblegum16
"""
import argparse
import glob
import math
import os
import shutil
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

OUT_W, OUT_H = 1080, 1920
DEFAULT_GRID = (135, 240)
STYLES = ("bubblegum16", "retro32", "photo")

# Exact Bubblegum-16 palette (kept in sync with pixel_engine.BUBBLEGUM_16).
BUBBLEGUM_16 = [
    "#16171a", "#7f0622", "#d62411", "#ff8426", "#ffd100", "#fafdff",
    "#ff80a4", "#ff2674", "#94216a", "#430067", "#234975", "#68aed4",
    "#bfff3c", "#10d275", "#007899", "#002859",
]
INK_INDEX = 0  # #16171a


def _hex_to_rgb(h):
    h = str(h).strip().lower().lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


_PALETTE_RGB = np.array([_hex_to_rgb(c) for c in BUBBLEGUM_16], dtype=np.uint8)
PALETTE_RGB = tuple(tuple(int(v) for v in row) for row in _PALETTE_RGB)

# sRGB (D65) -> linear RGB -> XYZ (D65) -> CIELAB, pure NumPy.
_RGB_TO_XYZ = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
], dtype=np.float32)
_WHITE_D65 = np.array([0.95047, 1.00000, 1.08883], dtype=np.float32)
_LAB_EPS = (6.0 / 29.0) ** 3
_LAB_KAPPA = 3.0 * (6.0 / 29.0) ** 2
_LAB_OFFSET = 4.0 / 29.0


def srgb_to_lab(rgb):
    """Convert uint8 RGB array (..., 3) to CIELAB float32 (..., 3)."""
    arr = np.asarray(rgb, dtype=np.float32) / 255.0
    lin = np.where(arr <= 0.04045, arr / 12.92, ((arr + 0.055) / 1.055) ** 2.4)
    xyz = (lin @ _RGB_TO_XYZ.T) / _WHITE_D65
    f = np.where(
        xyz > _LAB_EPS,
        np.cbrt(np.maximum(xyz, 0.0)),
        xyz / _LAB_KAPPA + _LAB_OFFSET,
    )
    lab_l = 116.0 * f[..., 1] - 16.0
    lab_a = 500.0 * (f[..., 0] - f[..., 1])
    lab_b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([lab_l, lab_a, lab_b], axis=-1).astype(np.float32)


_PALETTE_LAB = srgb_to_lab(_PALETTE_RGB)

# 4x4 Bayer ordered-dither matrix, centred on zero (-0.47 .. +0.47).
_BAYER4 = (np.array([
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
], dtype=np.float32) + 0.5) / 16.0 - 0.5


def _load_rgb(src):
    """Load a path or PIL image as an RGB image (EXIF orientation applied)."""
    if isinstance(src, Image.Image):
        img = src.copy()
    else:
        with Image.open(src) as im:
            im.load()
            img = im.copy()
    try:
        img = ImageOps.exif_transpose(img)
    except Exception:
        pass
    return img.convert("RGB")


def _cover_crop(img, out_w=OUT_W, out_h=OUT_H):
    """Resize + centre-crop ``img`` so it exactly fills ``out_w x out_h``."""
    img = img.convert("RGB")
    sw, sh = img.size
    if sw <= 0 or sh <= 0:
        raise ValueError("image has no pixels")
    scale = max(out_w / float(sw), out_h / float(sh))
    nw = max(out_w, int(round(sw * scale)))
    nh = max(out_h, int(round(sh * scale)))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - out_w) // 2
    top = (nh - out_h) // 2
    return resized.crop((left, top, left + out_w, top + out_h))


def _preclean(img, contrast=1.18, saturation=1.20, smooth_blend=0.65):
    """Mild edge-preserving pre-clean: median blend + contrast + saturation."""
    med = img.filter(ImageFilter.MedianFilter(size=3))
    out = Image.blend(img, med, float(smooth_blend))
    out = ImageEnhance.Color(out).enhance(float(saturation))
    out = ImageEnhance.Contrast(out).enhance(float(contrast))
    return out


def _save_rgb(img, output_path):
    output_path = str(output_path)
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    ext = os.path.splitext(output_path)[1].lower()
    if ext in (".jpg", ".jpeg"):
        img.save(output_path, quality=92, subsampling=0)
    else:
        img.save(output_path)
    return output_path


def _sobel_edge_grid(clean_img, grid_w, grid_h):
    """Sobel luminance gradient at full res, box-averaged to the pixel grid.

    Returns a float32 (grid_h, grid_w) map normalized so the 98th percentile
    is 1.0; silhouette edges approach 1.0, flat areas approach 0.0.
    """
    arr = np.asarray(clean_img, dtype=np.float32) / 255.0
    gray = arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114
    p = np.pad(gray, 1, mode="edge")
    gx = (p[:-2, 2:] + 2.0 * p[1:-1, 2:] + p[2:, 2:]
          - p[:-2, :-2] - 2.0 * p[1:-1, :-2] - p[2:, :-2])
    gy = (p[2:, :-2] + 2.0 * p[2:, 1:-1] + p[2:, 2:]
          - p[:-2, :-2] - 2.0 * p[:-2, 1:-1] - p[:-2, 2:])
    mag = np.sqrt(gx * gx + gy * gy)
    # 8-bit carrier scaled so strong Sobel responses (~5.6 max) do not clip.
    carrier = np.clip(mag * 40.0, 0.0, 255.0).astype(np.uint8)
    small = Image.fromarray(carrier).resize(
        (grid_w, grid_h), Image.Resampling.BOX
    )
    edge = np.asarray(small, dtype=np.float32) / 255.0
    ref = float(np.percentile(edge, 98))
    if ref > 1e-6:
        edge = np.clip(edge / ref, 0.0, 1.0)
    else:
        edge = np.zeros_like(edge)
    return edge


def _keep_line_support(mask, radius=3, min_support=6, passes=2):
    """Drop isolated ink blobs but keep connected silhouette curves.

    A cell on a 1px-wide continuous curve has >= 6 neighbours inside its
    7x7 window; stars / texture speckles have 0-4. Two passes erase the
    centres of small blobs left behind after the first pass.
    """
    out = mask
    for _ in range(passes):
        h, w = out.shape
        m = out.astype(np.int16)
        padded = np.pad(m, radius, mode="constant")
        total = np.zeros_like(m)
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                total += padded[radius + dy:radius + dy + h,
                                radius + dx:radius + dx + w]
        out = out & ((total - m) >= min_support)
    return out


def _bubblegum_grid(clean_img, grid_w, grid_h, outline_strength=0.35):
    """Snap ``clean_img`` to a (grid_h, grid_w, 3) uint8 Bubblegum-16 grid."""
    edge = _sobel_edge_grid(clean_img, grid_w, grid_h)
    small = clean_img.resize((grid_w, grid_h), Image.Resampling.LANCZOS)
    rgb = np.asarray(small, dtype=np.uint8)
    lab = srgb_to_lab(rgb)

    strength = max(0.0, min(1.0, float(outline_strength)))
    ink = np.zeros((grid_h, grid_w), dtype=bool)
    if strength > 0.0:
        ink = edge > (1.0 - strength)
        if ink.any():
            ink = _keep_line_support(ink)

    if not ink.all():
        tile = np.tile(
            _BAYER4, (math.ceil(grid_h / 4), math.ceil(grid_w / 4))
        )[:grid_h, :grid_w]
        keep = (~ink).astype(np.float32)
        lab = lab.copy()
        lab[..., 0] += tile * 5.0 * keep   # subtle +/-2.5 L* ordered dither
        lab[..., 1] += tile * 2.0 * keep   # subtle +/-1.0 a* / b*
        lab[..., 2] += tile * 2.0 * keep

    flat = lab.reshape(-1, 3)
    idx = np.empty(flat.shape[0], dtype=np.int32)
    pal = _PALETTE_LAB
    step = 16384
    for start in range(0, flat.shape[0], step):
        chunk = flat[start:start + step]
        diff = chunk[:, None, :] - pal[None, :, :]
        idx[start:start + step] = (diff * diff).sum(axis=2).argmin(axis=1)

    out = _PALETTE_RGB[idx].reshape(grid_h, grid_w, 3)
    out[ink] = _PALETTE_RGB[INK_INDEX]  # ink silhouettes in #16171a
    return out


def trace_image_to_pixel_art(
    input_path,
    output_path,
    style="bubblegum16",
    grid_w=135,
    grid_h=240,
    outline_strength=0.35,
):
    """Trace one image (path or PIL image) into 1080x1920 pixel art.

    Styles: ``bubblegum16`` (CIELAB snap + ink), ``retro32`` (32-colour
    median cut), ``photo`` (clean cover-crop polish). Returns ``output_path``.
    """
    style = (style or "bubblegum16").strip().lower()
    if style not in STYLES:
        raise ValueError(f"unknown style {style!r}; expected one of {STYLES}")
    grid_w, grid_h = int(grid_w), int(grid_h)
    if grid_w < 8 or grid_h < 8:
        raise ValueError("grid_w/grid_h too small")

    src = _load_rgb(input_path)
    img = _cover_crop(src, OUT_W, OUT_H)

    if style == "photo":
        polished = ImageEnhance.Contrast(img).enhance(1.06)
        polished = ImageEnhance.Sharpness(polished).enhance(1.04)
        return _save_rgb(polished, output_path)

    if style == "retro32":
        clean = _preclean(img, contrast=1.10, saturation=1.12, smooth_blend=0.50)
        small = clean.resize((grid_w, grid_h), Image.Resampling.LANCZOS)
        quant = small.quantize(
            colors=32, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE
        )
        out = quant.convert("RGB").resize((OUT_W, OUT_H), Image.Resampling.NEAREST)
        return _save_rgb(out, output_path)

    clean = _preclean(img)
    grid = _bubblegum_grid(clean, grid_w, grid_h, outline_strength=outline_strength)
    out = Image.fromarray(grid).resize(
        (OUT_W, OUT_H), Image.Resampling.NEAREST
    )
    return _save_rgb(out, output_path)


def _ffmpeg_bin(name="ffmpeg"):
    env_var = "FFMPEG_BIN" if name == "ffmpeg" else "FFPROBE_BIN"
    cand = (os.environ.get(env_var) or "").strip().strip('"')
    if cand:
        return cand
    return shutil.which(name) or name


def _run(cmd, timeout=300):
    kwargs = {}
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kwargs)
    if proc.returncode != 0:
        tail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[-1200:]
        raise RuntimeError(
            f"{os.path.basename(str(cmd[0]))} failed ({proc.returncode}): {tail}"
        )
    return proc


def trace_video_to_pixel_art(
    input_mp4,
    output_mp4,
    style="bubblegum16",
    max_duration=6.0,
    fps=12,
    grid_w=135,
    grid_h=240,
    outline_strength=0.35,
):
    """Trim/trace/encode a clip to 1080x1920 30fps yuv420p H.264.

    ``photo`` re-encodes in one FFmpeg pass. Pixel styles extract frames at
    ``fps`` (capped at ``max_duration``), trace every frame through
    ``trace_image_to_pixel_art`` and re-encode at 30fps so motion stays
    chunky and authentic without leaving the CPU. Returns ``output_mp4``.
    """
    style = (style or "bubblegum16").strip().lower()
    if style not in STYLES:
        raise ValueError(f"unknown style {style!r}; expected one of {STYLES}")
    max_duration = max(0.1, float(max_duration))
    fps = max(1, min(30, int(fps)))
    grid_w, grid_h = int(grid_w), int(grid_h)
    output_mp4 = str(output_mp4)
    out_dir = os.path.dirname(os.path.abspath(output_mp4))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    ffmpeg = _ffmpeg_bin("ffmpeg")
    range_fix = "scale=in_range=auto:out_range=tv,format=yuv420p"
    enc = [
        "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
    ]

    if style == "photo":
        vf = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,fps=30,eq=contrast=1.05:saturation=1.04,"
            + range_fix
        )
        _run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-t", f"{max_duration:.3f}", "-i", str(input_mp4),
            "-vf", vf, "-r", "30",
        ] + enc + [output_mp4])
        return output_mp4

    tmp = tempfile.mkdtemp(prefix="pixeltrace_")
    try:
        max_frames = max(1, int(math.ceil(max_duration * fps)))
        extract_pat = os.path.join(tmp, "src_%05d.png")
        _run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-t", f"{max_duration:.3f}", "-i", str(input_mp4),
            "-vf", (
                f"fps={fps},scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920"
            ),
            "-frames:v", str(max_frames), extract_pat,
        ])
        frames = sorted(glob.glob(os.path.join(tmp, "src_*.png")))
        if not frames:
            raise RuntimeError(f"ffmpeg extracted no frames from {input_mp4}")

        for i, frame in enumerate(frames, start=1):
            trace_image_to_pixel_art(
                frame,
                os.path.join(tmp, f"trc_{i:05d}.png"),
                style=style,
                grid_w=grid_w,
                grid_h=grid_h,
                outline_strength=outline_strength,
            )

        _run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", str(fps),
            "-i", os.path.join(tmp, "trc_%05d.png"),
            "-vf", "scale=1080:1920," + range_fix,
            "-r", "30",
        ] + enc + [output_mp4])
        return output_mp4
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Smart Bubblegum-16 pixel tracer")
    ap.add_argument("--image", help="input image path")
    ap.add_argument("--video", help="input video path")
    ap.add_argument("--out", required=True, help="output path")
    ap.add_argument("--style", default="bubblegum16", choices=list(STYLES))
    ap.add_argument("--grid", default="135x240", help="pixel grid, e.g. 135x240")
    ap.add_argument("--outline", type=float, default=0.35)
    ap.add_argument("--max-duration", type=float, default=6.0)
    ap.add_argument("--fps", type=int, default=12)
    args = ap.parse_args(argv)

    try:
        gw, gh = [int(v) for v in args.grid.lower().split("x", 1)]
    except Exception:
        ap.error("--grid must look like 135x240")
    if args.video:
        path = trace_video_to_pixel_art(
            args.video, args.out, style=args.style,
            max_duration=args.max_duration, fps=args.fps,
            grid_w=gw, grid_h=gh, outline_strength=args.outline,
        )
    elif args.image:
        path = trace_image_to_pixel_art(
            args.image, args.out, style=args.style,
            grid_w=gw, grid_h=gh, outline_strength=args.outline,
        )
    else:
        ap.error("pass --image or --video")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
