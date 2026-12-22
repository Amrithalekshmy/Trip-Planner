"""
AI-powered features (Anthropic API):
  1. discover(): understand a vibe description, search the live web, return
     destinations (biased towards less-touristy gems) as structured JSON.
  2. plan_trip(): build a day-by-day itinerary for one destination.

How it works: we give the model two tools.
  - web_search: a server tool that Anthropic runs, so the model can check the
    internet for current info (seasons, festivals, closures, new places).
  - submit_*: a tool *we* define with a strict JSON schema. The model "calls" it
    to hand back its final answer, so we always get valid structured data
    instead of free text we'd have to parse.
"""
import anthropic

from backend import config
from backend.data.destinations import MONTH_NAMES

_client: anthropic.AsyncAnthropic | None = None


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        # Zero-arg client: picks up ANTHROPIC_API_KEY or an `ant auth login` profile.
        _client = anthropic.AsyncAnthropic(timeout=180.0)
    return _client


class AIError(Exception):
    pass


WEB_SEARCH_TOOL = {"type": "web_search_20260318", "name": "web_search", "max_uses": 5}

COST_SCHEMA = {
    "type": "object",
    "properties": {
        "budget": {"type": "integer"},
        "mid": {"type": "integer"},
        "luxury": {"type": "integer"},
    },
    "required": ["budget", "mid", "luxury"],
    "additionalProperties": False,
}

SUBMIT_DESTINATIONS = {
    "name": "submit_destinations",
    "description": "Return the final list of recommended destinations. Call this exactly once, when your research is done.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "vibe_summary": {"type": "string", "description": "One sentence: what the traveller is really looking for."},
            "vibe_tags": {"type": "array", "items": {"type": "string"}},
            "destinations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "country": {"type": "string"},
                        "region": {"type": "string"},
                        "lat": {"type": "number"},
                        "lng": {"type": "number"},
                        "airport": {"type": "string", "description": "Nearest practical IATA airport code, 3 letters"},
                        "vibes": {"type": "array", "items": {"type": "string"}},
                        "why": {"type": "string", "description": "Why it matches this traveller's vibe, 1-2 sentences"},
                        "why_this_month": {"type": "string", "description": "Weather, season, festivals or crowds in the chosen month"},
                        "best_months": {"type": "array", "items": {"type": "integer"}, "description": "Ideal months, 1-12"},
                        "crowd": {"type": "integer", "description": "1 = almost no tourists, 5 = very crowded"},
                        "hidden_gem": {"type": "boolean"},
                        "twin_of": {"type": "string", "description": "Famous place this is a quieter alternative to, or empty string"},
                        "cost": COST_SCHEMA,
                        "highlights": {"type": "array", "items": {"type": "string"}},
                        "blurb": {"type": "string"},
                    },
                    "required": ["name", "country", "region", "lat", "lng", "airport", "vibes", "why",
                                 "why_this_month", "best_months", "crowd", "hidden_gem", "twin_of",
                                 "cost", "highlights", "blurb"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["vibe_summary", "vibe_tags", "destinations"],
        "additionalProperties": False,
    },
}

SUBMIT_ITINERARY = {
    "name": "submit_itinerary",
    "description": "Return the final day-by-day itinerary. Call this exactly once, when done.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "overview": {"type": "string"},
            "days": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "day": {"type": "integer"},
                        "title": {"type": "string"},
                        "morning": {"type": "string"},
                        "afternoon": {"type": "string"},
                        "evening": {"type": "string"},
                        "food": {"type": "string", "description": "A local dish or place to eat"},
                        "stay_area": {"type": "string"},
                    },
                    "required": ["day", "title", "morning", "afternoon", "evening", "food", "stay_area"],
                    "additionalProperties": False,
                },
            },
            "getting_there": {"type": "string"},
            "getting_around": {"type": "string"},
            "guides": {"type": "string", "description": "Where to find licensed local guides, and for which activities a guide is required or recommended"},
            "local_tips": {"type": "array", "items": {"type": "string"}},
            "packing": {"type": "array", "items": {"type": "string"}},
            "events": {"type": "array", "items": {"type": "string"}, "description": "Festivals or events happening during the trip, if any"},
        },
        "required": ["title", "overview", "days", "getting_there", "getting_around", "guides",
                     "local_tips", "packing", "events"],
        "additionalProperties": False,
    },
}

DISCOVER_SYSTEM = """You are the destination scout for a travel planner whose whole point is finding \
beautiful places beyond the obvious tourist hotspots.

Read the traveller's description for the feeling they want (the vibe), not just keywords. \
Use web search to check what's current: seasonal weather, festivals, closures, safety advisories.

Rules:
- Recommend 6 destinations from anywhere in the world that fit the vibe and the travel month.
- At least 4 of the 6 must be lesser-known places (crowd level 1-3). Avoid defaulting to Paris, Bali, Goa, \
Santorini, Phuket and similar mass-tourism names unless the traveller asks for them; when relevant, \
offer a quieter "twin" of a famous place instead.
- Only suggest places that are genuinely good in the chosen month. If the month is bad, say so in why_this_month.
- Respect the budget. Costs are rough USD per person per day for food, stay and local transport.
- Avoid places under a "do not travel" advisory.
- Coordinates must be accurate. Airport must be a real IATA code near the place.
When finished, call submit_destinations once."""

PLAN_SYSTEM = """You are an expert local trip planner. Build realistic, unhurried day-by-day \
itineraries: group nearby sights, allow for travel time, and mix famous highlights with local, \
lesser-known spots. Use web search to check opening seasons, festivals and anything that changed \
recently. Say where licensed local guides can be found (official tourism boards, guide associations, \
reputable platforms) and which activities need one. When finished, call submit_itinerary once."""


async def _run(system: str, user_msg: str, submit_tool: dict) -> dict:
    """Agent loop: let the model search the web, then capture the submit_* tool call."""
    messages: list = [{"role": "user", "content": user_msg}]
    container_id = None

    for _ in range(8):
        kwargs = {}
        if container_id:
            kwargs["container"] = container_id
        try:
            response = await client().beta.messages.create(
                model=config.AI_MODEL,
                max_tokens=16000,
                system=system,
                thinking={"type": "adaptive"},
                output_config={"effort": "medium"},
                tools=[WEB_SEARCH_TOOL, submit_tool],
                messages=messages,
                # If a safety classifier declines, retry on Anthropic's recommended fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **kwargs,
            )
        except anthropic.AuthenticationError as e:
            raise AIError("AI credentials are missing or expired. Run `ant auth login` or set ANTHROPIC_API_KEY.") from e
        except anthropic.RateLimitError as e:
            raise AIError("AI rate limit reached. Try again in a minute.") from e
        except anthropic.APIStatusError as e:
            raise AIError(f"AI API error ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise AIError("Could not reach the AI API (network problem).") from e
        except TypeError as e:  # raised by the SDK when no credentials can be resolved at all
            raise AIError(f"AI is not configured: {e}") from e

        if getattr(response, "container", None):
            container_id = response.container.id

        if response.stop_reason == "refusal":
            raise AIError("The AI declined this request. Try rephrasing your description.")

        for block in response.content:
            if block.type == "tool_use" and block.name == submit_tool["name"]:
                return block.input

        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "pause_turn":
            continue  # long web-search turn; send it back so the server continues
        messages.append({"role": "user", "content": f"Please call {submit_tool['name']} now with your final answer."})

    raise AIError("The AI did not return a result in time.")


async def discover(description: str, month: int | None, budget: str, hidden_gem_level: int,
                   origin: str | None, days: int | None) -> dict:
    month_txt = MONTH_NAMES[month - 1] if month else "flexible / any month"
    gem_txt = {1: "popular places are fine", 2: "mostly popular is fine", 3: "a mix of known and hidden",
               4: "mostly hidden gems", 5: "only true hidden gems, very few tourists"}[hidden_gem_level]
    msg = (
        f"Traveller's description: \"{description}\"\n"
        f"Travel month: {month_txt}\n"
        f"Budget level: {budget}\n"
        f"Hidden-gem preference: {gem_txt}\n"
        f"Flying from: {origin or 'not specified'}\n"
        f"Trip length: {days or 'not specified'} days"
    )
    data = await _run(DISCOVER_SYSTEM, msg, SUBMIT_DESTINATIONS)
    for d in data.get("destinations", []):
        d["id"] = ("ai-" + d["name"] + "-" + d["country"]).lower().replace(" ", "-")
        d["source"] = "ai"
        d["best_months"] = [m for m in d.get("best_months", []) if 1 <= m <= 12]
        d["ok_months"] = []
        d["crowd"] = min(5, max(1, int(d.get("crowd", 3))))
        if month:
            d["month_fit"] = "best" if month in d["best_months"] else "check"
    return data


async def plan_trip(destination: dict, days: int, month: int | None, budget: str,
                    description: str, travelers: int) -> dict:
    month_txt = MONTH_NAMES[month - 1] if month else "flexible"
    msg = (
        f"Destination: {destination.get('name')}, {destination.get('region', '')}, {destination.get('country')}\n"
        f"Trip length: {days} days, in {month_txt}\n"
        f"Travellers: {travelers}, budget level: {budget}\n"
        f"What they want: \"{description or 'a memorable, relaxed trip'}\"\n"
        f"Known highlights: {', '.join(destination.get('highlights', []))}"
    )
    return await _run(PLAN_SYSTEM, msg, SUBMIT_ITINERARY)
