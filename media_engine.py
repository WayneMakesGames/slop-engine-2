"""Single-pass FFmpeg transcode for the Godot 4.8 Bubblegum-16 stage.

The only visual source of truth is the Godot Movie Maker AVI recorded by
`godot_engine.render_movie` (270x480 base stage at 30 fps). `compile_godot_timeline()`
upscales it 4x (NEAREST) to 1080x1920 and mixes the narration over a bounded
ambient music bed in ONE ffmpeg invocation. No Python pixel renderer, no .ass
overlay (the Godot HUD draws the PMD dialogue box), no network calls.
"""
import os
import subprocess


def validate_media(path: str) -> bool:
    if not path or not os.path.exists(path) or os.path.getsize(path) < 1024:
        return False
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
             "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=15,
        )
        return res.returncode == 0 and bool(res.stdout.strip())
    except Exception:
        return False


MUSIC_BED_FILE = "auto_ambient.mp3"
MUSIC_BED_WEB = f"/shared/{MUSIC_BED_FILE}"


def ensure_music_bed(base_dir: str = ".") -> str:
    """Synthesize a quiet, seamless 24s ambient pad so the A2 music leg is never empty."""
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
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "sine=frequency=110:duration=24",
        "-f", "lavfi", "-i", "sine=frequency=164.81:duration=24",
        "-f", "lavfi", "-i", "sine=frequency=220:duration=24",
        "-filter_complex", vf, "-map", "[aout]", "-t", "24",
        "-c:a", "libmp3lame", "-b:a", "128k", out,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return ""
    if res.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 4096:
        return out
    return ""



def _probe_duration(path: str) -> float:
    import shutil
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    try:
        res = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=20,
        )
        if res.returncode == 0:
            return float((res.stdout or "0").strip() or 0.0)
    except Exception:
        pass
    return 0.0


def compile_godot_timeline(avi_path: str, voice_mp3: str, music_mp3: str,
                           out_mp4: str, project: dict | None = None,
                           base_dir: str = ".", fast: bool = False) -> dict:
    """Transcode a Godot 4.8 Movie Maker AVI to the final 1080x1920 Short.

    Video: nearest-neighbour 4x upscale -> yuv420p TV range, x264 veryfast/crf18,
    +faststart. Audio: loudnorm voiceover + looped/bounded ambient bed, aac 192k.
    The Godot HUD already renders the PMD dialogue box, so NO .ass overlay is
    ever burned here (t1_captions.enabled is forced off upstream).
    """
    if not avi_path or not os.path.exists(avi_path) or os.path.getsize(avi_path) < 1024:
        return {"ok": False, "error": f"Missing Godot movie: {avi_path}"}
    total_dur = _probe_duration(avi_path)
    if total_dur <= 0.1:
        project = project if isinstance(project, dict) else {}
        total_dur = float(((project.get("artifacts") or {}).get("duration")) or 3.0)
    total_dur = max(0.5, round(total_dur, 3))

    tracks = (project or {}).get("tracks") or {}
    a1 = tracks.get("a1_voice") or {}
    a2 = tracks.get("a2_music") or {}
    v_vol = 0.0 if a1.get("muted") else float(a1.get("volume", 1.0))
    m_vol = float(a2.get("volume", 0.12))
    voice_ok = bool(voice_mp3) and os.path.exists(voice_mp3) and v_vol > 0.0001
    music_ok = bool(music_mp3) and os.path.exists(music_mp3) and not a2.get("muted")

    inputs: list[str] = ["-i", avi_path]
    next_idx = 1
    filters: list[str] = []
    audio_streams: list[str] = []

    if voice_ok:
        inputs += ["-i", voice_mp3]
        filters.append(
            f"[{next_idx}:a]aresample=44100,loudnorm=I=-14:TP=-1.5:LRA=11,"
            f"volume={v_vol:.3f}[avoice]"
        )
        audio_streams.append("[avoice]")
        next_idx += 1
    if music_ok:
        inputs += ["-stream_loop", "-1", "-t", f"{total_dur:.3f}", "-i", music_mp3]
        filters.append(f"[{next_idx}:a]aresample=44100,volume={m_vol:.3f}[amusic]")
        audio_streams.append("[amusic]")
        next_idx += 1
    if audio_streams:
        dur_mode = "first" if "[avoice]" in audio_streams else "longest"
        if len(audio_streams) == 1:
            filters.append(f"{audio_streams[0]}alimiter=limit=0.95[aout]")
        else:
            filters.append(
                f"{''.join(audio_streams)}amix=inputs={len(audio_streams)}:"
                f"duration={dur_mode}:dropout_transition=2:normalize=0,"
                f"alimiter=limit=0.95[aout]"
            )

    video_chain = (
        "[0:v]fps=30,scale=1080:1920:flags=neighbor,setsar=1,"
        "scale=in_range=auto:out_range=tv,format=yuv420p[vout]"
    )
    filters.insert(0, video_chain)

    out_dir = os.path.dirname(os.path.abspath(out_mp4))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
           "-filter_complex", ";".join(filters), "-map", "[vout]"]
    if audio_streams:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "44100"]
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-r", "30", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-movflags", "+faststart",
        "-color_range", "tv", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709",
        "-t", f"{total_dur:.3f}", out_mp4,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"FFmpeg timed out after 300s (output {out_mp4})"}
    except Exception as e:
        return {"ok": False, "error": f"FFmpeg failed to launch: {e!r}"}
    if res.returncode != 0:
        return {"ok": False, "error": (res.stderr or "")[-800:]}
    if not os.path.exists(out_mp4) or os.path.getsize(out_mp4) < 1024:
        return {"ok": False, "error": "FFmpeg produced no usable output file."}
    return {"ok": True, "path": out_mp4, "duration": total_dur,
            "captions_burned": False, "video": "1080x1920", "fps": 30}
