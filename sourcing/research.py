"""Discovery and qualification prompts, their JSON schemas, and the code-side pass/fail rules.

The model researches; the code decides. A coach is accepted only if every rule in `decide`
passes, so a confident but unsupported answer is still rejected.
"""
import re
from datetime import date
from urllib.parse import urlsplit

NULL_STR = {"type": ["string", "null"]}

DISCOVER_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["candidates"],
    "properties": {"candidates": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["name", "instagram_handle", "sport", "city", "country", "source_url"],
        "properties": {"name": {"type": "string"}, "instagram_handle": {"type": "string"},
                       "sport": {"type": "string"}, "city": NULL_STR, "country": NULL_STR,
                       "source_url": {"type": "string"}}}}},
}

RED_FLAGS = ["deceased_or_memorial", "inactive_account", "recreational_only", "not_a_combat_coach",
             "handle_belongs_to_someone_else", "organisation_or_promoter_not_coach", "fan_or_fighter_only",
             "outside_allowed_countries"]


def qualify_schema(sports, roles):
    return {
        "type": "object", "additionalProperties": False,
        "required": ["instagram_handle", "full_name", "gym", "sport", "role", "city", "country_code",
                     "handle_verified_url", "competitive_fighters", "competitive_evidence_url",
                     "competitive_evidence_date", "last_activity_date", "activity_evidence_url",
                     "decision_maker", "red_flags", "confidence", "summary"],
        "properties": {
            "instagram_handle": {"type": "string"},
            "full_name": NULL_STR, "gym": NULL_STR,
            "sport": {"type": ["string", "null"], "enum": [*sports, None]},
            "role": {"type": ["string", "null"], "enum": [*roles, None]},
            "city": NULL_STR,
            "country_code": NULL_STR,
            "handle_verified_url": NULL_STR,
            "competitive_fighters": {"type": ["boolean", "null"]},
            "competitive_evidence_url": NULL_STR,
            "competitive_evidence_date": NULL_STR,
            "last_activity_date": NULL_STR,
            "activity_evidence_url": NULL_STR,
            "decision_maker": {"type": ["boolean", "null"]},
            "red_flags": {"type": "array", "items": {"type": "string", "enum": RED_FLAGS}},
            "confidence": {"type": "number"},
            "summary": {"type": "string"},
        },
    }


RULES = """You research combat-sports coaches for UNLXCK, a training app for fighters and their coaches.
Use web search. Never guess: if you cannot find a fact on a page you actually opened, return null for it.
Every URL you return must be a page you found in this search, not one you constructed."""

DISCOVER = """Find up to {n} real coaches matching: "{query}".
Wanted: people who coach competitive fighters (amateur or pro) in {sports}, in {countries}:
head coaches, gym owners who coach, or combat-specific S&C coaches. Prefer small and medium fight teams.
Good sources: recent fight-card and event pages, gym websites, club directories, news about fighters naming their coach.
Not wanted: celebrities' trainers with no team, fitness influencers, recreational-only classes, promoters, fighters
who don't coach, accounts of people who have died.
For each, give the coach's own Instagram handle (without @) only if a page you found shows it, and the source page URL."""

QUALIFY = """Check this coach for outreach. Today is {today}.
Name: {name}. Instagram: @{handle} (https://www.instagram.com/{handle}/). Sport hint: {sport}. Found via: {source}.

Answer from pages you find now:
- handle_verified_url: a page (gym website, event page, news, or the profile itself) showing that @{handle} belongs to
  this coach or their gym. null if you can't confirm.
- country_code (ISO 3166-1 alpha-2) and city where they coach.
- role: their role ({roles}); sport: main sport ({sports}).
- competitive_fighters: do they currently coach fighters who compete? Give competitive_evidence_url
  (a fight card, result, or post naming them as coach) and its date (YYYY-MM-DD).
- last_activity_date and activity_evidence_url: the most recent dated sign the coach or gym is active.
- decision_maker: can they decide on training tools for their fighters (head coach, owner, lead S&C)?
- red_flags: every one that applies.
- confidence 0-1 that this is a qualified, active coach with the correct handle; summary: one sentence."""


HANDLE = re.compile(r"^[a-z0-9._]{1,30}$")


def valid_handle(handle):
    return bool(handle and HANDLE.match(handle))


def handle_key(handle):
    return (handle or "").strip().lstrip("@").lower().strip("/")


def _days_old(value, today):
    try:
        return (today - date.fromisoformat((value or "")[:10])).days
    except ValueError:
        return None


def _host(url):
    host = (urlsplit(url or "").hostname or "").lower()
    return host.removeprefix("www.")


def found(url, sources):
    """The URL (or another page on the same site) came back from the web search, so it wasn't invented."""
    if not url:
        return False
    if url in sources:
        return True
    host = _host(url)
    return bool(host) and any(_host(s) == host for s in sources)


def decide(result, sources, config, today):
    """Return a list of reasons to reject; empty means qualified."""
    reasons = []
    if result.get("red_flags"):
        reasons.append("red flags: " + ", ".join(result["red_flags"]))
    if (result.get("country_code") or "").upper() not in config["countries"]:
        reasons.append(f"country {result.get('country_code')} not allowed")
    if result.get("sport") not in config["sports"]:
        reasons.append("sport unknown")
    if result.get("role") not in config["roles"]:
        reasons.append("role unknown")
    if not result.get("decision_maker"):
        reasons.append("not shown to be a decision maker")
    if not found(result.get("handle_verified_url"), sources):
        reasons.append("Instagram handle not confirmed by a found page")
    if not result.get("competitive_fighters"):
        reasons.append("no competitive fighters found")
    elif not found(result.get("competitive_evidence_url"), sources):
        reasons.append("competitive evidence URL not from the search")
    else:
        age = _days_old(result.get("competitive_evidence_date"), today)
        if age is None or age > config["evidence_max_age_days"] or age < -1:
            reasons.append(f"competitive evidence date {result.get('competitive_evidence_date')} too old or missing")
    age = _days_old(result.get("last_activity_date"), today)
    if age is None or age > config["activity_max_age_days"] or age < -1:
        reasons.append(f"last activity {result.get('last_activity_date')} too old or missing")
    if (result.get("confidence") or 0) < config["min_confidence"]:
        reasons.append(f"confidence {result.get('confidence')}")
    return reasons


def notes(result, source):
    lines = [f"Sourced automatically {date.today().isoformat()} ({source}). {result.get('summary', '')}".strip(),
             f"Where: {result.get('city') or '?'}, {result.get('country_code')}. Role: {result.get('role')}"
             f"{' at ' + result['gym'] if result.get('gym') else ''}.",
             f"Handle proof: {result.get('handle_verified_url')}",
             f"Competitive proof ({result.get('competitive_evidence_date')}): {result.get('competitive_evidence_url')}",
             f"Last activity {result.get('last_activity_date')}: {result.get('activity_evidence_url')}"]
    return "\n".join(lines)

