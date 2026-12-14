"""Score verified evidence only. No model-generated numbers or DM copy."""
import re

CUSTOMER = dict(paid=20, roster=20, remote=15, authority=15, tracking=10, growth=10, elite=10)
PARTNER = dict(network=25, pilot=25, development=20, circuit=15, partnerships=10, contact=5)
PARTNER_ROLES = {
    "federation": r"federation|performance director|director of performance|governing body",
    "national": r"national (team|coach|squad)|team (england|gb|usa)",
    "regional": r"regional|pathway|county squad",
    "educator": r"coach(es|ing)? (education|development|mentor|educator)|mentor(ing)? coaches",
    "agency": r"fighter manage|athlete manage|sports agency|fight management|fighter agent",
    "university": r"university|college|varsity",
}
# Require the supporting quote itself to contain a relevant signal.
SIGNALS = {
    "paid": r"£|€|\$|pricing|subscription|\bpaid\b|packages?|per month|/month",
    "remote": r"online|remote|hybrid|virtual",
    "authority": r"owner|founder|head coach|director|ceo|principal",
    "tracking": r"check[ -]?ins?|tracking|monitoring|coachlogik|trainheroic|truecoach|trainerize|teambuildr|kahunas",
    "growth": r"expanding|hiring|recruiting coaches|growing our team|seeking software",
    "elite": r"professional|\bpro\b|elite|olympic|ufc|national team",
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
COMBAT = re.compile(r"\b(boxing|boxer[s]?|mma|bjj|muay thai|kickboxing|jiu[ -]?jitsu|grappl\w*|wrestl\w*|fighters?|combat sports?|fight team)\b|🥊", re.I)
COUNT = re.compile(r"(?<![\d.,-])(\d{1,4})\+?\s+(?:active |competitive |adult |pro |senior )*(?:fighters|competitors|boxers|grapplers|wrestlers)\b", re.I)

MESSAGES = {
    "limited": "If coaching spaces are tight, would it help to see who needs a follow-up without opening every chat?",
    "software": "Unlxck puts sparring reports, fight weight and recovery alongside your programmes. Worth comparing with your current setup?",
    "pdf": "Once you send the PDF, how do you see which sessions your fighters complete? I can show you a sample week in Unlxck.",
    "large": "Unlxck brings all your fighters’ check-ins together so you can see who needs a follow-up. Want to see what that looks like across a full squad?",
    "growth": "As your team grows, how are you keeping up with individual programmes and check-ins?",
    "federation": "How do your coaches follow athletes’ preparation once they return to their clubs? I can show you how one squad could use Unlxck.",
    "national": "Between national camps, how do you keep track of what each fighter is doing back at their club?",
    "regional": "Would it help your regional coaches to see what athletes have logged across clubs before the next squad session?",
    "educator": "Could your coaches use a practical example of turning a programme into weekly sessions and reviewing athlete feedback?",
    "agency": "Who looks after preparation across your roster? I’d like to show one of your coaches how Unlxck brings camp updates together.",
    "university": "How do your competitors follow their programmes over the holidays? I can show you a sample week in Unlxck.",
    "online": "Unlxck brings programmes and check-ins together so you can see which remote athletes need a reply first. Want a quick look?",
    "hybrid": "Unlxck lets you see what athletes logged between in-person sessions. Want to see how that works with one programme?",
    "facility": "Would it help to reuse one training block across several fighters and adjust each copy individually?",
    "team": "Unlxck brings upcoming fights and reported recovery concerns into one team view. Want to see a sample squad?",
    "Boxing": "Would it help to see sparring reports, recovery and fight weight together before your next session?",
    "MMA": "How do you keep track of what each fighter does across striking, grappling and S&C between sessions?",
    "striking": "Would it help to see how your fighters are recovering alongside their conditioning and weight logs during camp?",
    "grappling": "How do you keep track of the strength work your competitors fit around mat sessions?",
    "amateur": "Would your senior squad find it useful to follow your existing programme on their phones and log sessions between club nights?",
    "general": "Unlxck shows what your fighters logged and who needs a follow-up. Worth a quick look?",
}


def assess(answer, evidence):
    role = answer["role"]
    signals, count = set(), 0
    for e in evidence:
        key, quote = e["supports"], e["quote"]
        if key == "roster" and (match := COUNT.search(quote)) and not re.search(
                r"career|over the years|former|to date|histor|previous|since|helped|coached|trained|youth|junior", quote, re.I):
            count = max(count, int(match[1]))
        if key == "paid" and re.search(r"\b(free|unpaid)\b", quote, re.I):
            continue
        if key in SIGNALS and re.search(SIGNALS[key], quote, re.I):
            signals.add(key)
    if count >= 10:
        signals.add("roster")
    if "limited" in signals:
        signals.add("growth")
    if signals & {"software", "pdf"}:
        signals.add("tracking")
    partner = role in PARTNER_ROLES
    weights = PARTNER if partner else CUSTOMER
    score = sum(points for key, points in weights.items() if key in signals)
    missing = []
    roles = " ".join(e["quote"] for e in evidence if e["supports"] == "role")
    if not any(COMBAT.search(e["quote"]) for e in evidence if e["supports"] in ("role", "combat", "adult_team")):
        missing.append("combat proof")
    if partner:
        if not re.search(PARTNER_ROLES[role], roles, re.I):
            missing.append("partner role")
        if not {"network", "pilot"} & signals:
            missing.append("network or authority")
    else:
        if "adult_team" not in signals:
            missing.append("adult competitors")
        if count and count < 5:
            missing.append("small roster")
        if count < 10 and "paid" not in signals:
            missing.append("commercial offer or 10+ competitors")
    if score < 60:
        missing.append("score below 60")
    tier = "exclude" if score < 40 else "research" if missing else "priority" if score >= 80 else "qualified"
    sport = answer["sport"]
    route = next((k for k in ("limited", "software", "pdf") if k in signals), None)
    if not route:
        if count >= 25:
            route = "large"
        elif "growth" in signals:
            route = "growth"
        elif partner:
            route = role
        elif "remote" in signals:
            route = "hybrid" if any(e["supports"] == "remote" and re.search(
                r"hybrid|in[ -]person|face[ -]to[ -]face", e["quote"], re.I) for e in evidence) else "online"
        elif "facility" in signals or "team" in signals:
            route = "facility" if "facility" in signals else "team"
        elif answer["level"] == "amateur":
            route = "amateur"
        else:
            route = {"Boxing": "Boxing", "MMA": "MMA", "Muay Thai": "striking", "Kickboxing": "striking",
                     "BJJ": "grappling", "Wrestling": "grappling"}.get(sport, "general")
    return {"lane": "partner" if partner else "customer", "score": score, "tier": tier, "route": route,
            "signals": sorted(signals), "roster": count or None, "gaps": missing}


def draft(fit):
    greeting = "Hi" if fit["lane"] == "partner" else "Hey coach"
    message = MESSAGES[fit["route"]]
    return f"{greeting}, {message if message.startswith('Unlxck') else message[0].lower() + message[1:]}"
