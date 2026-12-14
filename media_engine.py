"""Timeline audio/video assembly for the AI pixel-art (Dead Cells style) pipeline.

Deliberately contains ZERO network calls and ZERO image scraping: every visual is painted
by `pixel_engine.py` from the locked concept bible (commercial-safe for YouTube), and the
only audio inputs are the edge-tts/gTTS voiceover, a locally synthesized ambient bed and a
locally synthesized whoosh. `compile_timeline()` stitches those into the deliverable.
"""
import os
import subprocess

import pixel_engine


def validate_media(path: str) -> bool:
    if not path or not os.path.exists(path) or os.path.getsize(path) < 1024:
        return False
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=10,
        )
        return res.returncode == 0 and bool(res.stdout.strip())
    except Exception:
        return False


def render_pixel_clip(scene_choreo: dict, sprite_map: dict, palette: dict, idx: int,
                      duration: float, out_dir: str) -> dict:
    """Render one pixel choreography scene to media/clip_<idx>.mp4 (procedural only)."""
    return pixel_engine.render_scene_mp4(scene_choreo, sprite_map, palette, idx, duration, out_dir)


MUSIC_BED_FILE = "auto_ambient.mp3"
MUSIC_BED_WEB = f"/shared/{MUSIC_BED_FILE}"


def ensure_music_bed(base_dir: str = ".") -> str:
    """Synthesize a quiet, seamless 24s ambient pad so the A2 music leg is never empty.

    A4-style sines (110/164.81/220 Hz) + slow tremolo; 24s loops cleanly at every frequency
    and the tremolo period (0.25 Hz) divides the length, so `-stream_loop -1` has no click.
    """
    out = os.path.join(base_dir, "shared", MUSIC_BED_FILE)
    if os.path.exists(out) and os.path.getsize(out) > 4096:
        return out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    vf = (
        "[0:a][1:a][2:a]amix=inputs=3:duration=longest:normalize=0,"
        "tremolo=f=0.25:d=0.35,volume=0.5,"
        "aformat=sample_fmts=s16:sample_rates=44100:channel_layouts=stereo[aout]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "sine=frequency=110:duration=24",
        "-f", "lavfi", "-i", "sine=frequency=164.81:duration=24",
        "-f", "lavfi", "-i", "sine=frequency=220:duration=24",
        "-filter_complex", vf, "-map", "[aout]", "-t", "24",
        "-c:a", "libmp3lame", "-b:a", "128k",
        out,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 4096:
        return out
    return ""


def ensure_whoosh_sfx(base_dir: str = ".") -> str:
    shared_dir = os.path.join(base_dir, "shared")
    os.makedirs(shared_dir, exist_ok=True)
    whoosh_path = os.path.join(shared_dir, "auto_whoosh.wav")
    if os.path.exists(whoosh_path) and os.path.getsize(whoosh_path) > 512:
        return whoosh_path
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "anoisesrc=d=0.30:c=pink:r=44100:a=0.6",
        "-af", "bandpass=f=700:width_type=h:w=900,afade=t=in:ss=0:d=0.08,afade=t=out:st=0.12:d=0.18",
        "-ar", "44100", "-ac", "2",
        whoosh_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and os.path.exists(whoosh_path):
        return whoosh_path
    return ""


# Calm xfade vocabulary: only the three cleanest transitions ship. Hard wipes and slides
# read as cheap "video template" energy, so stored projects are normalized onto these.
XFADE_TRANSITIONS = ("dissolve", "smoothleft", "fadeblack")
XFADE_DUR = 0.22


def compile_timeline(project: dict, out_path: str, base_dir: str = ".",
                     fast: bool = False) -> dict:
    """Stitch V1 + audio into final.mp4.

    `fast=True` keeps every output property that matters (1080x1920, 60fps,
    yuv420p, tv range, aac) but trades quality for speed: ultrafast/crf26 encode
    and a plain volume trim instead of two-pass loudnorm. Draft builds and the
    e2e smoke test use it.
    """
    tracks = project["tracks"]
    v1 = tracks.get("v1", [])
    if not v1:
        return {"ok": False, "error": "Timeline V1 has no clips."}

    def resolve_path(web_or_fs: str) -> str:
        if not web_or_fs:
            return ""
        rel = web_or_fs.lstrip("/")
        if os.path.exists(rel):
            return rel
        return os.path.join(base_dir, rel)

    inputs = []
    filters = []
    durations = []

    for idx, clip in enumerate(v1):
        src = resolve_path(clip["src"])
        if not validate_media(src):
            return {"ok": False, "error": f"Invalid or missing clip file: {clip['src']}"}
        dur = max(0.8, float(clip.get("duration", 3.5)))
        trim_in = max(0.0, float(clip.get("trim_in", 0.0)))
        durations.append(dur)

        if src.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            frames = max(60, int(dur * 60) + 15)
            inputs += ["-i", src]
            filters.append(
                f"[{idx}:v]scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
                f"zoompan=z='min(zoom+0.0003,1.04)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=60,"
                f"trim=duration={dur:.3f},setsar=1,scale=in_range=auto:out_range=tv,format=yuv420p,setpts=PTS-STARTPTS[v{idx}]"
            )
        else:
            inputs += ["-ss", f"{trim_in:.3f}", "-t", f"{dur:.3f}", "-i", src]
            filters.append(
                f"[{idx}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"fps=60,setsar=1,scale=in_range=auto:out_range=tv,format=yuv420p,setpts=PTS-STARTPTS[v{idx}]"
            )

    xfade_dur = XFADE_DUR
    cut_timestamps = []
    if len(v1) == 1:
        last = "v0"
    else:
        last = "v0"
        offset = durations[0] - xfade_dur
        for idx in range(1, len(v1)):
            trans = str(v1[idx].get("transition", "dissolve")).lower()
            if trans not in XFADE_TRANSITIONS:
                trans = "dissolve" if idx % 2 == 1 else "smoothleft"
            out_lbl = f"xf{idx}"
            cut_ts = max(0.1, offset)
            cut_timestamps.append(cut_ts)
            filters.append(
                f"[{last}][v{idx}]xfade=transition={trans}:duration={xfade_dur}:offset={cut_ts:.3f}[{out_lbl}]"
            )
            last = out_lbl
            offset += durations[idx] - xfade_dur

    # Color grade + optional burn-in captions
    t1 = tracks.get("t1_captions", {})
    subs_src = resolve_path(t1.get("src", ""))
    # Art is already cel-shaded on a 48-colour adaptive palette: a flat grade (no vignette
    # or saturation push) keeps every cluster exactly as painted.
    grade = f"[{last}]eq=contrast=1.02:saturation=1.0"
    if t1.get("enabled", True) and subs_src and os.path.exists(subs_src):
        subs_esc = os.path.abspath(subs_src).replace("\\", "/").replace(":", "\\:")
        # Normalize range as the very last step so browsers never see the "j" (yuvj420p) variant.
        filters.append(f"{grade},ass='{subs_esc}',scale=in_range=auto:out_range=tv,format=yuv420p[vfinal]")
    else:
        filters.append(f"{grade},scale=in_range=auto:out_range=tv,format=yuv420p[vfinal]")

    # Audio A1 (Voice) + A2 (Music) + Pro Whoosh SFX at xfade cuts
    a1 = tracks.get("a1_voice", {})
    a2 = tracks.get("a2_music", {})
    voice_src = resolve_path(a1.get("src", ""))
    music_src = resolve_path(a2.get("src", ""))
    total_dur = max(0.5, sum(durations) - xfade_dur * max(0, len(durations) - 1))

    next_idx = len(v1)
    audio_streams = []
    if voice_src and os.path.exists(voice_src):
        v_idx = next_idx
        next_idx += 1
        inputs += ["-i", voice_src]
        v_vol = 0.0 if a1.get("muted") else float(a1.get("volume", 1.0))
        if fast:
            filters.append(f"[{v_idx}:a]volume={v_vol:.2f}[avoice]")
        else:
            filters.append(f"[{v_idx}:a]loudnorm=I=-14:TP=-1.5:LRA=11,volume={v_vol:.2f}[avoice]")
        audio_streams.append("[avoice]")

        if music_src and os.path.exists(music_src) and not a2.get("muted"):
            m_idx = next_idx
            next_idx += 1
            m_vol = float(a2.get("volume", 0.12))
            # `-stream_loop -1` alone never EOFs, so +faststart would never write the moov atom
            # (0-byte final.mp4 while ffmpeg spins forever). Bound the looped input to the cut.
            inputs += ["-stream_loop", "-1", "-t", f"{total_dur:.3f}", "-i", music_src]
            filters.append(f"[{m_idx}:a]volume={m_vol:.2f}[amusic]")
            audio_streams.append("[amusic]")

    if len(v1) > 1 and cut_timestamps:
        whoosh_path = ensure_whoosh_sfx(base_dir)
        if whoosh_path and os.path.exists(whoosh_path):
            w_idx = next_idx
            next_idx += 1
            inputs += ["-i", whoosh_path]
            if len(cut_timestamps) == 1:
                delay_ms = max(0, int(round(cut_timestamps[0] * 1000)))
                filters.append(f"[{w_idx}:a]adelay={delay_ms}:all=1,volume=0.14[awhoosh]")
            else:
                split_lbls = "".join(f"[ws{k}]" for k in range(len(cut_timestamps)))
                filters.append(f"[{w_idx}:a]asplit={len(cut_timestamps)}{split_lbls}")
                delayed_lbls = []
                for k, ts in enumerate(cut_timestamps):
                    delay_ms = max(0, int(round(ts * 1000)))
                    filters.append(f"[ws{k}]adelay={delay_ms}:all=1,volume=0.14[wd{k}]")
                    delayed_lbls.append(f"[wd{k}]")
                filters.append(
                    f"{''.join(delayed_lbls)}amix=inputs={len(cut_timestamps)}:normalize=0[awhoosh]"
                )
            audio_streams.append("[awhoosh]")

    if len(audio_streams) == 1:
        audio_map = audio_streams[0]
    elif len(audio_streams) > 1:
        dur_mode = "first" if "[avoice]" in audio_streams else "longest"
        filters.append(
            f"{''.join(audio_streams)}amix=inputs={len(audio_streams)}:duration={dur_mode}:dropout_transition=2:normalize=0[afinal]"
        )
        audio_map = "[afinal]"
    else:
        audio_map = None

    cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters), "-map", "[vfinal]"]
    if audio_map:
        cmd += ["-map", audio_map, "-c:a", "aac", "-b:a", "192k"]
    cmd += [
        "-c:v", "libx264", "-preset", "ultrafast" if fast else "veryfast",
        "-crf", "26" if fast else "16",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-movflags", "+faststart",
        "-color_range", "tv", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709",
        "-t", f"{total_dur:.3f}",
        "-shortest", out_path,
    ]

    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"FFmpeg timed out after 900s (output {out_path})"}
    if res.returncode != 0:
        return {"ok": False, "error": res.stderr[-800:]}
    return {"ok": True, "path": out_path}


