"""Godot 4.8 Movie Maker bridge for the Bubblegum-16 cutscene stage.

Locates Godot 4.8 (``GODOT_BIN`` env var, PATH, or WinGet install), records
``godot_stage/stage_script.json`` to an MJPEG AVI through a real *windowed*
Movie Maker run (never ``--headless``) and reports ffprobe metadata.

CLI:
    python godot_engine.py --status
    python godot_engine.py --script projects/<pid>/stage_script.json --out out.avi
"""
import glob
import json
import os
import shutil
import subprocess
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GODOT_STAGE_DIR = os.path.join(BASE_DIR, "godot_stage")

_VERSION_CACHE = {}


def _win_get_candidates():
    local = os.environ.get("LOCALAPPDATA") or ""
    out = []
    if local:
        links = os.path.join(local, "Microsoft", "WinGet", "Links")
        out += sorted(glob.glob(os.path.join(links, "godot*.exe")))
        out += sorted(glob.glob(os.path.join(links, "Godot*.exe")))
        pkgs = os.path.join(local, "Microsoft", "WinGet", "Packages")
        out += sorted(glob.glob(os.path.join(pkgs, "*Godot*", "**", "Godot*.exe"), recursive=True))
        out += sorted(glob.glob(os.path.join(pkgs, "*godot*", "**", "Godot*.exe"), recursive=True))
    return out


def find_godot() -> str:
    """Return the best available Godot 4.8 executable, or ''."""
    cands = []
    env = (os.environ.get("GODOT_BIN") or "").strip().strip('"')
    if env:
        cands.append(env)
    for nm in ("godot", "godot4", "godot.exe",
               "Godot_v4.8-stable_win64_console.exe", "Godot_v4.8-stable_win64.exe"):
        p = shutil.which(nm)
        if p:
            cands.append(p)
    cands += _win_get_candidates()
    seen = set()
    uniq = []
    for c in cands:
        if not c:
            continue
        rp = os.path.abspath(c)
        key = rp.lower()
        if key in seen or not os.path.exists(rp):
            continue
        seen.add(key)
        uniq.append(rp)
    for c in uniq:
        if "console" in os.path.basename(c).lower():
            return c
    return uniq[0] if uniq else ""


def godot_version(bin_path: str = "") -> str:
    exe = bin_path or find_godot()
    if not exe:
        return ""
    if exe in _VERSION_CACHE:
        return _VERSION_CACHE[exe]
    ver = ""
    try:
        res = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20)
        lines = [ln.strip() for ln in ((res.stdout or "") + "\n" + (res.stderr or "")).splitlines() if ln.strip()]
        if lines:
            ver = lines[0]
    except Exception:
        ver = ""
    _VERSION_CACHE[exe] = ver
    return ver


def status() -> dict:
    exe = find_godot()
    ver = godot_version(exe) if exe else ""
    stage_ok = os.path.isfile(os.path.join(GODOT_STAGE_DIR, "project.godot"))
    return {
        "found": bool(exe),
        "bin": exe,
        "version": ver,
        "connected": bool(exe) and stage_ok and ver.startswith("4."),
        "stage_dir": GODOT_STAGE_DIR,
        "movie_maker": True,
    }


def _ffprobe_json(path: str) -> dict:
    exe = shutil.which("ffprobe") or "ffprobe"
    try:
        res = subprocess.run(
            [exe, "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames:format=duration",
             "-of", "json", path],
            capture_output=True, text=True, timeout=20,
        )
        if res.returncode == 0:
            return json.loads(res.stdout or "{}")
    except Exception:
        pass
    return {}


def probe_movie(path: str) -> dict:
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 30.0, "frames": 0}
    data = _ffprobe_json(path)
    try:
        info["duration"] = round(float((data.get("format") or {}).get("duration") or 0.0), 3)
    except Exception:
        pass
    for st in data.get("streams") or []:
        if st.get("codec_type") == "video":
            info["width"] = int(st.get("width") or 0)
            info["height"] = int(st.get("height") or 0)
            info["frames"] = int(st.get("nb_frames") or 0)
            rate = str(st.get("r_frame_rate") or "30/1")
            try:
                num, den = rate.split("/")
                info["fps"] = round(float(num) / float(den or 1), 3)
            except Exception:
                pass
            break
    return info


def render_movie(script_path: str, out_avi: str, base_dir: str = BASE_DIR,
                 timeout: int = 240, extra_args=None) -> dict:
    """Render the stage script with Godot 4.8 Movie Maker (windowed, NOT headless)."""
    exe = find_godot()
    if not exe:
        return {"ok": False, "error": "Godot 4.8 executable not found (set GODOT_BIN or install via WinGet)."}
    stage_dir = GODOT_STAGE_DIR
    if not os.path.isfile(os.path.join(stage_dir, "project.godot")):
        return {"ok": False, "error": f"Missing Godot project: {stage_dir}"}
    if not script_path or not os.path.isfile(script_path):
        return {"ok": False, "error": f"Missing stage script: {script_path}"}
    out_abs = os.path.abspath(out_avi)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    try:
        if os.path.exists(out_abs):
            os.remove(out_abs)
    except OSError:
        pass
    cmd = [
        exe, "--path", stage_dir,
        "--write-movie", out_abs,
        "--fixed-fps", "30",
        "--", "--script-json", os.path.abspath(script_path),
    ]
    if extra_args:
        cmd += [str(a) for a in extra_args]
    t0 = time.time()
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=base_dir)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Godot Movie Maker timed out after {timeout}s", "cmd": cmd}
    except Exception as e:
        return {"ok": False, "error": f"Godot failed to launch: {e!r}", "cmd": cmd}
    log = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    if not os.path.exists(out_abs) or os.path.getsize(out_abs) < 2048:
        return {"ok": False, "error": f"Godot produced no movie (exit {res.returncode}): {log[-600:]}",
                "log": log[-2000:], "cmd": cmd, "returncode": res.returncode}
    meta = probe_movie(out_abs)
    return {
        "ok": True,
        "path": out_abs,
        "duration": meta["duration"],
        "width": meta["width"],
        "height": meta["height"],
        "fps": meta["fps"],
        "frames": meta["frames"],
        "elapsed": round(time.time() - t0, 2),
        "returncode": res.returncode,
        "log": log[-2000:],
        "cmd": cmd,
        "godot": exe,
        "version": godot_version(exe),
    }


def _png_size(path: str) -> tuple[int, int]:
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    except Exception:
        pass
    return 0, 0


def render_preview_png(script_path: str, out_png: str, frames: int = 3,
                       timeout: int = 120) -> dict:
    """Render a single still of `script_path` through Godot Movie Maker.

    Uses the PNG-sequence Movie Maker mode (``--write-movie <stem>.png`` with
    ``--fixed-fps 30 --quit-after N``) which writes ``<stem>00000000.png`` ...
    The last recorded frame is moved to `out_png`; every intermediate frame and
    the sidecar ``.wav`` are removed afterwards.
    """
    exe = find_godot()
    if not exe:
        return {"ok": False, "error": "Godot 4.8 executable not found (set GODOT_BIN or install via WinGet)."}
    if not script_path or not os.path.isfile(script_path):
        return {"ok": False, "error": f"Missing preview script: {script_path}"}
    out_abs = os.path.abspath(out_png)
    out_dir = os.path.dirname(out_abs)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, "_godot_preview")
    for fn in glob.glob(stem + "*"):
        try:
            os.remove(fn)
        except OSError:
            pass
    cmd = [
        exe, "--path", GODOT_STAGE_DIR,
        "--write-movie", stem + ".png",
        "--fixed-fps", "30",
        "--quit-after", str(max(1, int(frames))),
        "--", "--script-json", os.path.abspath(script_path),
    ]
    t0 = time.time()
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=BASE_DIR)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Godot preview timed out after {timeout}s", "cmd": cmd}
    except Exception as e:
        return {"ok": False, "error": f"Godot failed to launch: {e!r}", "cmd": cmd}
    produced = sorted(glob.glob(stem + "[0-9]" * 8 + ".png"))
    log = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    ok = False
    if produced:
        try:
            os.replace(produced[-1], out_abs)
            ok = os.path.exists(out_abs) and os.path.getsize(out_abs) > 256
        except OSError as e:
            log += f"\nmove failed: {e!r}"
    for fn in glob.glob(stem + "*"):
        try:
            os.remove(fn)
        except OSError:
            pass
    if not ok:
        return {"ok": False, "error": f"Godot produced no preview frame (exit {res.returncode}): {log[-400:]}",
                "log": log[-2000:], "cmd": cmd}
    w, h = _png_size(out_abs)
    return {"ok": True, "path": out_abs, "width": w, "height": h,
            "elapsed": round(time.time() - t0, 2), "godot": exe}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Godot 4.8 Movie Maker bridge")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--script", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--timeout", type=int, default=240)
    args = ap.parse_args(argv)
    if args.status or not args.script:
        print(json.dumps(status(), indent=1))
        return 0 if status()["found"] else 1
    out = args.out or os.path.join("godot_stage", "_movie.avi")
    res = render_movie(args.script, out, timeout=args.timeout)
    print(json.dumps({k: v for k, v in res.items() if k != "log"}, indent=1))
    if not res.get("ok"):
        print(res.get("log", ""))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())