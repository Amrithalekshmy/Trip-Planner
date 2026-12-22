"""
Offline itinerary builder: used when the AI isn't available.
Spreads a destination's highlights across the trip with sensible pacing:
arrival day light, one big thing per day, a free day on longer trips.
"""
from backend.data.destinations import MONTH_NAMES

EVENINGS = [
    "Sunset walk and dinner at a family-run local restaurant",
    "Try the regional speciality at a busy local spot (busy = good)",
    "Night market or old-town stroll",
    "Slow evening: cafe, journal, early night for tomorrow",
    "Ask your host for their favourite dinner place",
]


def build(dest: dict, days: int, month: int | None, budget: str, travelers: int) -> dict:
    days = max(1, min(days, 21))
    hl = list(dest.get("highlights", [])) or ["Explore the area"]
    plan = []
    for i in range(days):
        d = i + 1
        if d == 1:
            day = {"title": "Arrive & settle in", "morning": f"Travel to {dest['name']} (nearest airport: {dest.get('airport', '?')})",
                   "afternoon": "Check in, wander the neighbourhood, pick up a local SIM",
                   "evening": EVENINGS[0]}
        elif d == days and days > 2:
            day = {"title": "Last look & depart", "morning": f"Revisit your favourite spot, or {hl[-1]}",
                   "afternoon": "Souvenirs from local makers, then head out", "evening": "Departure"}
        elif days >= 6 and d == days // 2 + 1:
            day = {"title": "Free day", "morning": "Sleep in, no plans",
                   "afternoon": "Follow a tip from a local, or rest", "evening": EVENINGS[3]}
        else:
            h = hl[(i - 1) % len(hl)]
            nxt = hl[i % len(hl)]
            day = {"title": h, "morning": f"Early start for {h} (beat the crowds and the heat)",
                   "afternoon": f"Lunch nearby, then {nxt}" if days < len(hl) + 2 else "Lunch nearby, then slow exploring",
                   "evening": EVENINGS[(i % (len(EVENINGS) - 1)) + 1]}
        day.update({"day": d, "food": "Ask locals for the regional speciality", "stay_area": dest["name"]})
        plan.append(day)

    month_txt = MONTH_NAMES[month - 1] if month else None
    good = month in dest.get("best_months", []) if month else None
    overview = f"{days} days in {dest['name']}, {dest['country']}. {dest.get('blurb', '')}"
    if month_txt:
        overview += (f" {month_txt} is one of the best times to visit." if good
                     else f" Note: {month_txt} isn't peak season, so check the weather and openings.")
    return {
        "title": f"{dest['name']} · {days}-day plan",
        "overview": overview,
        "days": plan,
        "getting_there": f"Fly into {dest.get('airport', 'the nearest airport')}, then local transfer.",
        "getting_around": "Mix of local buses, shared taxis and walking. Hire a driver for remote spots.",
        "guides": "See the Guides tab for licensed local guides and trusted platforms.",
        "local_tips": [
            "Carry some cash: small places may not take cards.",
            "Learn 5 words of the local language: hello, thank you, please, delicious, how much.",
            "Go early to popular viewpoints for the light and to avoid crowds.",
        ],
        "packing": ["Comfortable walking shoes", "Reusable water bottle", "Power bank", "Light rain jacket"],
        "events": [],
        "source": "offline",
    }
