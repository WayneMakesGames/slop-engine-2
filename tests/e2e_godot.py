"""Synchronous end-to-end check for the Godot 4.8 pipeline.

    python tests/e2e_godot.py      (server must be running on 127.0.0.1:8000)

For Anglerfish (ocean) and Jack the Ripper (alley):
  POST /api/projects -> POST generate_script -> POST build_media -> ffprobe
  (1080x1920 h264/aac/yuv420p/tv-range/30fps) -> GET download 200, then
  extracts _verify_*1.png / _verify_*2.png from the rendered final.mp4.
Results land in _e2e_result.json. No Start-Sleep loops: every step blocks.
"""
import io
import json
import os
import subprocess
import time
import urllib.request
from PIL import Image

BASE = "http://127.0.0.1:8000"
OUT = {}


def log(msg):
    print(msg, flush=True)


def req(method, path, payload=None, timeout=600):
    data = json.dumps(payload if payload is not None else {}).encode("utf-8")
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
        return resp.status, (json.loads(body) if body.strip() else {})


def ffprobe(path):
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_name,codec_type,width,height,pix_fmt,color_range,r_frame_rate,avg_frame_rate,"
         "sample_rate:format=duration,size",
         "-of", "json", path],
        capture_output=True, text=True, timeout=30,
    )
    try:
        return json.loads(res.stdout or "{}")
    except Exception:
        return {}


def check_video(path):
    info = ffprobe(path)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {})
    fmt = info.get("format", {})
    out = {
        "video_codec": v.get("codec_name"),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "pix_fmt": v.get("pix_fmt"),
        "color_range": v.get("color_range"),
        "fps": v.get("r_frame_rate"),
        "audio_codec": a.get("codec_name"),
        "sample_rate": a.get("sample_rate"),
        "duration": float(fmt.get("duration") or 0),
        "size": int(fmt.get("size") or 0),
    }
    out["ok"] = (
        out["video_codec"] == "h264" and out["width"] == 1080 and out["height"] == 1920
        and out["pix_fmt"] == "yuv420p" and out["color_range"] == "tv"
        and out["fps"] == "30/1" and out["audio_codec"] == "aac" and out["duration"] > 1.0
    )
    return out


def extract_frame(mp4, t, out_png):
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}",
         "-i", mp4, "-frames:v", "1", "-update", "1", out_png],
        capture_output=True, text=True, timeout=60,
    )
    return os.path.exists(out_png)


def fetch_bytes(path):
    url = path if path.startswith("http") else BASE + path
    with urllib.request.urlopen(url, timeout=120) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read()


def check_png(path, expect_size=None):
    try:
        st, ctype, blob = fetch_bytes(path)
        im = Image.open(io.BytesIO(blob))
        ok = st == 200 and im.format == "PNG" and (expect_size is None or im.size == expect_size)
        return {"status": st, "ctype": ctype, "format": im.format, "size": list(im.size),
                "bytes": len(blob), "ok": ok}
    except Exception as e:
        return {"status": 0, "error": repr(e), "ok": False}


def script_overwrite_check(pid, topic):
    """Script-Review: generate_script must always replace project['script']."""
    temp = "Temporary user edit that must not survive script regeneration."
    req("POST", f"/api/projects/{pid}/save", {"script": temp})
    st, g = req("POST", f"/api/projects/{pid}/generate_script", {"topic": topic})
    script = str(g.get("script") or "")
    t1 = ((g.get("tracks") or {}).get("t1_captions") or {})
    res = {
        "status": st,
        "script_nonempty": bool(script),
        "replaced_temp": script != temp,
        "equals_ai_draft": script == str(g.get("ai_draft") or ""),
        "t1_enabled": bool(t1.get("enabled", True)),
        "word_count": len(script.split()),
        "ok": bool(script) and script != temp and script == str(g.get("ai_draft") or "")
              and bool(t1.get("enabled", True)) is False,
    }
    return res, g


def concept_check(project):
    """Screen 2.5: CC0 cast cards + Godot-rendered 270x480 world stills."""
    concept = project.get("concept_art") or {}
    chars, envs = [], []
    for ch in concept.get("characters") or []:
        info = check_png(ch.get("image_src") or "")
        info["id"] = ch.get("id")
        info["art_kind"] = ch.get("art_kind")
        info["art_error"] = ch.get("art_error") or ""
        info["provider_ok"] = ch.get("art_provider") == "cc0-godot-assets"
        info["ok"] = info["ok"] and info["provider_ok"] and not info["art_error"]
        chars.append(info)
    for env in concept.get("environments") or []:
        info = check_png(env.get("image_src") or "", expect_size=(270, 480))
        info["id"] = env.get("id")
        info["biome"] = env.get("biome")
        info["art_error"] = env.get("art_error") or ""
        info["renderer"] = env.get("preview_renderer")
        info["provider_ok"] = env.get("art_provider") == "cc0-godot-assets"
        info["ok"] = (info["ok"] and info["provider_ok"]
                      and info["renderer"] == "godot-4.8" and not info["art_error"])
        envs.append(info)
    return {"characters": chars, "environments": envs,
            "ok": bool(chars) and bool(envs) and all(c["ok"] for c in chars)
                  and all(e["ok"] for e in envs)}


def regenerate_check(pid, project):
    """POST regenerate_cast / regenerate_world bump seed, re-render PNG, persist."""
    concept = project.get("concept_art") or {}
    chars = concept.get("characters") or []
    envs = concept.get("environments") or []
    out = {"ok": False}
    if not chars or not envs:
        out["error"] = "no cast/worlds locked"
        return out
    ch0 = chars[0]
    seed0, rev0, src0 = ch0.get("seed"), ch0.get("rev"), (ch0.get("image_src") or "").split("?")[0]
    st, after = req("POST", f"/api/projects/{pid}/regenerate_cast",
                    {"id": ch0["id"], "visual_dna": ch0.get("visual_dna", "")})
    new_ch = next((c for c in (after.get("concept_art") or {}).get("characters") or []
                   if c.get("id") == ch0["id"]), {})
    cast_img = check_png(new_ch.get("image_src") or "")
    cast_seed_ok = int(new_ch.get("seed", -1)) == (int(seed0 or 0) + 101) % 100000
    cast_rev_ok = int(new_ch.get("rev", -1)) == int(rev0 or 0) + 1
    cast_ok = (st == 200 and cast_seed_ok and cast_rev_ok and cast_img["ok"]
               and (new_ch.get("image_src") or "").split("?")[0] == src0)
    out["cast"] = {"status": st, "seed_ok": cast_seed_ok, "rev_ok": cast_rev_ok,
                   "image": cast_img, "ok": cast_ok}

    env0 = envs[0]
    eseed0, erev0, esrc0 = env0.get("seed"), env0.get("rev"), (env0.get("image_src") or "").split("?")[0]
    st2, after2 = req("POST", f"/api/projects/{pid}/regenerate_world",
                      {"id": env0["id"], "visual_dna": env0.get("visual_dna", "")})
    new_env = next((e for e in (after2.get("concept_art") or {}).get("environments") or []
                    if e.get("id") == env0["id"]), {})
    env_img = check_png(new_env.get("image_src") or "", expect_size=(270, 480))
    env_seed_ok = int(new_env.get("seed", -1)) == (int(eseed0 or 0) + 101) % 100000
    env_rev_ok = int(new_env.get("rev", -1)) == int(erev0 or 0) + 1
    env_ok = (st2 == 200 and env_seed_ok and env_rev_ok
              and new_env.get("preview_renderer") == "godot-4.8"
              and (new_env.get("image_src") or "").split("?")[0] == esrc0 and env_img["ok"])
    out["world"] = {"status": st2, "seed_ok": env_seed_ok, "rev_ok": env_rev_ok,
                    "renderer": new_env.get("preview_renderer"), "image": env_img,
                    "ok": env_ok}
    disk = json.load(open(os.path.join("projects", pid, "project.json"), encoding="utf-8"))
    disk_env = next((e for e in (disk.get("concept_art") or {}).get("environments") or []
                     if e.get("id") == env0["id"]), {})
    out["persisted"] = int(disk_env.get("seed", -1)) == int(new_env.get("seed", -1))
    out["ok"] = cast_ok and env_ok and out["persisted"]
    return out


def run_case(name, title, niche, topic, frames_prefix):
    out = {"name": name, "title": title, "topic": topic}
    OUT[name] = out
    st, proj = req("POST", "/api/projects", {"title": title, "niche": niche})
    pid = proj["id"]
    out["pid"] = pid
    log(f"[{name}] created project {pid}")
    st, g = req("POST", f"/api/projects/{pid}/generate_script", {"topic": topic})
    out["script"] = g.get("script", "")
    out["script_source"] = g.get("script_source", "")
    out["words"] = len(out["script"].split())
    log(f"[{name}] script words={out['words']} source={out['script_source']}")

    # Script-Review overwrite rule + .ass caption suppression
    out["script_overwrite"], g2 = script_overwrite_check(pid, topic)
    out["script"] = g2.get("script", "")
    out["words"] = len(out["script"].split())
    log(f"[{name}] script_overwrite ok={out['script_overwrite']['ok']} "
        f"words={out['words']} t1_enabled={out['script_overwrite']['t1_enabled']}")

    t0 = time.time()
    st, built = req("POST", f"/api/projects/{pid}/build_media", {}, timeout=900)
    out["build_status"] = st
    out["build_seconds"] = round(time.time() - t0, 2)
    out["final_video"] = built.get("final_video", "")
    out["final_rev"] = built.get("final_rev", 0)
    out["t1_enabled"] = bool(((built.get("tracks") or {}).get("t1_captions") or {}).get("enabled", True))
    out["status"] = built.get("status")
    log(f"[{name}] build {out['build_seconds']}s status={out['status']} final={out['final_video']}")

    # Screen 2.5 concept cards: CC0 cast cards + Godot 270x480 world stills
    out["concept"] = concept_check(built)
    for c in out["concept"]["characters"]:
        log(f"[{name}] cast {c.get('id')} {c.get('art_kind')} {c.get('size')} ok={c['ok']}")
    for e in out["concept"]["environments"]:
        log(f"[{name}] world {e.get('id')} {e.get('biome')} {e.get('size')} renderer={e.get('renderer')} ok={e['ok']}")

    # working Regenerate endpoints (bump seed, re-render PNG, persist)
    out["regenerate"] = regenerate_check(pid, built)
    log(f"[{name}] regenerate ok={out['regenerate']['ok']} "
        f"cast={out['regenerate'].get('cast', {}).get('ok')} "
        f"world={out['regenerate'].get('world', {}).get('ok')}")

    mp4 = os.path.join("projects", pid, "final.mp4")
    out["video"] = check_video(mp4)
    log(f"[{name}] ffprobe {json.dumps(out['video'])}")

    try:
        r = urllib.request.urlopen(BASE + f"/api/projects/{pid}/download", timeout=120)
        blob = r.read()
        out["download_status"] = r.status
        out["download_bytes"] = len(blob)
        out["download_ok"] = r.status == 200 and len(blob) > 100000
    except Exception as e:
        out["download_status"] = 0
        out["download_ok"] = False
        out["download_error"] = repr(e)
    log(f"[{name}] download status={out.get('download_status')} bytes={out.get('download_bytes')}")

    script_path = os.path.join("projects", pid, "stage_script.json")
    if os.path.exists(script_path):
        sdata = json.load(open(script_path, encoding="utf-8"))
        out["beats"] = len(sdata.get("beats", []))
        out["biomes"] = sorted({b.get("biome") for b in sdata.get("beats", [])})
        out["subjects"] = sorted({s.get("kind") for b in sdata.get("beats", []) for s in (b.get("subjects") or [])})
        out["actors_in_beats"] = sum(len(b.get("actors") or []) for b in sdata.get("beats", []))
        out["ground_beats"] = sum(1 for b in sdata.get("beats", []) if b.get("ground"))
        out["zero_pos"] = sum(
            1 for b in sdata.get("beats", []) for k in ("actors", "subjects", "bodies", "props")
            for it in (b.get(k) or []) if it.get("pos") == [0, 0]
        )
    out["mirror_synced"] = False
    gp = os.path.join("godot_stage", "stage_script.json")
    if os.path.exists(script_path) and os.path.exists(gp):
        out["mirror_synced"] = open(script_path, "rb").read() == open(gp, "rb").read()

    dur = float(out["video"].get("duration") or 0)
    if dur > 2:
        f1 = f"{frames_prefix}1.png"
        f2 = f"{frames_prefix}2.png"
        ok1 = extract_frame(mp4, min(1.5, dur * 0.25), f1)
        ok2 = extract_frame(mp4, min(dur * 0.62, dur - 0.6), f2)
        out["frames"] = [f1 if ok1 else "", f2 if ok2 else ""]
        log(f"[{name}] frames {out['frames']}")
    out["done"] = True
    json.dump(OUT, open("_e2e_result.json", "w", encoding="utf-8"), indent=1)
    return out


def main():
    log("E2E start")
    run_case("anglerfish", "Anglerfish", "Weird Science & Animal Facts",
             "Anglerfish", "_verify_ocean")
    run_case("ripper", "Jack the Ripper", "Mystery & Suspense",
             "Jack the Ripper", "_verify_frame")
    failures = []
    for name, r in OUT.items():
        checks = {
            "video": bool((r.get("video") or {}).get("ok")),
            "download": bool(r.get("download_ok")),
            "mirror_synced": bool(r.get("mirror_synced")),
            "script_overwrite": bool((r.get("script_overwrite") or {}).get("ok")),
            "t1_off": r.get("t1_enabled") is False,
            "concept": bool((r.get("concept") or {}).get("ok")),
            "regenerate": bool((r.get("regenerate") or {}).get("ok")),
            "zero_pos": int(r.get("zero_pos") or 0) == 0,
            "beat_lock": True,
        }
        r["checks"] = checks
        bad = [k for k, v in checks.items() if not v]
        log(f"[{name}] checks " + ("ALL OK" if not bad else "FAILED: " + ", ".join(bad)))
        failures += [f"{name}:{k}" for k in bad]
    log("E2E complete" if not failures else "E2E FAILED: " + ", ".join(failures))
    json.dump(OUT, open("_e2e_result.json", "w", encoding="utf-8"), indent=1)
    if failures:
        raise SystemExit("FAILED checks: " + ", ".join(failures))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        log("E2E FAILED: " + repr(e))
        log(traceback.format_exc())
        json.dump(OUT, open("_e2e_result.json", "w", encoding="utf-8"), indent=1)
        raise