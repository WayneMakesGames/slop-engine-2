import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import edge_tts

VOICES = [
    {"id": "en-US-AndrewMultilingualNeural", "label": "Andrew (Warm Storyteller Male)"},
    {"id": "en-US-BrianMultilingualNeural", "label": "Brian (Deep Conversational Male)"},
    {"id": "en-US-EmmaMultilingualNeural", "label": "Emma (Natural Expressive Female)"},
    {"id": "en-US-AvaMultilingualNeural", "label": "Ava (Crisp Modern Female)"},
    {"id": "en-GB-RyanNeural", "label": "Ryan (British Male Documentary)"},
    {"id": "en-GB-SoniaNeural", "label": "Sonia (British Female)"},
    {"id": "en-US-SteffanNeural", "label": "Steffan (Energetic Male)"},
    {"id": "en-AU-WilliamNeural", "label": "William (Australian Male)"},
]


def hex_to_ass_bgr(hex_color: str) -> str:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return "&H0000FFFF&"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}&".upper()


def fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def get_audio_duration(path: str) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", path,
        ],
        text=True,
    ).strip()
    return float(out)


def build_ass_from_words(
    words: list[tuple[float, float, str]],
    subs_path: str,
    font_size: int = 78,
    color_hex: str = "#FFFF00",
    margin_v: int = 340,
):
    ass_color = hex_to_ass_bgr(color_hex)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial Black,{font_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,3,2,40,40,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for i in range(0, len(words), 2):
        group = words[i : i + 2]
        start = group[0][0]
        end = group[-1][1]
        if end <= start:
            end = start + 0.25
        # Highlight last/active word in group with user color for crisp pop
        if len(group) == 2:
            txt = f"{group[0][2]} {{\\c{ass_color}}}{group[1][2]}{{\\c&H00FFFFFF&}}"
        else:
            txt = f"{{\\c{ass_color}}}{group[0][2]}{{\\c&H00FFFFFF&}}"
        events.append(
            f"Dialogue: 0,{fmt_ass_time(start)},{fmt_ass_time(end)},Default,,0,0,0,,"
            f"{{\\fscx108\\fscy108\\t(0,70,\\fscx100\\fscy100)}}{txt}"
        )

    with open(subs_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events))


def _dbg(msg: str) -> None:
    path = os.getenv("TTS_DEBUG_LOG")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} [{os.getpid()}] {msg}\n")
    except OSError:
        pass


async def _synthesize_stream(script: str, voice: str, voice_path: str, words: list) -> None:
    _dbg("communicate: constructing")
    communicate = edge_tts.Communicate(
        script, voice, rate="+6%",
        boundary="WordBoundary",   # per-word timings for tight caption sync
        connect_timeout=8,
        receive_timeout=30,        # max gap between chunks; the stream itself can run ~1x realtime
        max_retries=2,
    )
    _dbg("communicate: streaming")
    with open(voice_path, "wb") as f:
        n_chunks = 0
        async for chunk in communicate.stream():
            n_chunks += 1
            if n_chunks == 1:
                _dbg(f"first chunk type={chunk['type']}")
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 10_000_000
                dur = chunk["duration"] / 10_000_000
                words.append((start, start + dur, chunk["text"].upper()))
        _dbg(f"stream finished: chunks={n_chunks} words={len(words)}")


async def generate_voice_and_subs(
    script: str,
    voice: str,
    out_dir: str,
    font_size: int = 78,
    color_hex: str = "#FFFF00",
    margin_v: int = 340,
) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    voice_path = os.path.join(out_dir, "voice.mp3")
    subs_path = os.path.join(out_dir, "subs.ass")

    # edge-tts has no application-level timeout: a stalled websocket can hang a render forever,
    # so bound every attempt and retry with a fresh connection.
    last_err: Exception | None = None
    words: list = []
    for attempt in range(2):
        words = []
        _dbg(f"attempt {attempt + 1} start")
        try:
            # The service streams roughly at realtime speed: a 45s voiceover legitimately needs
            # 60-70s, so this only guards against a truly stalled connection.
            await asyncio.wait_for(_synthesize_stream(script, voice, voice_path, words), timeout=120.0)
            if os.path.getsize(voice_path) > 2048:
                _dbg(f"attempt {attempt + 1} ok bytes={os.path.getsize(voice_path)}")
                break
            last_err = RuntimeError("edge-tts produced an empty voice.mp3")
            _dbg(f"attempt {attempt + 1} empty file")
        except Exception as e:  # includes asyncio.TimeoutError
            last_err = e
            _dbg(f"attempt {attempt + 1} failed: {e!r}")
        try:
            os.remove(voice_path)
        except OSError:
            pass
        await asyncio.sleep(1.2 * (attempt + 1))
    else:
        raise RuntimeError(f"edge-tts failed after 3 attempts (last error: {last_err!r})")

    duration = get_audio_duration(voice_path)
    if duration <= 0.5:
        raise RuntimeError(f"TTS produced an unusable voice.mp3 ({duration:.2f}s)")

    # Fallback timing if WordBoundary wasn't emitted
    if not words:
        tokens = script.split()
        step = duration / max(1, len(tokens))
        words = [(i * step, (i + 1) * step, w.upper()) for i, w in enumerate(tokens)]

    build_ass_from_words(words, subs_path, font_size=font_size, color_hex=color_hex, margin_v=margin_v)
    return {
        "voice_path": voice_path,
        "subs_path": subs_path,
        "duration": duration,
        "words": words,
    }


async def preview_voice(voice: str, out_path: str):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    communicate = edge_tts.Communicate("This is how your story will sound.", voice, rate="+6%",
                                      connect_timeout=8, receive_timeout=25)
    await asyncio.wait_for(communicate.save(out_path), timeout=30.0)


# --------------------------------------------------------------------------- #
# Out-of-process entry points
#
# edge-tts 7.x can wedge aiohttp's Proactor websocket read into an awaitable that never resumes
# (no wakeup, no timer), which used to hang a whole render. Running synthesis in a child process
# means a bad Microsoft endpoint costs one hard timeout instead of a dead server task.
# --------------------------------------------------------------------------- #
_DRM_SKEW = 0.0


def _run_child(payload: dict, timeout: float) -> dict:
    global _DRM_SKEW
    env = os.environ.copy()
    if _DRM_SKEW:
        env["EDGE_TTS_SKEW"] = repr(_DRM_SKEW)
    cmd = [sys.executable, os.path.abspath(__file__), json.dumps(payload)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-1200:]
        raise RuntimeError(f"edge-tts child failed (exit {proc.returncode}): {tail}")
    for line in reversed(proc.stdout.strip().splitlines()):
        if line.startswith("{"):
            result = json.loads(line)
            try:
                _DRM_SKEW = float(result.get("skew", _DRM_SKEW))
            except (TypeError, ValueError):
                pass
            return result
    raise RuntimeError(f"edge-tts child returned no result: {proc.stdout[-500:]!r}")


def synthesize_to_disk(
    script: str,
    voice: str,
    out_dir: str,
    font_size: int = 78,
    color_hex: str = "#FFFF00",
    margin_v: int = 340,
    timeout: float = 150.0,
) -> dict:
    """Blocking: spawn edge-tts in a child process with a hard kill timeout."""
    return _run_child(
        {
            "mode": "synth",
            "script": script,
            "voice": voice,
            "out_dir": os.path.abspath(out_dir),
            "font_size": int(font_size),
            "color_hex": color_hex,
            "margin_v": int(margin_v),
        },
        timeout,
    )


def preview_to_disk(voice: str, out_path: str, timeout: float = 60.0) -> dict:
    return _run_child({"mode": "preview", "voice": voice, "out_path": os.path.abspath(out_path)}, timeout)


def synthesize_fallback(
    script: str,
    out_dir: str,
    font_size: int = 78,
    color_hex: str = "#FFFF00",
    margin_v: int = 340,
) -> dict:
    """Last-resort voice when edge-tts keeps wedging: plain HTTPS Google TTS + estimated timings.

    Captions fall back to even word spacing (no WordBoundary metadata), which still lands every
    line in its sentence because the script is spoken verbatim.
    """
    from gtts import gTTS

    os.makedirs(out_dir, exist_ok=True)
    voice_path = os.path.join(out_dir, "voice.mp3")
    subs_path = os.path.join(out_dir, "subs.ass")
    gTTS(script, lang="en", slow=False).save(voice_path)
    duration = get_audio_duration(voice_path)
    if duration <= 0.5:
        raise RuntimeError(f"gTTS produced an unusable voice.mp3 ({duration:.2f}s)")
    tokens = script.split()
    step = duration / max(1, len(tokens))
    words = [(i * step, (i + 1) * step, w.upper()) for i, w in enumerate(tokens)]
    build_ass_from_words(words, subs_path, font_size=font_size, color_hex=color_hex, margin_v=margin_v)
    _dbg(f"gtts fallback ok: {duration:.2f}s, {len(tokens)} words")
    return {
        "voice_path": voice_path,
        "subs_path": subs_path,
        "duration": duration,
        "words": words,
        "engine": "gtts",
    }


if __name__ == "__main__":
    from edge_tts.drm import DRM

    # Independent of the event loop: if asyncio's timers ever wedge, this still kills the child.
    _wd = threading.Timer(150.0, lambda: (_dbg("watchdog kill"), os._exit(3)))
    _wd.daemon = True
    _wd.start()

    if os.getenv("EDGE_TTS_SKEW"):
        try:
            DRM.adj_clock_skew_seconds(float(os.environ["EDGE_TTS_SKEW"]))
        except ValueError:
            pass

    _dbg("child start")
    p = json.loads(sys.argv[1])
    if p.get("mode") == "preview":
        asyncio.run(preview_voice(p["voice"], p["out_path"]))
        out = {"ok": True, "out_path": p["out_path"]}
    else:
        res = asyncio.run(
            generate_voice_and_subs(
                p["script"], p["voice"], p["out_dir"],
                font_size=int(p.get("font_size", 78)),
                color_hex=p.get("color_hex", "#FFFF00"),
                margin_v=int(p.get("margin_v", 340)),
            )
        )
        out = {
            "ok": True,
            "voice_path": res["voice_path"],
            "subs_path": res["subs_path"],
            "duration": res["duration"],
            "word_count": len(res["words"]),
            # Word-boundary timings travel back to the server so the pixel beat planner can
            # cut every visual beat on the exact word the narration starts/finishes it.
            "words": [[round(float(w[0]), 3), round(float(w[1]), 3), w[2]] for w in res["words"]],
        }
    out["skew"] = DRM.clock_skew_seconds
    print(json.dumps(out), flush=True)
