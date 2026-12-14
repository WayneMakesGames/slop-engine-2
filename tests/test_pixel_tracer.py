"""Self-tests for `pixel_tracer.py` (Slop Engine 4 smart Bubblegum-16 tracer).

Usage:
    python tests/test_pixel_tracer.py [--out-dir DIR]

Builds a synthetic nebula + ringed-planet image, traces it in all three styles
(``bubblegum16``, ``retro32``, ``photo``), asserts 1080x1920 output dimensions
and asserts ``bubblegum16`` uses <= 16 unique colours drawn only from the
Bubblegum-16 palette (with an active silhouette ink mask). When FFmpeg is
available it also traces a tiny synthetic clip to verify the video path
(1080x1920, yuv420p, 30fps).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pixel_tracer as pt

OUT_W, OUT_H = 1080, 1920
INK_PACKED = (0x16 << 16) | (0x17 << 8) | 0x1A


def make_nebula(path, w=1280, h=720):
    """Synthesize a colourful nebula backdrop with a ringed gas giant."""
    rng = np.random.default_rng(7)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u = x / (w - 1)
    v = y / (h - 1)

    img = np.zeros((h, w, 3), np.float32)
    img[..., 0] = 12.0 + 45.0 * v + 25.0 * u
    img[..., 1] = 10.0 + 20.0 * u
    img[..., 2] = 45.0 + 70.0 * (1.0 - v * 0.6)

    blobs = [
        (0.28, 0.42, 0.22, (210.0, 40.0, 120.0), 0.90),
        (0.52, 0.30, 0.18, (255.0, 140.0, 40.0), 0.80),
        (0.74, 0.55, 0.20, (60.0, 190.0, 220.0), 0.70),
        (0.40, 0.72, 0.16, (120.0, 70.0, 220.0), 0.60),
    ]
    for cx, cy, rad, col, amp in blobs:
        d2 = ((u - cx) ** 2 + ((v - cy) * (h / w)) ** 2) / (rad ** 2)
        g = np.exp(-d2 * 2.4) * amp
        for c in range(3):
            img[..., c] += g * col[c]

    for _ in range(260):
        sx = int(rng.integers(0, w))
        sy = int(rng.integers(0, h))
        b = float(rng.uniform(160.0, 255.0))
        img[sy, sx] = (b, b, min(255.0, b + 10.0))

    px, py, pr = w * 0.66, h * 0.46, h * 0.23
    dx = x - px
    dy = y - py
    dist = np.sqrt(dx * dx + dy * dy)
    planet = dist <= pr
    band = 0.5 + 0.5 * np.sin((y - py) / pr * 7.0 + dx / pr * 1.8)
    light = np.clip(1.05 - dist / (pr * 2.1), 0.35, 1.10)
    chans = (
        235.0 - 70.0 * band + 25.0 * (dx / pr),
        130.0 - 45.0 * band + 20.0 * (dx / pr),
        190.0 - 60.0 * band,
    )
    for c, ch in enumerate(chans):
        img[..., c] = np.where(planet, np.clip(ch * light, 0.0, 255.0), img[..., c])

    ring = (
        ((dx / (pr * 1.75)) ** 2 + (dy / (pr * 0.45)) ** 2 <= 1.0)
        & ((dx / (pr * 1.35)) ** 2 + (dy / (pr * 0.30)) ** 2 >= 1.0)
        & ~planet
    )
    phase = np.arctan2(dy, dx)
    ring_col = np.stack([
        250.0 - 40.0 * np.sin(phase * 3.0),
        190.0 + 30.0 * np.cos(phase * 2.0),
        90.0 + 60.0 * np.sin(phase),
    ], axis=-1)
    img[ring] = ring_col[ring]

    arr = np.clip(img, 0, 255).astype(np.uint8)
    Image.fromarray(arr).save(path)
    return path


def packed_pixels(img):
    arr = np.asarray(img.convert("RGB"), dtype=np.uint32)
    return (arr[..., 0] << 16) | (arr[..., 1] << 8) | arr[..., 2]


def ffprobe_video(path):
    exe = shutil.which("ffprobe") or "ffprobe"
    out = subprocess.check_output([
        exe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,pix_fmt,r_frame_rate,nb_frames:format=duration",
        "-of", "json", path,
    ], text=True)
    data = json.loads(out)
    stream = data["streams"][0]
    stream["format_duration"] = float(data["format"]["duration"])
    return stream


def make_clip(path, w=640, h=360, seconds=1.2):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    subprocess.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=30:duration={seconds}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", path,
    ], check=True, capture_output=True)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="pixel_tracer self-test")
    ap.add_argument("--out-dir", default="", help="optional folder to keep sample outputs")
    args = ap.parse_args(argv)

    checks = []

    def check(name, ok, detail=""):
        checks.append(bool(ok))
        tail = f" — {detail}" if detail else ""
        print(f"[{'PASS' if ok else 'FAIL'}] {name}{tail}")

    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="pxtest_") as tmp:
        src = make_nebula(os.path.join(tmp, "nebula.png"))
        print(f"synthetic source: {src} {Image.open(src).size}")

        results = {}
        for style in ("bubblegum16", "retro32", "photo"):
            out = os.path.join(tmp, f"{style}.png")
            ts = time.time()
            pt.trace_image_to_pixel_art(src, out, style=style)
            dt = time.time() - ts
            with Image.open(out) as im:
                size = im.size
            results[style] = out
            check(
                f"{style} output is 1080x1920",
                size == (OUT_W, OUT_H),
                f"{size[0]}x{size[1]} in {dt:.2f}s, {os.path.getsize(out) / 1024:.0f} KB",
            )

        with Image.open(results["bubblegum16"]) as im:
            uniq = np.unique(packed_pixels(im))
            packed = packed_pixels(im)
        check(
            "bubblegum16 uses <= 16 unique colours",
            len(uniq) <= 16,
            f"{len(uniq)} unique colours",
        )
        pal_packed = {(r << 16) | (g << 8) | b for (r, g, b) in pt.PALETTE_RGB}
        off = [int(c) for c in uniq if int(c) not in pal_packed]
        check(
            "bubblegum16 colours are all in BUBBLEGUM_16",
            not off,
            "exact palette match" if not off else f"off-palette: {off[:4]}",
        )
        ink_px = int(np.count_nonzero(packed == INK_PACKED))
        check(
            "bubblegum16 silhouette ink mask is active",
            ink_px > 0,
            f"{ink_px:,} ink px ({100.0 * ink_px / packed.size:.2f}% of pixels)",
        )

        no_ink = os.path.join(tmp, "outline0.png")
        pt.trace_image_to_pixel_art(
            src, no_ink, style="bubblegum16", outline_strength=0.0
        )
        with Image.open(no_ink) as im:
            ink0 = int(np.count_nonzero(packed_pixels(im) == INK_PACKED))
        check(
            "outline_strength=0 removes the ink mask",
            ink0 < ink_px,
            f"ink px {ink0:,} without outline vs {ink_px:,} with 0.35",
        )

        hi_grid = os.path.join(tmp, "grid180.png")
        pt.trace_image_to_pixel_art(
            src, hi_grid, style="bubblegum16", grid_w=180, grid_h=320
        )
        with Image.open(hi_grid) as im:
            size_hi = im.size
            u_hi = len(np.unique(packed_pixels(im)))
        check(
            "grid 180x320 -> 1080x1920, <= 16 colours",
            size_hi == (OUT_W, OUT_H) and u_hi <= 16,
            f"{size_hi[0]}x{size_hi[1]}, {u_hi} colours",
        )

        with Image.open(results["retro32"]) as im:
            u32 = len(np.unique(packed_pixels(im)))
        check("retro32 uses <= 32 unique colours", u32 <= 32, f"{u32} unique colours")
        with Image.open(results["photo"]) as im:
            up = len(np.unique(packed_pixels(im)))
        check(
            "photo is not quantized (> 1000 colours)", up > 1000, f"{up} unique colours"
        )

        try:
            import pixel_engine as pe
            same = list(pe.BUBBLEGUM_16) == list(pt.BUBBLEGUM_16)
            check("BUBBLEGUM_16 matches pixel_engine", same)
        except Exception as exc:  # pragma: no cover - optional parity check
            print(f"[SKIP] pixel_engine parity: {exc}")

        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            clip = make_clip(os.path.join(tmp, "clip.mp4"))
            traced = os.path.join(tmp, "clip_traced.mp4")
            ts = time.time()
            pt.trace_video_to_pixel_art(
                clip, traced, style="bubblegum16", max_duration=1.0, fps=12
            )
            dt = time.time() - ts
            meta = ffprobe_video(traced)
            check(
                "video bubblegum16 -> 1080x1920 yuv420p 30fps",
                meta["width"] == OUT_W
                and meta["height"] == OUT_H
                and meta["pix_fmt"] == "yuv420p"
                and meta["r_frame_rate"] == "30/1",
                f"{meta['width']}x{meta['height']} {meta['pix_fmt']} "
                f"{meta['r_frame_rate']} dur={meta['format_duration']:.2f}s "
                f"in {dt:.2f}s, {os.path.getsize(traced) / 1024:.0f} KB",
            )
            check(
                "video duration capped by max_duration",
                0.5 <= meta["format_duration"] <= 1.15,
                f"duration={meta['format_duration']:.3f}s (max_duration=1.0)",
            )
            photo_clip = os.path.join(tmp, "clip_photo.mp4")
            ts = time.time()
            pt.trace_video_to_pixel_art(
                clip, photo_clip, style="photo", max_duration=1.0, fps=12
            )
            dt = time.time() - ts
            meta_p = ffprobe_video(photo_clip)
            check(
                "video photo -> 1080x1920 yuv420p 30fps",
                meta_p["width"] == OUT_W
                and meta_p["height"] == OUT_H
                and meta_p["pix_fmt"] == "yuv420p"
                and meta_p["r_frame_rate"] == "30/1",
                f"{meta_p['width']}x{meta_p['height']} {meta_p['pix_fmt']} "
                f"{meta_p['r_frame_rate']} dur={meta_p['format_duration']:.2f}s "
                f"in {dt:.2f}s",
            )
            results["clip_traced.mp4"] = traced
        else:
            print("[SKIP] video checks: ffmpeg/ffprobe not on PATH")

        if args.out_dir:
            os.makedirs(args.out_dir, exist_ok=True)
            for name, path in results.items():
                target = name if os.path.splitext(name)[1] else name + ".png"
                shutil.copyfile(path, os.path.join(args.out_dir, target))
            print(f"kept samples in {os.path.abspath(args.out_dir)}")

    passed = sum(1 for c in checks if c)
    print(f"\n{passed}/{len(checks)} checks passed in {time.time() - t0:.2f}s")
    if passed == len(checks):
        print("PIXEL TRACER TESTS: ALL PASS")
        return 0
    print("PIXEL TRACER TESTS: FAILURES")
    return 1


if __name__ == "__main__":
    sys.exit(main())
