"""Offline CC0 asset + stage-rule smoke check (no server, network or Godot required).

Usage:
    python tests/smoke_beat.py

Asserts:
  * every PNG in shared/assets/ used by the Godot stage (actors, creatures,
    tiles) contains only BUBBLEGUM_16 colours;
  * the actor sheets are 4-frame x 8-direction grids and the creature/tile
    sheets have the expected geometry;
  * the canonical world-preview scripts obey the hard stage rules (bounds,
    land floor rect, no floor for ocean/cosmos, anglerfish / quasar heroes).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image

import asset_pack
import pixel_engine as pe
import stage_engine as se

PAL = set(pe.PALETTE_RGB)
ASSETS = asset_pack.ASSETS_DIR


def _audit_png(name: str) -> tuple[int, int, int]:
    path = os.path.join(ASSETS, name)
    if not os.path.isfile(path):
        raise SystemExit(f"FAILED: missing CC0 asset {name}")
    im = Image.open(path).convert("RGBA")
    getter = getattr(im, "get_flattened_data", None) or im.getdata
    bad = 0
    for r, g, b, a in getter():
        if a < 8:
            continue
        if (r, g, b) not in PAL:
            bad += 1
    return im.size[0], im.size[1], bad


def main():
    checks = 0
    bad_total = 0
    for arch in ("detective", "shadow_figure", "scientist", "soldier", "king", "civilian"):
        w, h, bad = _audit_png(f"actor_{arch}.png")
        assert w % 4 == 0, f"actor_{arch}: width {w} is not 4 frames"
        assert h % 8 == 0, f"actor_{arch}: height {h} is not 8 directions"
        bad_total += bad
        checks += 1
    for kind in asset_pack.CREATURE_SHEETS:
        w, h, bad = _audit_png(f"creature_{kind}.png")
        assert w % 4 == 0, f"creature_{kind}: width {w} is not 4 frames"
        bad_total += bad
        checks += 1
    for biome in ("alley", "study", "forest", "castle", "dock"):
        w, h, bad = _audit_png(f"tiles_{biome}.png")
        assert w == asset_pack.TILE_W * asset_pack.TILE_COLS, (biome, w)
        assert h == asset_pack.TILE_H * asset_pack.TILE_ROWS, (biome, h)
        bad_total += bad
        checks += 1

    # canonical world previews: hard stage rules
    for biome, hero in (("ocean", "anglerfish"), ("cosmos", "quasar"), ("alley", None),
                        ("study", None), ("forest", None), ("castle", None), ("dock", None)):
        script = se.build_preview_script({"id": "env_1", "biome": biome, "name": biome}, seed=7)
        beat = script["beats"][0]
        assert beat["biome"] == biome
        if biome in se.LAND_BIOMES:
            assert beat["ground"] and beat["ground"]["rect"] == [0, 155, 270, 354], biome
        else:
            assert beat["ground"] is None, biome
        if hero:
            assert any(s.get("kind") == hero for s in beat["subjects"]), (biome, beat["subjects"])
        for k in ("actors", "subjects", "bodies", "props"):
            for it in beat.get(k) or []:
                px, py = it.get("pos") or [0, 0]
                assert 24 <= px <= 246 and 36 <= py <= 330, (biome, k, it)
        checks += 1

    print(f"audited {checks} CC0/stage checks, off-palette pixels: {bad_total}")
    if bad_total:
        raise SystemExit("FAILED: CC0 assets contain colours outside BUBBLEGUM_16")
    print("PASS: CC0 assets are strictly BUBBLEGUM_16 and world previews obey the stage rules")


if __name__ == "__main__":
    main()

