"""Crossfade cut times must land on the spoken start of every beat.

Pure math check (no network, no TTS): replays the exact xfade geometry used by
media_engine.compile_timeline and asserts each transition ENDS on the first
WordBoundary stamp of that sentence, and that the timeline equals the voice length.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server

beats = [
    {"narration_line": "Isaac Newton slept under an apple tree."},
    {"narration_line": "An apple fell and hit his head."},
    {"narration_line": "He invented calculus by candlelight."},
]
words = [
    [0.08, 0.32, "Isaac"], [0.32, 0.55, "Newton"], [0.55, 0.90, "slept"],
    [0.90, 1.05, "under"], [1.05, 1.20, "an"], [1.20, 1.45, "apple"], [1.45, 1.80, "tree."],
    [2.10, 2.30, "An"], [2.30, 2.50, "apple"], [2.50, 2.70, "fell"], [2.70, 2.85, "and"],
    [2.85, 3.00, "hit"], [3.00, 3.15, "his"], [3.15, 3.40, "head."],
    [3.90, 4.05, "He"], [4.05, 4.40, "invented"], [4.40, 4.75, "calculus"],
    [4.75, 4.90, "by"], [4.90, 5.35, "candlelight."],
]
voice = 5.6
xf = server.XFADE_DUR
durs = server._beat_durations(beats, words, voice)
print("durs", durs)

# Replay media_engine.compile_timeline offsets: offset_1 = d0 - xfade, then += d_i - xfade.
offset = durs[0] - xf
expected = [0.08, 2.10, 3.90]
failures = []
for i in range(1, len(durs)):
    ends = offset + xf
    print(f"cut {i}: transition ends at {ends:.3f}s, expected {expected[i]:.3f}s")
    if abs(ends - expected[i]) > 0.02:
        failures.append(i)
    offset += durs[i] - xf
total = sum(durs) - xf * (len(durs) - 1)
print(f"timeline total {total:.3f}s, voice {voice:.3f}s")
if abs(total - voice) > 0.02:
    failures.append("total")
if failures:
    raise SystemExit(f"FAILED: {failures}")
print("PASS: every cut lands on its sentence's first spoken word; timeline matches voice")
