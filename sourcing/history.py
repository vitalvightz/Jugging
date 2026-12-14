"""Offline replay of previously checked quotes. No network or CRM access."""
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .distribution import SPORTS, assess, draft, outside_focus, paid_offer
from .instagram import handle_from_url
from .research import norm

# Never carry forward roster, age, audience, role, capacity, contact or authority.
REUSABLE = {"paid", "software", "tracking", "remote", "elite"}


def compatible(left, right):
    a, b = norm(left), norm(right)
    if a == b:
        return True
    if b.startswith("coach "):
        a, b = b, a
    return a.startswith("coach ") and len(a.split()) == 2 and b.endswith(" " + a[6:])


def remember(history, row, day):
    handle = handle_from_url(row.get("contacts", {}).get("instagram"))
    if not handle or handle != row.get("handle") or row["verdict"] in ("disqualified", "duplicate"):
        return
    if not isinstance(row.get("evidence"), list):
        return
    for e in row["evidence"]:
        if e["supports"] == "paid" and not paid_offer(e["quote"]):
            continue
        if e["supports"] in REUSABLE and not e.get("historical"):
            history[handle].append((row["name"], day, row["url"], e))


def worldwide(evidence):
    return any(e["supports"] == "remote" and re.search(r"\b(worldwide|globally|anywhere in the world)\b", e["quote"], re.I)
               and not re.search(r"\b(not|never|no longer)\b", e["quote"], re.I) for e in evidence)


def rescore(row, history, day):
    if not isinstance(row.get("evidence"), list) or row["verdict"] == "duplicate":
        return row
    if row.get("sport") not in (*SPORTS, "S&C"):
        return dict(row, verdict="disqualified", missing=["outside campaign sports"], draft=None)
    current = [e for e in row["evidence"] if not e.get("historical")]
    commercial = {"paid", "remote"} <= set(row["fit"].get("signals", []))
    global_offer = commercial and worldwide(current)
    if row["verdict"] == "disqualified" and not (global_offer and row["missing"][:1] == [f"country {row.get('country')}"]):
        return row
    context = " ".join(e["quote"] for e in current if e["supports"] in ("combat", "role", "elite", "adult_team"))
    if outside_focus(context):
        return dict(row, verdict="disqualified", missing=["outside campaign sports"], draft=None)
    evidence = current.copy()
    labels = {e["supports"] for e in current}
    if "paid" in labels:
        offers = [e["quote"] for e in current if e["supports"] == "paid"]
        if not any(paid_offer(q) or re.search(r"\b(free|unpaid|no longer|no charge)\b", q, re.I) for q in offers):
            labels.remove("paid")
    handle = handle_from_url(row.get("contacts", {}).get("instagram"))
    if handle and handle == row.get("handle") and "role" in labels:
        for name, when, url, e in reversed(history.get(handle, [])):
            if not 0 <= (day - when).days <= 30 or not compatible(name, row["name"]):
                continue
            if e["supports"] in labels or url == row["url"]:
                continue
            evidence.append(dict(e, historical=True, url=url, date=when.isoformat()))
            labels.add(e["supports"])
    fit = assess(dict(row, handle=handle or norm(row["name"]), level=row.get("level", "unknown")), evidence)
    # Keep every independent restriction from the original assessment.
    missing = [m for m in row["missing"] if m not in row["fit"].get("gaps", [])]
    roles = " ".join(e["quote"] for e in current if e["supports"] == "role")
    official = re.search(r"secretary general|performance (director|coach)|national (?:team |head )?coach", roles, re.I)
    if official and "performance coach" in official[0].lower() and row["role"] not in ("national", "federation") and not re.search(
            r"national|federation|association|high performance coach", roles, re.I):
        official = None
    if official and not re.search(r"\b(former|retired|previous)\b", roles, re.I) and "combat proof" not in fit["gaps"]:
        row = dict(row, lane="partner", role="federation" if re.search("secretary|director", official[0], re.I) else "national")
        fit = assess(dict(row, handle=handle or norm(row["name"]), level=row.get("level", "unknown")), evidence)
        fit.update(tier="priority", route=row["role"], reason="institutional contact", gaps=[])
    if global_offer:
        missing = [m for m in missing if not m.startswith("country ")]
    if commercial and fit["gaps"] == ["score below 45"]:
        fit.update(tier="qualified", reason="paid online coaching", gaps=[])
    contacts = dict(row.get("contacts", {}))
    email = contacts.get("business_email")
    if email and any(email in e["quote"] and "refund" in e["quote"].lower() for e in current):
        del contacts["business_email"]
    if not contacts and "professional contact" not in missing:
        missing.append("professional contact")
    row = dict(row, contacts=contacts)
    if "authority" in fit.get("signals", []) and re.search(r"owner|founder", roles, re.I) and "combat proof" not in missing + fit["gaps"] and fit["tier"] == "exclude":
        fit["tier"] = "research"
    if "verify national programme role" in missing:
        fit["tier"] = "research"
    missing.extend(fit["gaps"])
    verdict = "qualified" if not missing else "research" if not fit["gaps"] else "insufficient"
    return dict(row, evidence=evidence, fit=fit, missing=missing, verdict=verdict,
                draft=draft(fit) if verdict == "qualified" else None)


def queue(row):
    if row.get("sport_query") in ("BJJ", "Wrestling") and not isinstance(row.get("evidence"), list):
        return "outside_focus"
    if row["verdict"] in ("qualified", "disqualified", "duplicate"):
        return row["verdict"]
    if row["fit"].get("tier") in ("research", "qualified", "priority"):
        return "promising"
    if not isinstance(row.get("evidence"), list) and re.search(
            r"national|director|federation|head coach|trainheroic|coachlogik|paid coaching|performance lead",
            str(row.get("role", "")) + " " + str(row.get("evidence", "")), re.I):
        return "promising"
    return "research"


def reports(directory, day, live=False):
    for path in sorted(Path(directory).glob("campaign-????????-??????.jsonl")):
        when = datetime.strptime(path.name[9:17], "%Y%m%d").date()
        if 0 <= (day - when).days <= 30:
            with path.open() as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if row.get("live", False) == live:
                        yield when, row


def replay(directory, day):
    history = defaultdict(list)
    for when, row in reports(directory, day):
        result = rescore(row, history, when)
        remember(history, row, when)
        yield dict(result, queue=queue(result))
