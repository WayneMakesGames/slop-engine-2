import json
import re
import statistics

BANNED_WORDS = [
    "delve", "embark", "navigate", "leverage", "utilize", "harness", "foster",
    "bolster", "underscore", "streamline", "elevate", "unlock", "unleash",
    "empower", "revolutionize", "showcase", "facilitate", "spearhead", "catalyze",
    "tapestry", "vibrant", "bustling", "intricate", "pivotal", "crucial",
    "robust", "seamless", "comprehensive", "holistic", "multifaceted", "nuanced",
    "dynamic", "ever-evolving", "cutting-edge", "groundbreaking", "transformative",
    "meticulous", "realm", "landscape", "paradigm", "synergy", "ecosystem",
    "framework", "beacon", "testament", "cornerstone", "game-changer", "deep dive",
    "quietly", "built different", "built to last", "moreover", "furthermore",
    "additionally", "in conclusion", "in summary", "ultimately",
]

BANNED_REGEXES = [
    ("Contrast reframe (not just X, it's Y)", r"\bnot just\b[^.?!]{1,60},\s*(?:it'?s|but)\b"),
    ("Contrast reframe (isn't about X)", r"\bisn'?t about\b[^.?!]{1,60}[.—-]\s*(?:it'?s|this is) about\b"),
    ("Contrast reframe (less about X, more about Y)", r"\bless about\b[^.?!]{1,60}[,;—-]\s*more about\b"),
    ("Contrast reframe (not about X, it's about Y)", r"\bnot about\b[^.?!]{1,60}[,;—.-]\s*(?:it'?s|this is)\s+about\b"),
    ("Contrast reframe (wasn't X, it was Y)", r"\b(?:was|were)n'?t\b[^.?!]{1,60}[,;—-]\s*(?:it|they|he|she)\s+(?:was|were)\b"),
    ("Contrast reframe (less about)", r"\bless about\b[^.?!]{1,50},\s*more about\b"),
    ("Contrast reframe (wasn't X, it was Y)", r"\bwasn'?t\b[^.?!]{1,50}[,\u2014-]\s*it was\b"),
    ("No X. No Y. tricolon", r"\b(no|zero|without)\s+[\w\s]{1,25}[.,!]\s*(no|zero|without)\s+[\w\s]{1,25}"),
    ("Mechanical 3-word tricolon", r"(\b\w+\b)[.!]\s+(\b\w+\b)[.!]\s+(\b\w+\b)[.!]"),
    ("Signposting / throat-clearing", r"\b(in today'?s fast-paced|have you ever wondered|it'?s important to note|when it comes to|at its core|experts argue)\b"),
    ("Missing contractions (casual narration)", r"\b(?:do not|did not|cannot|can not|was not|were not|would not|could not|should not|have not|has not)\b"),
]

HUMAN_SCRIPT_RULES = """
ANTI-CLANKER HUMAN WASH RULES (MANDATORY):
1. BANNED WORDS (NEVER USE): delve, embark, navigate, leverage, utilize, harness, foster, bolster, underscore, streamline, elevate, unlock, unleash, empower, revolutionize, showcase, facilitate, spearhead, catalyze, tapestry, vibrant, bustling, intricate, pivotal, crucial, robust, seamless, comprehensive, holistic, multifaceted, nuanced, dynamic, ever-evolving, cutting-edge, groundbreaking, transformative, meticulous, realm, landscape, paradigm, synergy, ecosystem, framework, beacon, testament, cornerstone, game-changer, deep dive, quietly, built different, built to last, moreover, furthermore, additionally, in conclusion, ultimately.
2. BANNED STRUCTURES:
   - ZERO "It's not just X, it's Y", "Less about X, more about Y", "Not about X—it's about Y", or "Wasn't X, it was Y" contrast reframes.
   - ZERO "No X. No Y. No Z." or "Fast. Simple. Effective." mechanical tricolons.
   - ZERO "Have you ever wondered", "In today's world", "It's important to note", "Experts argue".
   - MAX 2 em-dashes (—) across the entire script. Use periods, commas, or line breaks instead.
3. ORAL STORYTELLING CADENCE:
   - Start IN MEDIA RES (specific date, place, or physical action—never warm up).
   - Use uneven burst rhythm (sentence word-count stdev >= 3.5): mix 2-5 word punches with 12-18 word lines. NEVER write 3+ sentences in a row of similar length.
   - Always use natural contractions (didn't, wasn't, couldn't, don't, can't), concrete names/dates/numbers, and spoken bridges ("So", "Turns out", "Except").
   - Sound like a sharp friend telling a wild true story over coffee.
4. FEW-SHOT CALIBRATION:
   - CLANKER (NEVER): "In 1934, Bonnie and Clyde weren't just outlaws—they were a symbol. No warning. No mercy."
   - HUMAN (TARGET): "May 23, 1934. Six deputies hid in the pine brush outside Gibsland, Louisiana, waiting on a stolen tan Ford. Bonnie had a half-eaten sandwich in her lap."
""".strip()


def scan_clankers(text: str) -> list[str]:
    """Returns banned words plus banned structures, collapsing overlapping regex matches."""
    caught = []
    lower = text.lower()
    for word in BANNED_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", lower):
            caught.append(word)

    matches = []
    for label, pattern in BANNED_REGEXES:
        for m in re.finditer(pattern, lower):
            if m.end() > m.start():
                matches.append((m.start(), m.end(), label))
    matches.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    claimed: list[tuple[int, int]] = []
    for start, end, label in matches:
        if any(start < c_end and c_start < end for c_start, c_end in claimed):
            continue
        claimed.append((start, end))
        caught.append(label)
    return caught


def check_rhythm_variance(text: str) -> list[str]:
    """Flags flat AI cadence: sentence word-count stdev < 3.2 over 4+ sentences,
    3+ consecutive sentences within +/-2 words, or more than 2 em-dashes."""
    flags: list[str] = []
    sentences = [s.strip() for s in re.split(r"[.!?]+", text) if len(s.strip().split()) > 0]
    counts = [len(s.split()) for s in sentences]

    if len(counts) >= 4:
        stdev = statistics.stdev(counts)
        if stdev < 3.2:
            flags.append(f"Metronome AI cadence detected (word-count stdev {stdev:.2f} < 3.2)")

    flat_run = any(
        max(counts[i : i + 3]) - min(counts[i : i + 3]) <= 2
        for i in range(len(counts) - 2)
    )
    if flat_run:
        flags.append("Flat cadence run (3+ consecutive sentences within +/-2 words)")

    em_dash_count = text.count("\u2014") + text.count("--")
    if em_dash_count > 2:
        flags.append(f"Em-dash overuse ({em_dash_count} > 2)")
    return flags


def collect_issues(text: str) -> list[str]:
    """scan_clankers + check_rhythm_variance with duplicate labels collapsed."""
    issues: list[str] = []
    for item in scan_clankers(text) + check_rhythm_variance(text):
        if item not in issues:
            issues.append(item)
    return issues


# "Fast. Simple. Effective." is the one banned structure an LLM keeps re-emitting even
# after being told not to, so the wash repairs it mechanically instead of asking again.
_TRICOLON_RE = re.compile(
    r"\b([A-Za-z][A-Za-z'-]*)\s*([.!])\s+([A-Za-z][A-Za-z'-]*)\s*([.!])\s+([A-Za-z][A-Za-z'-]*)\s*([.!])"
)


def break_mechanical_tricolons(text: str) -> str:
    """Merges three clipped one-word sentences into one comma list (idempotent)."""
    def repl(m: re.Match) -> str:
        return f"{m.group(1)}, {m.group(3).lower()}, {m.group(5).lower()}."

    return _TRICOLON_RE.sub(repl, text)


def apply_human_wash(client, script: str, target_words: int | None = None, note: str = "") -> dict:
    initial_caught = collect_issues(script)

    length_rule = ""
    if target_words:
        length_rule = (
            f"SMART NARRATIVE COMPRESSION: Mold and tighten the script to ~{target_words} words "
            f"(between {max(35, target_words - 12)} and {target_words + 12} words). "
            "NEVER chop off the ending! Keep the full Hook -> Escalation -> Payoff arc intact and logical."
        )

    user_note = f"User note: {note}" if note.strip() else ""
    current = script.strip()
    remaining = list(initial_caught)

    for _pass in range(2):
        prompt = f"""Rewrite this video narration script using the Anti-Clanker Human Wash.
{HUMAN_SCRIPT_RULES}
{length_rule}
{user_note}
Caught AI tells / cadence issues to eliminate completely: {json.dumps(remaining)}

Original Script:
\"\"\"{current}\"\"\"

Return ONLY valid JSON: {{"script": "the washed, natural, spoken script"}}"""

        res = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        washed = json.loads(res.choices[0].message.content).get("script", current).strip()
        if washed:
            current = washed
        remaining = collect_issues(current)
        if not remaining:
            break

    # Deterministic last resort for the one structure the model cannot stop writing.
    repaired = break_mechanical_tricolons(current)
    if repaired != current:
        current = repaired
    remaining = collect_issues(current)

    words = len(current.split())
    return {
        "script": current,
        "caught": initial_caught,
        "remaining": remaining,
        "word_count": words,
        "est_seconds": max(1, round(words / 2.6)),
    }
