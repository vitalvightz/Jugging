"""Score verified evidence only. No model-generated numbers or DM copy."""
import hashlib
import re

CUSTOMER = dict(paid=20, roster=20, remote=15, authority=15, tracking=10, growth=10, elite=10)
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
    "limited": "Unlxck helps you keep up with more fighters without chasing each check-in.",
    "software": "Unlxck puts sparring reports, fight weight and recovery alongside your programmes.",
    "pdf": "Unlxck lets your fighters log the sessions you send them by PDF.",
    "large": "Unlxck brings all your fighters’ check-ins together so you can see who needs a follow-up.",
    "growth": "Unlxck keeps programmes and check-ins together as your team grows.",
    "federation": "How do your coaches follow athletes’ preparation once they return to their clubs? I can show you how one squad could use Unlxck.",
    "national": "Between national camps, how do you keep track of what each fighter is doing back at their club?",
    "regional": "Would it help your regional coaches to see what athletes have logged across clubs before the next squad session?",
    "educator": "Could your coaches use a practical example of turning a programme into weekly sessions and reviewing athlete feedback?",
    "agency": "Who looks after preparation across your roster? I’d like to show one of your coaches how Unlxck brings camp updates together.",
    "university": "How do your competitors follow their programmes over the holidays? I can show you a sample week in Unlxck.",
    "online": "Unlxck brings programmes and check-ins together so you can see which remote athletes need a reply first.",
    "hybrid": "Unlxck lets you see what athletes logged between in-person sessions.",
    "facility": "Unlxck helps you adapt one training block for multiple fighters.",
    "team": "Unlxck brings upcoming fights and reported recovery concerns into one team view.",
    "Boxing": "Unlxck brings sparring reports, recovery and fight weight together.",
    "MMA": "Unlxck helps you track striking, grappling and S&C sessions in one place.",
    "striking": "Unlxck brings conditioning, recovery and weight logs together during camp.",
    "amateur": "Unlxck lets your senior squad follow your programme and log sessions between club nights.",
    "general": "Unlxck shows what your fighters logged and who needs a follow-up.",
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


def assess(answer, evidence):
    role = answer["role"]
    signals, count = set(), 0
    for e in evidence:
        key, quote = e["supports"], e["quote"]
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
    score = scores[lane]
    missing = []
    roles = " ".join(e["quote"] for e in evidence if e["supports"] == "role")
    if not any(COMBAT.search(e["quote"]) for e in evidence if e["supports"] in ("role", "combat", "adult_team", "elite")):
        missing.append("combat proof")
    if partner:
        if not re.search(PARTNER_ROLES[role], roles, re.I):
            missing.append("partner role")
        if not {"network", "pilot"} & signals:
            missing.append("network or authority")
    else:
        if "adult_team" not in signals and "paid" not in signals and "elite" not in signals:
            missing.append("adult competitors")
        if count and count < 5:
            missing.append("small roster")
        if 0 < count < 10 and "paid" not in signals:
            missing.append("commercial offer or 10+ competitors")
    software_buyer = not partner and {"paid", "software"} <= signals
    institutional = partner and role in ("federation", "national") and re.search(PARTNER_ROLES[role], roles, re.I)
    commercial = not partner and {"paid", "remote"} <= signals
    if score < 45 and not (software_buyer or commercial):
        missing.append("score below 45")
    if not missing:
        tier = "priority" if score >= 70 else "qualified"
    else:
        tier = "research" if score >= 25 or signals & {"software", "paid", "elite"} else "exclude"
    if institutional and missing:
        tier = "priority"
    elif partner and missing and "partner role" not in missing and "combat proof" not in missing:
        tier = "research"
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
    "limited": "How do your coaches keep up with individual check-ins when spaces fill up?",
    "software": "How well does your current software show what athletes do between squad sessions?",
    "pdf": "Once your coaches send out a PDF, how do they see which sessions athletes complete?",
    "growth": "As the programme grows, how are coaches sharing updates across the squad?",
}


def draft(fit):
    message = MESSAGES[fit["route"]]
    if fit["lane"] == "partner":
        message = PARTNER_INTENT.get(fit["route"], message)
        return f"Hi, {message[0].lower() + message[1:]}"
    return f"Hey coach, {message}\n\n{CTA[fit['cta']]}"
