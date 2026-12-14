import json
import os
import feedparser
import requests
from google import genai

FEEDS = [
    "https://www.reddit.com/r/dealsforindia/.rss",
    "https://www.reddit.com/r/IndianGaming/.rss",
    "https://www.reddit.com/r/FreeGameFindings/.rss",
    "https://www.indiafreestuff.in/feed/",
]

EPIC_FREE_URL = (
    "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
    "?locale=en-US&country=IN&allowCountries=IN"
)

EPIC_SEARCH_URL = "https://store.epicgames.com/graphql"
EPIC_SEARCH_QUERY = """
query searchStoreQuery($country: String!, $count: Int!, $sortBy: String!, $sortDir: String!) {
  Catalog {
    searchStore(
      country: $country
      count: $count
      sortBy: $sortBy
      sortDir: $sortDir
      category: "games/edition/base|games/bundle|editors"
    ) {
      elements {
        title
        productSlug
        catalogNs {
          mappings {
            pageSlug
          }
        }
        price(country: $country) {
          totalPrice {
            fmtPrice(discountPrice: true) {
              discountPrice
              originalPrice
            }
            discountPrice
            originalPrice
          }
        }
      }
    }
  }
}
"""

STEAM_FEATURED_URL = "https://store.steampowered.com/api/featuredcategories/?cc=in&l=english"

# Only trigger sale checks for massive discounts (70% to 99% off)
MIN_DISCOUNT_PERCENT = 70

FREEBIE_PROMPT = """
You are a strict freebie filter for a user in India.
Review the items below and return ONLY a JSON array of items that are:
1. 100% FREE (free physical sample, free merch/swag, free game giveaway, or ₹0 loot—NOT "buy X get Y", cashback-only, or paid deals).
2. Accessible in India (India shipping or digital claim).
3. Not spam, referral scams, or expired posts.

Each item in the returned JSON array must have keys: "title", "link", "reason".
If nothing qualifies, return [].

Items:
"""

FAMOUS_SALE_PROMPT = """
You are a gaming curator for a PC gamer.
Below is a list of PC games currently discounted by 70% to 99% on Steam or Epic Games.
Return ONLY a JSON array of the games from this list that are TOP, FAMOUS, AAA, or widely popular/critically acclaimed titles (e.g., major franchises, well-known racing/action/RPG/multiplayer hits, or famous indie classics).
EXCLUDE obscure shovelware, unknown low-budget titles, DLC-only packs, or soundtracks.

Keep the exact "id" and "line" fields for each selected game.
If no famous games are in the list, return [].

Discounted Games:
"""


def fetch_epic_freebies() -> list[dict]:
    """Compulsory check: fetches 100% free games on Epic Games Store (India)."""
    results = []
    try:
        resp = requests.get(EPIC_FREE_URL, timeout=15)
        resp.raise_for_status()
        elements = resp.json()["data"]["Catalog"]["searchStore"]["elements"]
        for game in elements:
            promos = game.get("promotions") or {}
            current = promos.get("promotionalOffers") or []
            if not current:
                continue
            offers = current[0].get("promotionalOffers", [])
            is_free = any(
                o.get("discountSetting", {}).get("discountPercentage") == 0
                for o in offers
            )
            if not is_free:
                continue

            title = game.get("title", "Epic Free Game")
            mappings = game.get("catalogNs", {}).get("mappings") or []
            slug = (
                (mappings[0].get("pageSlug") if mappings else None)
                or game.get("productSlug")
                or ""
            )
            link = (
                f"https://store.epicgames.com/en-US/p/{slug}"
                if slug
                else "https://store.epicgames.com/en-US/free-games"
            )
            results.append({
                "title": f"[100% FREE — Epic Games] {title}",
                "link": link,
                "reason": "100% free on Epic Games Store (keep forever).",
            })
    except Exception as e:
        print(f"Epic freebie fetch warning: {e}")
    return results


def fetch_steam_deep_sales() -> list[dict]:
    deals = []
    try:
        resp = requests.get(STEAM_FEATURED_URL, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        for section in ("specials", "top_sellers", "new_releases"):
            items = (data.get(section) or {}).get("items") or []
            for item in items:
                disc = int(item.get("discount_percent") or 0)
                if disc < MIN_DISCOUNT_PERCENT or disc >= 100:
                    continue
                app_id = item.get("id")
                name = item.get("name", "Steam Game")
                final_price = item.get("final_price")
                orig_price = item.get("original_price")
                price_str = ""
                if isinstance(final_price, int) and isinstance(orig_price, int):
                    price_str = f" — ₹{orig_price // 100} → ₹{final_price // 100}"
                url = f"https://store.steampowered.com/app/{app_id}/" if app_id else "https://store.steampowered.com/"
                deals.append({
                    "id": f"steam-{app_id}-{disc}",
                    "title": name,
                    "line": f"• [Steam -{disc}%] **{name}**{price_str} ({url})",
                })
    except Exception as e:
        print(f"Steam sales fetch warning: {e}")

    unique = {d["id"]: d for d in deals}
    return list(unique.values())


def fetch_epic_deep_sales() -> list[dict]:
    deals = []
    try:
        payload = {
            "query": EPIC_SEARCH_QUERY,
            "variables": {
                "country": "IN",
                "count": 60,
                "sortBy": "currentPrice",
                "sortDir": "ASC",
            },
        }
        resp = requests.post(
            EPIC_SEARCH_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=15,
        )
        resp.raise_for_status()
        elements = (
            (((resp.json().get("data") or {}).get("Catalog") or {}).get("searchStore") or {}).get("elements")
            or []
        )
        for el in elements:
            title = el.get("title")
            total = (((el.get("price") or {}).get("totalPrice")) or {})
            orig = total.get("originalPrice")
            disc_price = total.get("discountPrice")
            if not title or not isinstance(orig, int) or not isinstance(disc_price, int):
                continue
            if orig <= 0 or disc_price >= orig:
                continue
            pct = round(((orig - disc_price) / orig) * 100)
            if pct < MIN_DISCOUNT_PERCENT or pct >= 100:
                continue

            mappings = el.get("catalogNs", {}).get("mappings") or []
            slug = (
                (mappings[0].get("pageSlug") if mappings else None)
                or el.get("productSlug")
                or ""
            )
            url = (
                f"https://store.epicgames.com/en-US/p/{slug}"
                if slug
                else "https://store.epicgames.com/en-US/browse"
            )
            fmt = total.get("fmtPrice") or {}
            orig_fmt = fmt.get("originalPrice") or f"₹{orig // 100}"
            disc_fmt = fmt.get("discountPrice") or f"₹{disc_price // 100}"
            deals.append({
                "id": f"epic-{title}-{pct}",
                "title": title,
                "line": f"• [Epic -{pct}%] **{title}** — {orig_fmt} → {disc_fmt} ({url})",
            })
    except Exception as e:
        print(f"Epic sales fetch warning: {e}")

    unique = {d["id"]: d for d in deals}
    return list(unique.values())


def fetch_candidates() -> list[dict]:
    items = []
    headers = {"User-Agent": "FreebieHunterBot/1.0"}
    for url in FEEDS:
        try:
            feed = feedparser.parse(url, agent=headers["User-Agent"])
            for entry in feed.entries[:12]:
                items.append({
                    "title": entry.get("title", "").strip(),
                    "link": entry.get("link", "").strip(),
                    "summary": entry.get("summary", "")[:250].strip(),
                })
        except Exception as e:
            print(f"Feed warning ({url}): {e}")
    return items


def load_seen(path: str = "seen_links.json") -> set[str]:
    if not os.path.exists(path):
        return set()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return set(data.get("seen", []))


def save_seen(seen: set[str], path: str = "seen_links.json") -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"seen": sorted(seen)[-800:]}, f, indent=2)


def ask_gemini_json(client: genai.Client, prompt: str, payload: list[dict]) -> list[dict]:
    if not payload:
        return []
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt + json.dumps(payload, ensure_ascii=False),
        config={"response_mime_type": "application/json"},
    )
    try:
        parsed = json.loads(response.text or "[]")
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def post_discord(webhook_url: str, content: str) -> None:
    resp = requests.post(webhook_url, json={"content": content[:1950]}, timeout=15)
    resp.raise_for_status()


def main() -> None:
    webhook_url = os.environ["DISCORD_WEBHOOK_URL"]
    client = genai.Client()
    seen = load_seen()

    # 1. COMPULSORY 100% FREE ALERTS (Epic Free + India Freebies/Samples/Games)
    epic_free = [g for g in fetch_epic_freebies() if g["link"] not in seen]
    fresh_rss = [c for c in fetch_candidates() if c["link"] and c["link"] not in seen]
    ai_free = ask_gemini_json(client, FREEBIE_PROMPT, fresh_rss)

    free_alerts = 0
    for m in epic_free + ai_free:
        link = m.get("link", "")
        if link and link not in seen:
            post_discord(
                webhook_url,
                f"🎁 **{m.get('title', '100% Freebie')}**\n"
                f"📝 **Details:** {m.get('reason', '100% free offer')}\n"
                f"🔗 **Claim:** {link}",
            )
            seen.add(link)
            free_alerts += 1

    for c in fresh_rss:
        seen.add(c["link"])

    # 2. 70%–99% OFF SALES (Filtered by Gemini for TOP / FAMOUS games only)
    raw_sales = [
        d for d in (fetch_steam_deep_sales() + fetch_epic_deep_sales())
        if d["id"] not in seen
    ]
    famous_sales = ask_gemini_json(client, FAMOUS_SALE_PROMPT, raw_sales)

    if famous_sales:
        lines = [d["line"] for d in famous_sales[:15] if "line" in d]
        if lines:
            post_discord(
                webhook_url,
                f"🔥 **Famous Games on Huge Sale ({MIN_DISCOUNT_PERCENT}%–99% Off)**\n"
                + "\n".join(lines),
            )

    # Mark all checked sale IDs as seen so we don't re-evaluate them every 3 hours
    for d in raw_sales:
        seen.add(d["id"])

    save_seen(seen)
    print(
        f"100% Free alerts sent: {free_alerts} | "
        f"70%+ sales checked: {len(raw_sales)} | "
        f"Famous game sales alerted: {len(famous_sales)}"
    )


if __name__ == "__main__":
    main()
