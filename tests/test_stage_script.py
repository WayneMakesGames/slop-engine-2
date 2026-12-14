"""Offline checks for `stage_engine.build_stage_script` (Godot stage script contract).

Usage:
    python tests/test_stage_script.py

Asserts, without Godot or network:
  * one beat per narrator sentence, `dialogue.text` copied verbatim from the script;
  * `dialogue.words` start/end/token entries copied verbatim from `artifacts.words`;
  * beats are contiguous on exact sentence boundaries and cover the full voice duration;
  * every emitted colour is in BUBBLEGUM_16;
  * literal scene vocabulary drives biome/bodies/props/particles.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pixel_engine as pe
import stage_engine as se

PAL = set(pe.PALETTE)

PROJECT = {
    "title": "Stage Test",
    "script": "The quasar burns bright. Its black hole tears the stars apart. Rain falls on the alley, and a letter waits. Then the tide turned gold.",
    "artifacts": {"duration": 8.2, "words": []},
    "concept_art": {
        "characters": [
            {"id": "char_1", "name": "Dr. Vela", "archetype": "scientist",
             "primary": "#fafdff", "secondary": "#68aed4", "accent": "#ffd100", "prop": "flask"},
            {"id": "char_2", "name": "Pip", "archetype": "civilian",
             "primary": "#ff80a4", "secondary": "#234975", "accent": "#68aed4", "prop": "book"},
        ],
        "environments": [{"id": "env_1", "biome": "cosmos", "blueprint": []}],
    },
    "beats": [
        {"idx": 0, "start": 0.0, "end": 3.0, "character_id": "char_1", "environment_id": "env_1",
         "mood": "talking", "action": "idle", "facing": "right", "speaker": "Dr. Vela"},
        {"idx": 1, "start": 3.0, "end": 8.2, "character_id": "char_2", "environment_id": "env_1",
         "mood": "deadpan", "action": "idle", "facing": "left", "speaker": "Pip"},
    ],
}

_TOKS = PROJECT["script"].split()
PROJECT["artifacts"]["words"] = [
    [round(0.05 + i * 0.28, 3), round(0.05 + i * 0.28 + 0.22, 3), t.upper()]
    for i, t in enumerate(_TOKS)
]


def _collect_colors(obj, out):
    if isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, str) and v.startswith("#") and len(v) == 7:
                out.add(v.lower())
            else:
                _collect_colors(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_colors(v, out)


def main():
    s = se.build_stage_script(PROJECT)
    sentences = se.split_sentences(PROJECT["script"])
    beats = s["beats"]
    assert "".join(sentences).replace(" ", "") == PROJECT["script"].replace(" ", ""), "sentences lost text"
    assert len(beats) == len(sentences) == 4, (len(beats), len(sentences))
    assert beats[0]["start"] == 0.0, beats[0]["start"]
    for i, (b, sent) in enumerate(zip(beats, sentences)):
        assert b["dialogue"]["text"] == sent, (b["dialogue"]["text"], sent)
        assert abs(b["end"] - b["start"] - b["duration"]) < 0.01
        if i:
            assert abs(b["start"] - beats[i - 1]["end"]) < 1e-6, "beats must be contiguous"
    assert abs(beats[-1]["end"] - 8.2) < 0.01, beats[-1]["end"]

    src = {(round(a, 3), round(e, 3), t) for a, e, t in PROJECT["artifacts"]["words"]}
    emitted = [(round(w[0], 3), round(w[1], 3), w[2]) for b in beats for w in b["dialogue"]["words"]]
    assert len(emitted) == len(src), (len(emitted), len(src))
    for w in emitted:
        assert w in src, f"word not copied verbatim from WordBoundary: {w}"

    colors = set()
    _collect_colors(s, colors)
    bad = sorted(c for c in colors if c not in PAL)
    assert not bad, f"off-palette colours emitted: {bad}"

    # literal scene vocabulary
    assert beats[0]["biome"] == "cosmos"
    assert any(b["style"] == "sun" for b in beats[0]["bodies"]), beats[0]["bodies"]
    assert beats[1]["biome"] == "cosmos"
    assert any(b["id"] == "hole" for b in beats[1]["bodies"]), beats[1]["bodies"]
    assert beats[1]["camera"].get("shake", 0) > 0, beats[1]["camera"]
    assert beats[2]["biome"] == "alley", beats[2]["biome"]
    assert any(p["mode"] == "rain" for p in (beats[2]["particles"] or [])), beats[2]["particles"]
    assert any(p["prop"] == "letter" for p in beats[2]["props"]), beats[2]["props"]
    assert beats[3]["biome"] == "ocean", beats[3]["biome"]
    assert any(p["mode"] == "bubble" for p in (beats[3]["particles"] or [])), beats[3]["particles"]
    assert beats[3]["props"] and beats[3]["props"][0]["prop"] == "coin", beats[3]["props"]
    assert beats[0]["transition"] == "fade" and beats[-1]["transition"] == "fade"

    # ocean / cosmos: dedicated non-human subjects, never a floating floor island
    # and never standing human actors unless the sentence literally names humans.
    assert beats[0]["subjects"] and beats[0]["subjects"][0]["kind"] == "quasar", beats[0]["subjects"]
    assert beats[0]["actors"] == [] and beats[0]["ground"] is None
    assert beats[1]["subjects"] and beats[1]["subjects"][0]["kind"] == "black_hole", beats[1]["subjects"]
    assert beats[1]["actors"] == [] and beats[1]["ground"] is None
    assert beats[1]["camera"].get("whip") is True, beats[1]["camera"]
    assert beats[1]["camera"].get("track", {}).get("type") == "subject", beats[1]["camera"]
    assert abs(beats[1]["transition_dur"] - 2.0 / 30.0) < 0.01, beats[1]["transition_dur"]
    assert beats[3]["subjects"], "ocean beat must spawn fish when no other creature is named"
    assert beats[3]["actors"] == [] and beats[3]["ground"] is None
    # land biomes get a grounded extruded isometric tile field
    assert beats[2]["ground"] and beats[2]["ground"]["biome"] == "alley", beats[2]["ground"]
    for b in beats:
        assert b["ground"] is None or b["biome"] in se.LAND_BIOMES
        if b.get("ground"):
            assert b["ground"].get("rect") == [0, 155, 270, 354], b["ground"]
        for k in ("actors", "subjects", "bodies", "props"):
            for it in b.get(k) or []:
                px, py = it.get("pos") or [0, 0]
                assert [px, py] != [0, 0], f"clipped at (0,0): {b['id']} {k} {it}"
                assert 24 <= px <= 246 and 36 <= py <= 330, f"out of stage box: {b['id']} {k} {it}"
    assert s.get("beat_lock") == "word_boundary"
    st = s.get("stage") or {}
    assert st.get("hud_y") == 356 and st.get("hud_bottom") == 474, st
    assert st.get("x_min") == 24 and st.get("x_max") == 246, st
    assert st.get("y_min") == 36 and st.get("y_max") == 330, st
    assert st.get("default_pos") == [135.0, 185.0], st
    # no debug labels anywhere in the emitted stage script
    assert '"label"' not in json.dumps(s), "stage script must never emit text labels"

    # canonical world previews (Screen 2.5): Godot stage stills per biome
    ocean_prev = se.build_preview_script({"id": "env_1", "biome": "ocean", "name": "Abyss"}, seed=3)
    ob = ocean_prev["beats"][0]
    assert ob["biome"] == "ocean" and ob["ground"] is None
    assert ob["subjects"] and ob["subjects"][0]["kind"] == "anglerfish", ob["subjects"]
    assert any(s.get("target") == "angler" for s in ob["subjects"]), ob["subjects"]
    assert ob["actors"] == []
    cosmos_prev = se.build_preview_script({"id": "env_1", "biome": "cosmos", "name": "Quasar Core"}, seed=4)
    cb = cosmos_prev["beats"][0]
    assert cb["biome"] == "cosmos" and cb["ground"] is None
    assert cb["subjects"] and cb["subjects"][0]["kind"] == "quasar" and cb["subjects"][0].get("jets"), cb["subjects"]
    ids = {b.get("id") for b in cb["bodies"]}
    assert "sun" in ids or "core" in ids, cb["bodies"]
    planet = next((b for b in cb["bodies"] if b.get("id") == "planet"), None)
    moon = next((b for b in cb["bodies"] if b.get("id") == "moon"), None)
    assert planet is not None and moon is not None, cb["bodies"]
    assert moon.get("parent_id") == "planet", cb["bodies"]
    assert cb["dialogue"]["text"] == "" and cb["dialogue"].get("portrait") is False
    alley_prev = se.build_preview_script({"id": "env_1", "biome": "alley", "name": "Foggy Alley"}, seed=5)
    ab = alley_prev["beats"][0]
    assert ab["ground"] and ab["ground"]["biome"] == "alley"
    assert ab["ground"]["rect"] == [0, 155, 270, 354], ab["ground"]
    assert ab["dialogue"]["text"] == ""

    cast = s["cast"]
    assert set(cast) == {"char_1", "char_2"}
    for ch in cast.values():
        for k in ("primary", "secondary", "accent"):
            assert ch[k] in PAL, (ch, k)
    for b in beats:
        assert b["dialogue"]["speaker_id"] in cast, b["dialogue"]["speaker_id"]
        assert b["dialogue"]["time_offset"] == b["start"]

    # real projects, when present, must compile with every WordBoundary triple verbatim
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proj_dir = os.path.join(root, "projects")
    if os.path.isdir(proj_dir):
        for pid in sorted(os.listdir(proj_dir)):
            pp = os.path.join(proj_dir, pid, "project.json")
            if not os.path.exists(pp):
                continue
            with open(pp, encoding="utf-8") as f:
                p = json.load(f)
            out = se.build_stage_script(p)
            assert out["beats"], f"{pid}: no beats"
            assert out["beats"][0]["start"] == 0.0
            for b in out["beats"]:
                assert b["dialogue"]["text"] in str(p.get("script") or ""), f"{pid}: text not in script"
                _txt = b["dialogue"]["text"]
                if b["biome"] in ("ocean", "cosmos") and not se.has_literal_humans(_txt, se.word_set(_txt)):
                    assert not b.get("actors"), f"{pid}: humans spawned in {b['biome']}: {b['actors']}"
                assert b.get("ground") is None or b["biome"] in se.LAND_BIOMES, pid
                for k in ("actors", "subjects", "bodies", "props"):
                    for it in b.get(k) or []:
                        px, py = it.get("pos") or [0, 0]
                        assert [px, py] != [0, 0], f"{pid}: clipped at (0,0) {b['id']} {k} {it}"
                        assert 24 <= px <= 246 and 36 <= py <= 330, f"{pid}: out of stage box {b['id']} {k} {it}"
            if (p.get("artifacts") or {}).get("words"):
                known = {(round(w[0], 3), round(w[1], 3), w[2]) for w in p["artifacts"]["words"]}
                ws = [w for b in out["beats"] for w in b["dialogue"]["words"]]
                for w in ws:
                    assert 0.0 <= float(w[0]) <= float(w[1]) + 0.01, f"{pid}: bad word timing {w}"
                verbatim = sum(1 for w in ws if (round(w[0], 3), round(w[1], 3), w[2]) in known)
                assert verbatim >= max(1, int(len(ws) * 0.5)), f"{pid}: too few verbatim words ({verbatim}/{len(ws)})"
            print(f"project {pid}: beats={len(out['beats'])} duration={out['duration']} ok")

    print(f"stage_script beats={len(beats)} words={len(emitted)} colours={len(colors)} ok")
    print("PASS: sentence-literal stage script is in sync with WordBoundary and Bubblegum-16")


if __name__ == "__main__":
    main()
