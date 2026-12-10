"""What Luna reads, what it must return, and the code checks that decide every verdict.

Luna only reads profiles the existing Instagram discovery already collected (handle, bio, counts), plus
recent post captions from Meta's official API when available. Every claim must quote the bio or a caption
word for word; code checks each quote before it counts, and a caption quote carries that post's date.
Verdicts:
  qualified     coaches: a quoted combat coaching role on a public profile is enough.
                athletes: the SOP requirements are all quoted. Activity is verified when posts were available;
                otherwise the record says "activity unverified" and the reviewer checks it
  insufficient  something could not be shown from the bio (rechecked later; never written to Notion)
  disqualified  a disqualifier, a place outside the target countries, or an SOP limit (e.g. 10k+ followers);
                checked before anything else, and rechecked after 180 days
"""
import re
from datetime import date

ROLES = ["head coach", "coach", "gym owner", "S&C coach", "official gym account", "fighter", "other"]
COACH_ROLES = {"head coach", "coach", "gym owner", "S&C coach", "official gym account"}
SPORTS = ["Boxing", "MMA", "Muay Thai", "Kickboxing", "BJJ", "Wrestling", "S&C", "Other"]
SUPPORTS = ["role", "competitive", "hook", "activity", "location", "disqualifier"]
DISQUALIFIERS = ["under_18", "kids_only_program", "fan_or_media_page", "brand_or_shop", "recreational_only", "not_combat_sports",
                 "retired", "deceased_or_memorial"]

INSTRUCTIONS = """You screen Instagram profiles for UNLXCK, a fight-camp training app. Each profile is given as
@handle, its bio, follower and following counts, and sometimes numbered recent posts (date and caption).
Use ONLY that text. Never use outside knowledge, never guess.
For each profile return:
- type: coach (anyone who coaches or trains people in a combat sport: head coach, coach, gym or club owner,
  combat S&C coach, or a combat gym or club's official account),
  athlete (someone who trains or competes in a combat sport), or neither.
- name: the person's or gym's name only if the bio states it, else null.
- role, sport, level (professional / amateur / unknown), city, and country_code (ISO 2-letter) inferred from any
  place the text names: city, region, club or gym location, national team or flag emoji (e.g. "Khayelitsha" ZA,
  "@oslobokseklubb" NO, "Haut-Rhin" FR, "🇮🇪" IE). Flag emojis count. If several places are named, use where
  they train or coach now, and if any of them is GB, IE, US, CA, AU or NZ, use that one. Quote that place as
  location evidence. Null if no place is named.
- evidence: quotes copied EXACTLY from the bio (source 0) or from post N's caption (source N), keeping emojis and
  spelling, each with its source number and what it supports:
  role (they coach / compete / own a gym), competitive (coaches: their fighters compete, a fight team, champions;
  athletes: a record with at least one bout, a title, medal, ranking, result or representative honour).
  "Amateur boxer", "pro boxer" or a club name alone is role, not competitive. A record like "3-2" next to
  boxing words or 🥊 shows role and competitive (any record with at least one bout, e.g. "1-0");
  "0-0" is not competitive. A boxing title or result also shows
  the athlete role. hook (athletes: one specific verifiable detail such as a
  named gym, named coach or team, record, title, bout result or upcoming fight; a tagged @club or @gym in the
  bio is a named gym). A title or result already quoted as competitive can be the hook, activity (a post showing training,
  coaching, sparring or competing), location, disqualifier.
- disqualifier, quoted: under_18 (e.g. "managed by parents", an age under 18 stated in the bio, never digits
  in the handle, school year, "u15"/"u17" or
  junior/schoolboy/youth categories, "skills" bouts), kids_only_program (a club, program or coach for children
  or youth only, e.g. "kids", "keiki", "youth", "junior" programs), fan_or_media_page,
  brand_or_shop, recreational_only (fitness classes only), not_combat_sports, retired, deceased_or_memorial.
- hook (athletes only): the research note for Personalised DM Angle, written from the hook quote, short and
  factual (e.g. "Trains at Tonbridge ABC", "Won on points at York Hall"). Prefer a dated fight, result or
  announcement from a post. Null if there is no specific detail. Never generic praise.
Only quote what is really there. If something is not shown, leave it out. Keep quotes short."""

NULL_STR = {"type": ["string", "null"]}
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["profiles"],
    "properties": {"profiles": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["handle", "type", "name", "role", "sport", "level", "country_code", "city",
                     "disqualifier", "hook", "evidence"],
        "properties": {
            "handle": {"type": "string"},
            "type": {"type": "string", "enum": ["coach", "athlete", "neither"]},
            "name": NULL_STR, "role": {"type": "string", "enum": ROLES},
            "sport": {"type": "string", "enum": SPORTS},
            "level": {"type": "string", "enum": ["professional", "amateur", "unknown"]},
            "country_code": NULL_STR, "city": NULL_STR,
            "disqualifier": {"type": ["string", "null"], "enum": [*DISQUALIFIERS, None]},
            "hook": NULL_STR,
            "evidence": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["source", "quote", "supports"],
                "properties": {"source": {"type": "integer"}, "quote": {"type": "string"},
                               "supports": {"type": "string", "enum": SUPPORTS}}}}}}}},
}


def norm(text):
    return re.sub(r"\s+", " ", (text or "").replace("’", "'").replace("‘", "'")
                  .replace("“", '"').replace("”", '"')).strip().lower()


def prompt(profiles):
    out = []
    for p in profiles:
        lines = [f"@{p['handle']} | followers {p['followers']} | following {p['following']}", f"bio (0): {p['bio']}"]
        lines += [f"post {i} ({post['date']}): {post['caption']}" for i, post in enumerate(p.get("posts") or [], 1)]
        out.append("\n".join(lines))
    return "\n\n".join(out)


NO_BOUTS = re.compile(r"(?<!\d)0\s*[-–]\s*0(?![\d])")


def verified(answer, profile):
    """Evidence whose quote really is in the bio or the named post, with that post's date and link."""
    posts, out = profile.get("posts") or [], []
    for e in answer["evidence"]:
        src = e.get("source", 0)
        text = profile["bio"] if src == 0 else (posts[src - 1]["caption"] if 0 < src <= len(posts) else None)
        if text is not None and len(norm(e["quote"])) >= 3 and norm(e["quote"]) in norm(text):
            post = posts[src - 1] if src else {}
            if e["supports"] == "competitive" and NO_BOUTS.search(e["quote"]) and \
                    not re.search(r"[1-9]\s*[-–]\s*\d|\d\s*[-–]\s*[1-9]", e["quote"]):
                continue  # a 0-0 record is not competitive proof
            out.append({**e, "date": post.get("date") or None, "url": post.get("url")})
    return out


def decide(answer, profile, config, today):
    """Check Luna's answer against the stored profile. Returns (verdict, missing, evidence)."""
    evidence = verified(answer, profile)

    def has(kind):
        return any(e["supports"] == kind for e in evidence)

    kind = answer["type"]
    if kind == "coach" and answer.get("disqualifier") == "kids_only_program":
        answer = {**answer, "disqualifier": None}  # coaching juniors is still a relevant coaching role
    # Ruling someone out never writes anything, so Luna's reading is enough here (no quote needed).
    if answer.get("disqualifier"):
        return "disqualified", [answer["disqualifier"]], evidence
    if kind == "neither":
        return "disqualified", ["not a coach or athlete"], evidence
    country = answer.get("country_code")
    if country and country.upper() not in config["countries"]:
        return "disqualified", [f"country {country}"], evidence
    rules = config[kind]
    if kind == "athlete" and profile["followers"] >= rules["max_followers"]:
        return "disqualified", [f"{profile['followers']} followers (SOP: under {rules['max_followers']})"], evidence
    need = {"role": has("role") and (answer["role"] in COACH_ROLES) == (kind == "coach"),
            "sport": answer["sport"] in rules["sports"]}
    if kind == "athlete":  # coaches need only a quoted combat coaching role (Vital, 10 Dec 2026)
        need["competitive"] = has("competitive")  # the hook may come from the competitive quote (a title or result)
        need["hook"] = bool(answer.get("hook")) and (has("hook") or has("competitive"))
    if profile["private"]:
        need["public profile"] = False
    if profile.get("posts") is not None:  # posts were retrieved, so activity must show in them
        need["activity"] = any((today - date.fromisoformat(p["date"])).days <= config["activity_max_age_days"]
                               for p in profile["posts"] if p["date"])
    missing = [k for k, ok in need.items() if not ok]
    if not need["sport"] and has("role"):
        return "disqualified", [f"sport {answer['sport']} not in the SOP"], evidence
    return ("insufficient" if missing else "qualified"), missing, evidence


def notes(evidence, profile, today):
    posts = profile.get("posts")
    last = max((p["date"] for p in posts or [] if p["date"]), default=None)
    lines = [f"Sourced automatically {today.isoformat()} from Instagram discovery "
             f"({profile['seed_detail']}). Awaiting human approval.",
             f"Activity: last post {last} (Meta API)." if last else
             "Activity unverified (no post data): check recent posts at review.",
             "Check at review: appears 18+.",
             f"Bio: \"{profile['bio'][:300]}\""]
    lines += [f"- {e['supports']}{' ' + e['date'] if e['date'] else ''}: \"{e['quote'][:160]}\""
              f"{' ' + e['url'] if e['url'] else ''}" for e in evidence[:6]]
    return "\n".join(lines)[:1990]
