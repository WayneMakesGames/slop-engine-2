import json
import re
from urllib.parse import quote
import requests
from duckduckgo_search import DDGS


def fetch_real_facts(topic: str, niche: str = "") -> str:
    """Pulls verified real-world facts from Wikipedia + DuckDuckGo before scripting."""
    facts = []

    # 1. Wikipedia REST summary
    clean_topic = re.sub(r"[^a-zA-Z0-9\s\-]", "", topic).strip()
    if clean_topic:
        try:
            wiki_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(clean_topic.replace(' ', '_'))}"
            r = requests.get(wiki_url, headers={"User-Agent": "AIVideoStudio/2.0"}, timeout=8)
            if r.status_code == 200:
                data = r.json()
                extract = data.get("extract", "").strip()
                if extract:
                    facts.append(f"[Wikipedia: {data.get('title', clean_topic)}] {extract}")
        except Exception:
            pass

    # 2. DuckDuckGo web search
    try:
        query = f"{topic} {niche} facts".strip()
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=5))
            for item in results:
                title = item.get("title", "")
                body = item.get("body", "")
                if body:
                    facts.append(f"[{title}] {body}")
    except Exception:
        pass

    if not facts:
        return "No external snippets retrieved. Stick strictly to verified real-world history/science—no sci-fi or invented lore."
    return "\n".join(facts[:6])


def research_trends(niche: str, seed: str = "", client=None) -> list[dict]:
    """Combines DuckDuckGo + YouTube Autocomplete and asks DeepSeek for 5 SEO ideas."""
    query = (seed or niche).strip()
    yt_suggestions = []
    web_snippets = []

    try:
        r = requests.get(
            f"http://suggestqueries.google.com/complete/search?client=firefox&ds=yt&q={quote(query)}",
            timeout=6,
        )
        if r.status_code == 200:
            yt_suggestions = r.json()[1][:8]
    except Exception:
        pass

    try:
        with DDGS() as ddgs:
            for item in ddgs.text(f"trending {niche} {seed} 2026", max_results=6):
                web_snippets.append(f"- {item.get('title', '')}: {item.get('body', '')}")
    except Exception:
        pass

    if client is None:
        return [
            {
                "title": s,
                "hook": f"Most people get {s} completely wrong.",
                "why": "High YouTube search autocomplete interest.",
                "keywords": [s, niche],
            }
            for s in (yt_suggestions[:5] or [f"{niche} mystery"])
        ]

    prompt = f"""Niche: {niche}
Seed: {seed or '(auto)'}
YouTube Autocomplete Queries: {json.dumps(yt_suggestions)}
Live Web Snippets:
{chr(10).join(web_snippets)}

Return ONLY valid JSON:
{{"ideas": [
  {{"title": "catchy <60 char title", "hook": "1-sentence in-media-res opening hook", "why": "why viewers watch to the end", "keywords": ["kw1", "kw2", "kw3"]}}
]}}
Give exactly 5 distinct, high-retention ideas."""

    res = client.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    data = json.loads(res.choices[0].message.content)
    return data.get("ideas", [])[:5]
