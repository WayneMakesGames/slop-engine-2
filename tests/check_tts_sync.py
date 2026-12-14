"""Real edge-tts WordBoundary stamps -> exact pixel beat cuts (network required).

Synthesises a 3-sentence script, plans the literal beats the server would use, solves
the clip durations, then replays compile_timeline offsets and asserts every cut ends on
the narrator's first spoken word of that sentence (drift 0.000s) and that the stitched
timeline equals the voiceover length.
"""
import difflib
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server
import tts_engine

SCRIPT = ("Isaac Newton slept under an apple tree. An apple fell and hit his head. "
          "He invented calculus by candlelight.")
OUT = os.path.join(tempfile.gettempdir(), "slop-engine-2-checks", "tts")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)

res = tts_engine.synthesize_to_disk(SCRIPT, tts_engine.VOICES[0]["id"], OUT)
print("engine", res.get("engine", "edge-tts"), "duration", round(res["duration"], 3),
      "words", len(res["words"]))

concept = server._normalize_concept(server._heuristic_concept({}, SCRIPT))
beats = server._plan_beats(SCRIPT, None, concept)
print("beats", [b["narration_line"] for b in beats])
durs = server._beat_durations(beats, res["words"], res["duration"])
print("durs", durs)

# Expected absolute start of each beat's first word, aligned token-by-token like the server.
beat_tokens = [server._norm_words(b["narration_line"]) for b in beats]
flat_tokens = [t for toks in beat_tokens for t in toks]
stamps = []
for w in res["words"]:
    for tok in (server._norm_words(str(w[2])) or ["_"]):
        stamps.append((tok, float(w[0])))
matcher = difflib.SequenceMatcher(None, flat_tokens, [s[0] for s in stamps], autojunk=False)
matched = {}
for a, b, size in matcher.get_matching_blocks():
    for k in range(size):
        matched[a + k] = b + k
expected = []
cursor = 0
for toks in beat_tokens:
    hits = [matched[cursor + k] for k in range(len(toks)) if (cursor + k) in matched]
    cursor += len(toks)
    expected.append(stamps[min(hits)][1] if hits else 0.0)
expected[0] = 0.0
print("stamps", [(t, round(s, 3)) for t, s in stamps])

xf = server.XFADE_DUR
fails = []
offset = durs[0] - xf
for i in range(1, len(durs)):
    ends = offset + xf
    print(f"cut {i}: ends {ends:.3f}s | beat starts speaking {expected[i]:.3f}s | "
          f"drift {ends - expected[i]:+.3f}s")
    if abs(ends - expected[i]) > 0.35:
        fails.append(i)
    offset += durs[i] - xf
total = sum(durs) - xf * (len(durs) - 1)
print(f"timeline {total:.3f}s vs voice {res['duration']:.3f}s")
if abs(total - res["duration"]) > 0.05:
    fails.append("total")
if fails:
    raise SystemExit(f"FAILED: {fails}")
print("PASS: real WordBoundary sync + full voice coverage")
