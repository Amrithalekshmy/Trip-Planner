"""
Offline "vibe engine": turns a free-text description into tags and ranks
our curated destinations. Used when no AI key is configured, and also
alongside the AI results.

Score = how well the vibes match
      + how good the chosen month is
      + how well crowd level fits the user's "hidden gem" preference
      + whether it fits the budget
"""
import re

from backend.data.destinations import DESTINATIONS, VIBE_SYNONYMS, MONTH_NAMES

BUDGET_TIERS = ("budget", "mid", "luxury")


def extract_vibes(text: str) -> list[str]:
    """Find which vibe tags a sentence mentions, e.g. 'quiet misty mountains' -> relaxing, mountains."""
    text = " " + text.lower() + " "
    found = []
    for tag, words in VIBE_SYNONYMS.items():
        for w in words:
            # word-boundary match so "sea" doesn't match "season"
            # allow plurals ("cafés", "beaches") but not other words ("season" != "sea")
            if re.search(r"(?<![a-zà-ÿ])" + re.escape(w) + r"(?:s|es)?(?![a-zà-ÿ])", text):
                found.append(tag)
                break
    return found


def find_twin_requests(text: str) -> list[str]:
    """Detect 'like Santorini' / 'similar to Bali' so we can suggest quieter twins."""
    text_l = text.lower()
    twins = {d["twin_of"] for d in DESTINATIONS}
    return [t for t in twins if t.lower() in text_l]


def month_score(dest: dict, month: int | None) -> float:
    if not month:
        return 0.5
    if month in dest["best_months"]:
        return 1.0
    if month in dest["ok_months"]:
        return 0.55
    return 0.0


def rank_destinations(
    description: str,
    month: int | None = None,
    budget: str = "mid",
    hidden_gem_level: int = 3,
    limit: int = 9,
) -> dict:
    """
    hidden_gem_level: 1 = popular is fine ... 5 = only places almost nobody visits.
    """
    vibes = extract_vibes(description)
    twins = find_twin_requests(description)
    if "budget" in vibes:
        budget = "budget"
    if "luxury" in vibes:
        budget = "luxury"

    max_daily = {"budget": 60, "mid": 160, "luxury": 10_000}.get(budget, 160)
    preferred_crowd = 6 - hidden_gem_level  # gem 5 -> crowd 1, gem 1 -> crowd 5

    results = []
    for d in DESTINATIONS:
        dv = set(d["vibes"])
        # tags like "budget"/"luxury" are handled by the budget score instead
        content_vibes = [v for v in vibes if v not in ("budget", "luxury")]
        matched = [v for v in content_vibes if v in dv]
        vibe_s = (len(matched) / len(content_vibes)) if content_vibes else 0.4

        m_s = month_score(d, month)
        crowd_s = 1 - abs(d["crowd"] - preferred_crowd) / 4
        cost_mid = d["cost"]["mid"] if budget != "budget" else d["cost"]["budget"]
        budget_s = 1.0 if cost_mid <= max_daily else max(0.0, 1 - (cost_mid - max_daily) / max_daily)
        twin_s = 1.0 if d["twin_of"] in twins else 0.0

        score = vibe_s * 50 + m_s * 25 + crowd_s * 12 + budget_s * 8 + twin_s * 20
        if month and m_s == 0.0:
            score -= 15  # strongly avoid bad seasons

        results.append({
            **d,
            "score": round(score, 1),
            "matched_vibes": matched,
            "month_fit": "best" if m_s == 1.0 else ("ok" if m_s > 0.5 else ("unknown" if not month else "off-season")),
            "why": _explain(d, matched, month, m_s, twins),
            "source": "curated",
        })

    results.sort(key=lambda r: r["score"], reverse=True)
    return {
        "interpreted": {
            "vibes": vibes,
            "twins": twins,
            "budget": budget,
            "month": MONTH_NAMES[month - 1] if month else None,
            "summary": _summary(vibes, twins, month, budget),
        },
        "destinations": results[:limit],
    }


def _explain(d, matched, month, m_s, twins):
    parts = []
    if matched:
        parts.append("Matches your vibe: " + ", ".join(matched))
    if d["twin_of"] in twins:
        parts.append(f"A quieter, often cheaper alternative to {d['twin_of']}")
    if month:
        mn = MONTH_NAMES[month - 1]
        if m_s == 1.0:
            parts.append(f"{mn} is one of the best months to go")
        elif m_s > 0.5:
            parts.append(f"{mn} is a decent shoulder month: fewer people, some trade-offs")
        else:
            best = ", ".join(MONTH_NAMES[m - 1][:3] for m in d["best_months"])
            parts.append(f"Not ideal in {mn}. Best: {best}")
    if d["crowd"] <= 2:
        parts.append("Still genuinely uncrowded")
    return ". ".join(parts) + "."


def _summary(vibes, twins, month, budget):
    s = "Looking for " + (", ".join(vibes) if vibes else "somewhere beautiful")
    if twins:
        s += f", with the feel of {', '.join(twins)} but fewer crowds"
    if month:
        s += f", travelling in {MONTH_NAMES[month - 1]}"
    s += f", on a {budget} budget."
    return s


def get_destination(dest_id: str) -> dict | None:
    return next((d for d in DESTINATIONS if d["id"] == dest_id), None)
