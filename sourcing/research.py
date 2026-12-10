"""What GPT reads, what it must return, and the code-side checks that decide every verdict.

GPT only reads pages this service fetched itself. Every claim must quote one of those pages
word for word; code checks each quote, each date and each handle before anything counts.
Verdicts:
  qualified     every requirement has verified evidence
  insufficient  something could not be verified (recheck later; never written to Notion)
  disqualified  a verified quote (or the gym's country) rules them out
"""
import re
from datetime import date

ROLES = ["head coach", "coach", "gym owner", "S&C coach", "official gym account", "fighter", "other"]
SPORTS = ["MMA", "Boxing", "Muay Thai", "Kickboxing", "BJJ", "Wrestling", "S&C", "Other"]
SUPPORTS = ["identity", "role", "competitive", "activity", "adult", "disqualifier"]
DISQUALIFIERS = ["deceased_or_memorial", "under_18", "recreational_only", "not_combat_sports",
                 "retired_or_inactive", "not_a_coach_or_fighter"]
COACH_ROLES = {"head coach", "coach", "gym owner", "S&C coach", "official gym account"}

INSTRUCTIONS = """You qualify prospects for UNLXCK, a fight-camp training app, from pages that are given to you.
Use ONLY the numbered documents. Never use outside knowledge, never guess, never invent a handle.
A prospect needs an Instagram handle that appears in the documents as [instagram:@handle] or as an Instagram profile document.
Prospects are of two types:
- coach: a head coach, gym owner, combat S&C coach, or the gym's official account, who coaches fighters who compete.
- athlete: an adult (18+) combat athlete who competes (amateur or pro).
For every claim give evidence: the document number and a quote copied EXACTLY from that document (one short sentence
or line, at least 12 characters), the date the quote shows (YYYY-MM-DD) if any, and what it supports:
identity (ties the person's name to the handle), role, competitive (coaches: their fighters compete; athletes: they
compete), activity (a dated sign of recent training, coaching, competing or posting), adult, disqualifier.
verdict: qualified only if identity, role, competitive and activity (and adult for athletes) are all evidenced;
disqualified only with a quoted disqualifier; otherwise insufficient, listing what is missing.
hook (athletes only): one specific, verifiable detail for outreach research, such as a dated bout or named gym or coach.
Leave out people with no Instagram handle in the documents."""

NULL_STR = {"type": ["string", "null"]}
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["gym", "prospects"],
    "properties": {
        "gym": {"type": "object", "additionalProperties": False,
                "required": ["name", "country_code", "city", "competitive_team"],
                "properties": {"name": NULL_STR, "country_code": NULL_STR, "city": NULL_STR,
                               "competitive_team": {"type": ["boolean", "null"]}}},
        "prospects": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["type", "name", "instagram_handle", "role", "sport", "level", "verdict", "missing",
                         "disqualifier", "hook", "evidence"],
            "properties": {
                "type": {"type": "string", "enum": ["coach", "athlete"]},
                "name": {"type": "string"}, "instagram_handle": {"type": "string"},
                "role": {"type": "string", "enum": ROLES},
                "sport": {"type": "string", "enum": SPORTS},
                "level": {"type": "string", "enum": ["professional", "amateur", "unknown"]},
                "verdict": {"type": "string", "enum": ["qualified", "insufficient", "disqualified"]},
                "missing": {"type": "array", "items": {"type": "string", "enum": SUPPORTS}},
                "disqualifier": {"type": ["string", "null"], "enum": [*DISQUALIFIERS, None]},
                "hook": NULL_STR,
                "evidence": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["doc", "quote", "date", "supports"],
                    "properties": {"doc": {"type": "integer"}, "quote": {"type": "string"}, "date": NULL_STR,
                                   "supports": {"type": "array",
                                                "items": {"type": "string", "enum": SUPPORTS}}}}}}}},
    },
}

FIND_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["url", "quote", "date"],
    "properties": {"url": NULL_STR, "quote": NULL_STR, "date": NULL_STR},
}
FIND = """Find one public web page, dated within the last 12 months, that shows {what}.
Return its URL, a sentence copied exactly from the page, and the page's date (YYYY-MM-DD). If none, return nulls."""


def norm(text):
    return re.sub(r"\s+", " ", (text or "").replace("’", "'").replace("‘", "'")
                  .replace("“", '"').replace("”", '"')).strip().lower()


def documents(docs):
    return "\n\n".join(f"[doc {i}] {d['url']}\n{d['text']}" for i, d in enumerate(docs, 1))


def check_evidence(item, docs, today):
    """Return the evidence item with a verified date, or None if the quote isn't really in the document."""
    if not 1 <= item.get("doc", 0) <= len(docs) or len(norm(item.get("quote"))) < 12:
        return None
    text, quote = norm(docs[item["doc"] - 1]["text"]), norm(item["quote"])
    pos = text.find(quote)
    if pos < 0:
        return None
    day = None
    try:
        day = date.fromisoformat((item.get("date") or "")[:10])
    except ValueError:
        pass
    # A date counts only if its year is printed in or near the quote, and it isn't in the future.
    if day and (str(day.year) not in text[max(0, pos - 400): pos + len(quote) + 400] or day > today):
        day = None
    return {**item, "date": day.isoformat() if day else None, "url": docs[item["doc"] - 1]["url"]}


def decide(prospect, docs, allowed_handles, country, config, today, last_post=None):
    """Verify everything GPT said. Returns (verdict, missing, evidence) or None to drop the prospect."""
    handle = prospect["instagram_handle"].strip().lstrip("@").lower()
    if handle not in allowed_handles:
        return None  # never accept a handle the sources didn't show
    evidence = [e for e in (check_evidence(i, docs, today) for i in prospect["evidence"]) if e]

    def has(kind, max_age=None):
        for e in evidence:
            if kind in e["supports"]:
                if max_age is None:
                    return True
                if e["date"] and (today - date.fromisoformat(e["date"])).days <= max_age:
                    return True
        return False

    if prospect.get("disqualifier") and has("disqualifier"):
        return "disqualified", [], evidence
    if country not in config["countries"]:
        return ("disqualified", [], evidence) if country else ("insufficient", ["location"], evidence)
    need = {"identity": any(f"@{handle}" in norm(e["quote"]) or e["url"].rstrip("/").lower().endswith(f"/{handle}")
                            for e in evidence if "identity" in e["supports"]),
            "role": has("role") and (prospect["role"] in COACH_ROLES) == (prospect["type"] == "coach"),
            "competitive": has("competitive", config["evidence_max_age_days"]),
            "activity": has("activity", config["activity_max_age_days"])
            or has("competitive", config["activity_max_age_days"])
            or bool(last_post and (today - date.fromisoformat(last_post)).days <= config["activity_max_age_days"])}
    if prospect["type"] == "athlete":
        need["adult"] = has("adult") or (prospect["level"] == "professional" and need["competitive"])
        need["hook"] = bool(prospect.get("hook")) and need["competitive"]
    missing = [k for k, ok in need.items() if not ok]
    return ("insufficient" if missing else "qualified"), missing, evidence


def notes(evidence, source, today):
    lines = [f"Sourced automatically {today.isoformat()} from {source}. Awaiting human approval."]
    for e in evidence[:6]:
        when = f" {e['date']}" if e["date"] else ""
        lines.append(f"- {'/'.join(e['supports'])}{when}: {e['url']} \"{e['quote'][:180]}\"")
    return "\n".join(lines)[:1990]
