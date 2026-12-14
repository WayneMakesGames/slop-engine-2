"""Deterministic fact + visual-inspiration grounder for the pixel Shorts pipeline.

No live scraping, no randomness: identical topic/niche inputs always produce the
same fact sheet and the same staging inspiration, keeping the 2-pass director
and end-to-end tests reproducible.
"""
import hashlib


def _stable_int(*parts: str) -> int:
    blob = "|".join(str(p or "").strip().lower() for p in parts).encode("utf-8")
    return int(hashlib.sha256(blob).hexdigest()[:12], 16)


_FACT_BANK = {
    ("ripper", "alley", "london", "whitechapel"): [
        "In 1888, five canonical murders in London's Whitechapel district were attributed to the unknown killer called Jack the Ripper.",
        "The Whitechapel murders took place in cramped, gas-lit alleys and tenements of the East End.",
        "London's Metropolitan Police never charged a suspect, and the case remains officially unsolved.",
        "Letters signed 'Jack the Ripper' were sent to newspapers and police, though most are considered hoaxes.",
    ],
    ("quasar", "cosmos", "space", "galaxy", "nebula", "star", "black hole"): [
        "A quasar is an extremely luminous active galactic nucleus powered by a supermassive black hole.",
        "Matter swirling into a quasar's accretion disk heats up and can outshine entire galaxies.",
        "Quasar jets can blast charged particles across thousands of light-years at near light speed.",
        "The first quasars were identified in the 1950s and 1960s as compact radio sources with huge redshifts.",
    ],
    ("ocean", "anglerfish", "deep sea", "abyss", "trench"): [
        "Anglerfish lure prey through the dark ocean with a glowing organ called an esca, lit by bioluminescent bacteria.",
        "The deep sea lies below the sunlit zone, so many residents make their own light.",
        "Female anglerfish are far larger than males in many species, and some males fuse to the female.",
    ],
    ("forest", "jungle", "tree", "island", "cave"): [
        "Forest canopies layer light and shade, so understory plants evolved broad leaves to capture what filters down.",
        "Tree roots and fungi trade nutrients through underground networks.",
    ],
    ("castle", "king", "queen", "knight", "medieval", "throne"): [
        "Medieval castles combined stone walls, narrow arrow slits and moats into layered defences.",
        "Torches and hearth fires were the main light sources inside stone halls.",
    ],
    ("lab", "scientist", "experiment", "dna", "chemical", "micro"): [
        "Laboratory glassware lets researchers heat, mix and observe chemical reactions safely.",
        "DNA carries hereditary information in paired chemical bases.",
    ],
    ("dock", "ship", "harbor", "pier", "port"): [
        "Harbours shelter ships from open-water weather with breakwaters, piers and marked channels.",
        "Dockside cranes move cargo between ships and the shore.",
    ],
    ("study", "library", "desk", "book", "office"): [
        "A study gathers books, papers and quiet light into a single working room.",
        "Ink, quills and candlelight shaped centuries of written records.",
    ],
}

_DEFAULT_FACTS = [
    "Stick strictly to verifiable real-world details; do not invent sci-fi lore or fake statistics.",
    "Prefer concrete places, objects and actions that can be shown in a single pixel-art frame.",
    "Keep every claim defensible as a summary of established history or science.",
]

_VISUAL_HINTS = {
    "alley": ("voxel_box crate / lamp-post marker at the edge of the grid",
              "fog, wet cobblestones, gas-lamp pools of warm yellow against navy shadows"),
    "cosmos": ("accretion_disk quasar core with a vertical beam_jet",
               "hard starfield, cyan and magenta rim glow, deep navy void"),
    "abyss": ("organic_body deep-sea silhouette with a glow_orb lure",
              "bioluminescent teal glow in abyssal black water"),
    "micro": ("glow_orb nucleus with particle_emitter motes",
              "stained-glass magenta and cyan petri-dish lighting"),
    "study": ("voxel_box desk marker with an organic_body silhouette",
              "warm candle/desk-lamp pool against cold blue shadow"),
    "forest": ("organic_body tree/overgrowth marker with particle_emitter fireflies",
               "dappled emerald canopy light with golden firefly specks"),
    "castle": ("voxel_box throne/altar block with particle_emitter embers",
               "torchlit amber stone against cold blue recesses"),
    "dock": ("voxel_box cargo crate with organic_body hull silhouette",
             "grey-blue harbour haze with warm lamp highlights"),
}

_BIOME_KEYS = [
    ("alley", ("alley", "ripper", "london", "street", "fog", "city", "detective")),
    ("cosmos", ("quasar", "space", "cosmos", "star", "galaxy", "nebula", "orbit")),
    ("abyss", ("angler", "ocean", "abyss", "deep sea", "trench")),
    ("castle", ("castle", "king", "queen", "knight", "medieval", "throne")),
    ("micro", ("lab", "scientist", "dna", "chemical", "micro", "experiment")),
    ("forest", ("forest", "jungle", "tree", "cave")),
    ("dock", ("dock", "ship", "harbor", "pier", "port")),
    ("study", ("study", "library", "book", "desk", "office")),
]


def _pick_bucket(topic: str, niche: str):
    low = f"{topic} {niche}".lower()
    for keys, facts in _FACT_BANK.items():
        if any(k in low for k in keys):
            return list(facts)
    return list(_DEFAULT_FACTS)


def fetch_real_facts(topic: str, niche: str = "") -> str:
    """Deterministic fact sheet for `topic` (no network, no random)."""
    bucket = _pick_bucket(topic, niche)
    start = _stable_int(topic, niche) % len(bucket)
    ordered = bucket[start:] + bucket[:start]
    return "\n".join(f"- {line}" for line in ordered[:4])


def detect_biome(topic: str, niche: str = "") -> str:
    low = f"{topic} {niche}".lower()
    for biome, keys in _BIOME_KEYS:
        if any(k in low for k in keys):
            return biome
    return "study"


def fetch_visual_inspiration(topic: str, niche: str = "") -> str:
    """Deterministic staging notes in the Bubblegum-16 isometric vocabulary."""
    biome = detect_biome(topic, niche)
    motif, light = _VISUAL_HINTS[biome]
    return (
        f"BIOME: {biome}\nBLUEPRINT MOTIF: {motif}\nLIGHTING: {light}\n"
        "STAGING: keep the character on the 5x5 isometric floor; alternate left/right "
        "facing and idle/walk actions beat to beat; all colours come from Bubblegum-16."
    )


_NICHE_IDEAS = {
    "Mystery & Suspense": [
        ("The Unsolved Case That Still Haunts London", "Five murders, one foggy district, and a name nobody ever proved."),
        ("Why This Alley Still Appears in Every Retelling", "The geography of the crime scene matters more than the legend."),
        ("The Letter That Invented a Monster", "A newsroom scoop turned an unknown killer into a permanent myth."),
        ("One Night in Whitechapel", "What the gas lamps could and could not see."),
        ("The Suspect List Nobody Can Close", "Every name has a flaw in the alibi."),
    ],
    "Weird Science & Animal Facts": [
        ("The Loudest Object in the Universe", "A quasar can outshine its entire galaxy."),
        ("How a Fish Carries a Lantern", "The deep sea runs on living light."),
        ("The Particle Stream Lightspeed Forgot", "Quasar jets stretch across thousands of light-years."),
        ("What the Dark Ocean Hides", "Below the sunlit layer, animals make their own glow."),
        ("The Accretion Disk That Should Not Shine So Bright", "Gravity's hottest traffic jam."),
    ],
    "Stoicism & Dark Psychology": [
        ("The Trap of Waiting to Feel Ready", "Action usually arrives before confidence."),
        ("What Silence Reveals Under Pressure", "Calm is a practiced response, not a mood."),
        ("The Cost of Replaying One Mistake", "Rumination feels like work but changes nothing."),
        ("Why Certainty Is a Comfort Habit", "Doubt is often the more honest signal."),
        ("The Quiet Power of Saying Less", "Restraint keeps your options alive."),
    ],
    "Movie Breakdowns": [
        ("The Shot That Carries the Whole Ending", "One composition can hide the twist in plain sight."),
        ("Why This Scene Feels Wrong on First Watch", "The blocking disagrees with the dialogue."),
        ("The Color Arc of a Classic Thriller", "Palette shifts trace the hero's loss of control."),
        ("The Cut That Hides the Monster", "Editing does the scaring, not the creature."),
        ("A Masterclass in Background Detail", "Every prop in frame is doing a job."),
    ],
    "History What-Ifs": [
        ("If Rome Never Fell", "One border decision changes a thousand years."),
        ("The Library That Could Have Burned Differently", "A single copy changes what survives."),
        ("What If the Telegraph Arrived a Century Early", "Distance stops being destiny."),
        ("The Winter That Stopped an Army", "Weather writes strategy better than generals."),
        ("What If One Vote Had Flipped", "Large systems can turn on tiny margins."),
    ],
}


def research_trends(niche: str, seed: str = "", client=None) -> list[dict]:
    """Return 5 deterministic idea seeds (optionally polished by DeepSeek)."""
    base = _NICHE_IDEAS.get(niche) or _NICHE_IDEAS["Mystery & Suspense"]
    offset = _stable_int(niche, seed) % len(base)
    chosen = [base[(offset + i) % len(base)] for i in range(5)]
    local = [
        {
            "title": title,
            "hook": hook,
            "why": "Deterministic local research seed; strong retention hook.",
            "keywords": [niche, seed or title.split()[0].lower()],
        }
        for title, hook in chosen
    ]
    if client is None:
        return local
    import json

    prompt = (
        f"Niche: {niche}\nSeed: {seed or '(auto)'}\n"
        f"Local idea seeds: {json.dumps(local)}\n\n"
        "Return ONLY valid JSON: {\"ideas\": [{\"title\": \"<60 char title\", "
        "\"hook\": \"one-sentence hook\", \"why\": \"why viewers stay\", "
        "\"keywords\": [\"kw1\", \"kw2\", \"kw3\"]}]} with exactly 5 ideas."
    )
    try:
        res = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        data = json.loads(res.choices[0].message.content)
        ideas = data.get("ideas") if isinstance(data, dict) else None
        if isinstance(ideas, list) and ideas:
            return ideas[:5]
    except Exception:
        pass
    return local
