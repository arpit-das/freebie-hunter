import json
import os
import feedparser
import requests
from google import genai

FEEDS = [
    "https://www.reddit.com/r/dealsforindia/.rss",
    "https://www.reddit.com/r/IndianGaming/.rss",
]

PROMPT_PREFIX = """
You are a strict freebie filter for a user in India.
Review the items below and return ONLY a JSON array of items that are:
1. 100% FREE (free sample, free merch/swag, free game giveaway—not "buy X get Y" or paid deals).
2. Accessible in India (or global with India shipping / digital claim).
3. Not spam, referral links, or expired posts.

Each item in the returned JSON array must have keys: "title", "link", "reason".
If nothing qualifies, return [].

Items:
"""


def fetch_candidates() -> list[dict]:
    items = []
    headers = {"User-Agent": "FreebieHunterBot/1.0"}
    for url in FEEDS:
        feed = feedparser.parse(url, agent=headers["User-Agent"])
        for entry in feed.entries[:15]:
            items.append({
                "title": entry.get("title", "").strip(),
                "link": entry.get("link", "").strip(),
                "summary": entry.get("summary", "")[:250].strip(),
            })
    return items


def load_seen(path: str = "seen_links.json") -> set[str]:
    if not os.path.exists(path):
        return set()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return set(data.get("seen", []))


def save_seen(seen: set[str], path: str = "seen_links.json") -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"seen": sorted(seen)[-500:]}, f, indent=2)


def filter_with_gemini(candidates: list[dict]) -> list[dict]:
    if not candidates:
        return []
    client = genai.Client()  # Reads GEMINI_API_KEY from environment
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=PROMPT_PREFIX + json.dumps(candidates, ensure_ascii=False),
        config={"response_mime_type": "application/json"},
    )
    try:
        parsed = json.loads(response.text or "[]")
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def send_discord_alert(webhook_url: str, match: dict) -> None:
    content = (
        f"**Freebie Match:** {match.get('title', 'Untitled')}\n"
        f"**Why:** {match.get('reason', 'Matches freebie rules')}\n"
        f"**Link:** {match.get('link', '')}"
    )
    resp = requests.post(webhook_url, json={"content": content}, timeout=15)
    resp.raise_for_status()


def main() -> None:
    webhook_url = os.environ["DISCORD_WEBHOOK_URL"]
    seen = load_seen()
    fresh = [c for c in fetch_candidates() if c["link"] and c["link"] not in seen]

    if not fresh:
        print("No new candidate links to check.")
        return

    matches = filter_with_gemini(fresh)
    for m in matches:
        link = m.get("link", "")
        if link and link not in seen:
            send_discord_alert(webhook_url, m)
            seen.add(link)

    for c in fresh:
        seen.add(c["link"])

    save_seen(seen)
    print(f"Checked {len(fresh)} new items; sent {len(matches)} alerts.")


if __name__ == "__main__":
    main()
