"""Score verified evidence only. No model-generated numbers or DM copy."""
import hashlib
import re

CUSTOMER = dict(fighter_coaching=10, paid=20, roster=20, remote=15, authority=15, tracking=10, growth=10, elite=10)
PARTNER = dict(network=25, pilot=25, development=20, circuit=15, partnerships=10, contact=5)
PARTNER_ROLES = {
    "federation": r"federation|secretary general|performance director|director of performance|governing body|technical director|training director|high performance director|athlete development director|head of (?:s&c|strength and conditioning)",
    "national": r"gb boxing coach|high[ -]performance coach|national (?:\w+ )?(?:team|coach|squad|selector)|team (england|gb|usa)",
    "regional": r"regional|pathway|county squad|performance program|talent program",
    "educator": r"coach(es|ing)? (education|development|mentor|educator)|mentor(ing)? coaches|performance consultan|coach education",
    "agency": r"fighter manage|athlete manage|sports agency|fight management|fighter agent|boxing management|talent management",
    "university": r"university|college|varsity",
}
# Require the supporting quote itself to contain a relevant signal.
SIGNALS = {
    "paid": r"£|€|\$|pricing|subscription|\bpaid\b|packages?|per month|/month",
    "remote": r"online|remote|hybrid|virtual",
    "authority": r"owner|founder|head coach|director|ceo|principal",
    "tracking": r"check[ -]?ins?|\btrack(?:s|ed|ing)?\b|\bmonitor(?:s|ed|ing)?\b|coachlogik|trainheroic|truecoach|trainerize|teambuildr|kahunas",
    "growth": r"expanding|hiring|recruiting coaches|growing our team|seeking software",
    "elite": r"professional|\bpro\b|elite|olympic|ufc|national team|world title|\bchamps?\b",
    "network": r"clubs|gyms|academies|teams|coaches",
    "pilot": r"director|head coach|founder|owner|chair|president|programme lead|program lead",
    "development": r"development|pathway|coach education|performance|mentorship|national team coach",
    "circuit": r"championship|national team|national squad|tournament|fight team|olympic|world cup|ufc",
    "partnerships": r"partner|collaborat|pilot programme",
    "contact": r"@\S+\.\w+|\bdm\b|contact|enquiries|whatsapp",
    "limited": r"wait[ -]?list|limited (spaces|spots|availability)|\d+ (spaces|spots) left|fully booked",
    "software": r"coachlogik|trainheroic|truecoach|trainerize|teambuildr|kahunas",
    "pdf": r"\bpdfs?\b",
    "team": r"fight team|competition team|fight camp|fight squad|boxing stable",
    "facility": r"performance (centre|center|facility|gym)|training facility",
    "adult_team": r"\b(adults?|seniors?|professional|pro|ufc)\b",
}
SPORTS = ("Boxing", "MMA", "Muay Thai", "Kickboxing")
EXCLUDED = re.compile(r"\b(?:bjj|jiu[ -]?jitsu|wrestl\w*)\b", re.I)
TARGET = re.compile(r"\b(?:box(?:ing|ers?)|mma|mixed martial arts|muay[ -]?thai|kick[ -]?boxing)\b", re.I)


def outside_focus(text):
    return EXCLUDED.search(text) and not TARGET.search(text)


COMBAT = re.compile(r"\b(boxing|boxer[s]?|mma|mixed martial arts|muay[ -]?thai|kick[ -]?boxing|fighters?|combat sports?|fight team)\b|🥊", re.I)
COUNT = re.compile(r"(?<![\d.,-])(\d{1,4})\+?\s+(?:active |competitive |adult |pro |senior )*(?:fighters|competitors|boxers)\b", re.I)

CTA = {"A": "Want the details?", "B": "Open to a quick look?"}

MESSAGES = {
    "limited": "We built Unlxck to help you take on more fighters without spending more evenings chasing check-ins.",
    "software": "Unlxck helps you adjust a fighter’s next session based on how they’ve recovered from sparring, without chasing an update.",
    "pdf": "Unlxck helps you see who’s following the plan you sent by PDF without messaging every fighter.",
    "large": "Unlxck helps you spot who needs a follow-up without going through every fighter’s messages.",
    "growth": "We built Unlxck to help your coaches take on more fighters without losing track of who needs support.",
    "federation": "Would it help your coaches to track the squad’s progress between camps without chasing updates from each club?",
    "national": "Before national camp, how do you find out who’s missed training back at their club?",
    "regional": "Would it help to know who needs extra work before squad training without calling each club?",
    "educator": "How do you teach coaches to adjust the next day’s training after a hard sparring session?",
    "agency": "Would it help to see which fighters need support during camp without chasing updates across your roster?",
    "university": "How do your coaches spot who’s falling behind when students train away from campus?",
    "online": "Unlxck helps you coach more remote athletes without spending your evenings chasing training updates.",
    "hybrid": "Unlxck helps you plan each session around what your fighters did on their own, without chasing updates.",
    "facility": "Unlxck helps you tailor one S&C programme to each fighter without writing a new plan from scratch every time.",
    "team": "Unlxck helps you manage several fight camps at once without losing track of who needs extra attention.",
    "Boxing": "We built Unlxck to help you take on more boxers without losing track of each fighter’s progress in camp.",
    "MMA": "Unlxck helps you balance striking, grappling and S&C without chasing each fighter for a rundown of their week.",
    "striking": "We built Unlxck to help you coach more fighters without losing track of how each one’s recovering between sessions.",
    "amateur": "Unlxck helps you see who’s trained between club nights without chasing everyone individually.",
    "general": "We built Unlxck to help you manage more fighters without the extra admin of chasing training updates and managing programmes.",
}


PROGRAMME = re.compile(r"\b(?:pathway (?:lead|coach|manager)|(?:performance |talent )?program(?:me)? (?:manager|lead|director))\b", re.I)


def programme_role(bio):
    """A first-party role is a research lead, never proof of a budget or trial authority."""
    for line in re.split(r"[\n|•]", bio or ""):
        if re.search(r"former|previous|vacancy|hiring|looking for|wanted|apply|thanks|trained by|my coach", line, re.I):
            continue
        if re.match(r"^(?:(?:gb boxing|national (?:team|squad)|team gb) (?:head )?coach)\b", line.strip(), re.I):
            return "national"
        if PROGRAMME.search(line) and re.search(r"pathway|performance|talent", line, re.I):
            return "regional"
    return None


# A free trial may precede a paid subscription. Never infer payment from a trial alone.
PRICE = re.compile(r"(?:[$£€]|\b(?:USD|GBP|EUR|AUD|CAD|NZD)\s*)\s*[1-9]\d*(?:[.,]\d+)?", re.I)
TRIAL = re.compile(r"\bfree(?:[ -]+\d+[ -]+days?)?[ -]+trial\b|\bfree (?:for )?\d+ days?\b", re.I)


def paid_offer(quote):
    if re.search(r"\b(?:free forever|always free|now free|no charge|no cost|was [£$€]|worth [£$€])", quote, re.I):
        return False
    if re.search(r"\bfree\b", quote, re.I):
        return bool(TRIAL.search(quote) and PRICE.search(quote))
    if re.search(r"[£$€]\s*0(?:\.00)?\b", quote) and not PRICE.search(quote):
        return False
    return bool(PRICE.search(quote) or re.search(r"\b(?:paid|subscription|packages?|per month)\b", quote, re.I))


def paid_worldwide(evidence):
    return any(e["supports"] == "paid" and paid_offer(e["quote"]) for e in evidence) and any(
        e["supports"] == "remote" and re.search(r"\b(worldwide|globally|anywhere in the world)\b", e["quote"], re.I)
        and not re.search(r"\b(not|never|no longer)\b", e["quote"], re.I) for e in evidence)


def coach_status(fit):
    return "To Contact" if fit["score"] >= 30 else "Review"


def assess(answer, evidence):
    role = answer["role"]
    signals, count = set(), 0
    for e in evidence:
        key, quote = e["supports"], e["quote"]
        if key in ("role", "combat", "paid") and re.search(
                r"\b(?:coach(?:es|ing)?|train(?:s|ing)?|programmes?|programs?|strength (?:and|&) conditioning)\s+(?:for\s+)?(?:competitive\s+|adult\s+|pro\s+)*(?:fighters|boxers|combat sports athletes)\b|\b(?:combat sports|mma|boxing|muay thai|kickboxing) (?:strength (?:and|&) conditioning|s&c|fight camp)\b",
                quote, re.I) and not re.search(r"\b(?:not|never|former|previously|no longer|kids|junior|youth)\b", quote, re.I):
            signals.add("fighter_coaching")
        if key == "roster" and (match := COUNT.search(quote)) and not re.search(
                r"career|over the years|former|to date|histor|previous|since|helped|coached|trained|youth|junior", quote, re.I):
            count = max(count, int(match[1]))
        if key in ("paid", "software", "tracking", "elite", "authority", "role") and re.search(
                r"\b(?:never|not|no longer|without|unpaid)\b", quote, re.I):
            continue
        if key == "role" and re.search(r"\b(?:owner|founder|head coach|director|ceo)\b", quote, re.I) and not re.search(
                r"\b(?:former|assistant to|works? (?:with|for)|previous)\b", quote, re.I):
            signals.add("authority")
        if key == "paid":
            if paid_offer(quote):
                signals.add("paid")
            continue
        if key in SIGNALS and re.search(SIGNALS[key], quote, re.I):
            signals.add(key)
    if role in PARTNER_ROLES:
        for e in evidence:
            if e["supports"] not in ("role", "combat"):
                continue
            if re.search(r"\b(?:preparing|leading|coaching|training)\b.*\b(?:championships?|national (?:team|squad))\b",
                         e["quote"], re.I):
                signals.add("circuit")
    if count >= 10:
        signals.add("roster")
    if "limited" in signals:
        signals.add("growth")
    if signals & {"software", "pdf"}:
        signals.add("tracking")
    partner = role in PARTNER_ROLES
    scores = {lane: sum(points for key, points in weights.items() if key in signals)
              for lane, weights in (("customer", CUSTOMER), ("partner", PARTNER))}
    lane = "partner" if partner else "customer"
    scores["customer"] = min(100, scores["customer"])
    score = scores[lane]
    missing = []
    # Scores order the queue. A supported role and sport are enough to review.
    if not any(e["supports"] == "role" for e in evidence):
        missing.append("role")
    if not any(COMBAT.search(e["quote"]) for e in evidence if e["supports"] in ("role", "combat", "adult_team", "elite")):
        missing.append("combat proof")
    institutional = role in ("national", "federation") and any(
        e["supports"] == "role" and re.search(PARTNER_ROLES[role], e["quote"], re.I)
        and not re.search(r"\b(former|retired|previous)\b", e["quote"], re.I) for e in evidence)
    tier = "research" if missing else "priority" if institutional or score >= 70 else "qualified"
    sport = answer["sport"]
    intent = next((k for k in ("limited", "software", "pdf", "growth") if k in signals), None)
    route = intent or (role if partner else None)
    if not route:
        if count >= 25:
            route = "large"
        elif "remote" in signals:
            route = "hybrid" if any(e["supports"] == "remote" and re.search(
                r"hybrid|in[ -]person|face[ -]to[ -]face", e["quote"], re.I) for e in evidence) else "online"
        elif "facility" in signals or "team" in signals:
            route = "facility" if "facility" in signals else "team"
        elif answer["level"] == "amateur":
            route = "amateur"
        else:
            route = {"Boxing": "Boxing", "MMA": "MMA", "Muay Thai": "striking", "Kickboxing": "striking"}.get(sport, "general")
    handle = answer["handle"].strip().lstrip("@").lower()
    variant = "AB"[hashlib.sha256(handle.encode()).digest()[0] % 2]
    return {"adult_team": "evidenced" if "adult_team" in signals else "unknown",
            "scores": scores, "intent": intent, "authority": "evidenced" if signals & {"pilot", "authority"} else "unknown",
            "cta": None if partner else variant, "lane": lane, "score": score, "tier": tier, "route": route,
            "signals": sorted(signals), "roster": count or None, "gaps": missing}


PARTNER_INTENT = {
    "limited": "When spaces fill up, how do your coaches make sure each fighter still gets individual attention?",
    "software": "What can your coaches see in your current software about how fighters train between camps?",
    "pdf": "Would it help your coaches to see who’s followed the PDF plan without messaging each athlete?",
    "growth": "As the squad grows, would it help your coaches to see who needs a follow-up without another round of calls?",
}


def draft(fit):
    message = MESSAGES[fit["route"]]
    if fit["lane"] == "partner":
        message = PARTNER_INTENT.get(fit["route"], message)
        return f"Hi, {message[0].lower() + message[1:]}"
    return f"Hey coach, {message}\n\n{CTA[fit['cta']]}"
