"""The five outreach campaigns: Notion queue, eligibility, message copy and CRM write.

Eligibility and writes are ported from the Power Automate flows and scripts, reusing the
server sync's helpers. Fields owned by the sync worker are never written here.
"""
import re
from datetime import datetime, timedelta, timezone

from .notion import page_id, sync, text

HANDLE = re.compile(r"^[a-z0-9._]{1,30}$")
STAGE = "Stage (AI Fills First)"


class Skip(Exception):
    """This prospect is not eligible now; log the reason and continue."""


def date(props, name):
    return sync.date_value(props, name)


def london_date(sent_at):
    return sent_at.astimezone(sync.LONDON).date().isoformat()


def notion_minute(sent_at):
    """Notion stores date-times to the minute; write that, so the read-back can match exactly."""
    return sent_at.replace(second=0, microsecond=0)


def valid_handle(handle):
    if not handle or not HANDLE.match(handle):
        raise Skip("invalid or missing Instagram profile URL")
    return handle


def handle_from_url(url):
    """The sync worker's URL normalisation, plus the PAD flows' handle check."""
    return valid_handle(sync.outreach_handle({"Instagram Handle": {"rich_text": []},
                                              "Verified Profile URL": {"url": (url or "").strip()}}))


def profile_handle(props, field):
    return handle_from_url(text(props, field))


def snapshot(props, names):
    """Raw previous values of the fields a write will change, kept for a restore."""
    return {name: props.get(name) for name in names}


class Campaign:
    name = ""
    source = "athletes"
    query = None
    first = False

    def eligible(self, page, now, config):
        """Return (step, handle, message text) or raise Skip."""
        raise NotImplementedError

    def sort_key(self, page):
        return page.get("created_time") or ""

    def can_apply(self, props, step):
        """Notion still matches the state the send was based on."""
        raise NotImplementedError

    def patch(self, step, sent_at):
        raise NotImplementedError

    def applied(self, props, step, sent_at):
        """Notion already shows this exact send (also detects a lost PATCH response)."""
        raise NotImplementedError

    def recorded(self, props, step):
        """Notion shows this step happened at some point (used to reconcile old logs)."""
        raise NotImplementedError


class AthleteFirst(Campaign):
    name, first = "athlete_first", True
    query = {"property": STAGE, "select": {"equals": "Ready to Send"}}

    def eligible(self, page, now, config):
        p = page["properties"]
        if text(p, STAGE) != "Ready to Send" or date(p, "Date Contacted"):
            raise Skip("not Ready to Send")
        dm = text(p, "Draft DM").strip()
        if not dm:
            raise Skip("empty Draft DM")
        return 0, profile_handle(p, "Verified Profile URL"), dm

    def sort_key(self, page):
        score = page["properties"].get("Priority Score", {}).get("number") or 0
        added = datetime.fromisoformat((page.get("created_time") or "1970-01-01T00:00:00Z").replace("Z", "+00:00"))
        return (-score, -added.timestamp())

    def can_apply(self, props, step):
        return text(props, STAGE) == "Ready to Send" and not date(props, "Date Contacted")

    def patch(self, step, sent_at):
        return {STAGE: {"select": {"name": "Contacted"}},
                "Date Contacted": sync.date_patch(london_date(sent_at))}

    def applied(self, props, step, sent_at):
        return text(props, STAGE) != "Ready to Send" and date(props, "Date Contacted") == london_date(sent_at)

    def recorded(self, props, step):
        return bool(date(props, "Date Contacted")) or text(props, STAGE) not in (
            "Ready to Send", "AI Queue", "Needs Research", "")


class AthleteFollowUp(Campaign):
    name = "athlete_cold_followup"
    query = {"property": STAGE, "select": {"equals": "Contacted"}}

    def eligible(self, page, now, config):
        p = page["properties"]
        if text(p, STAGE) != "Contacted" or not date(p, "Date Contacted"):
            raise Skip("not Contacted with a contact date")
        sent = text(p, "Follow-Ups Sent") or "0"
        if sent not in ("0", "1"):
            raise Skip("follow-ups complete or invalid count")
        step = int(sent) + 1
        synced = p.get("Synced Follow-Ups Sent", {}).get("number")
        if (synced is None and step != 1) or (synced is not None and int(synced) != int(sent)):
            raise Skip("synced count disagrees")
        first, second, last = (date(p, n) for n in ("Follow-Up 1 Sent At", "Follow-Up 2 Sent At",
                                                     "Last Follow-Up Sent"))
        if second or (sent == "0" and (first or last)) or (sent == "1" and not (first and last)):
            raise Skip("send history inconsistent")
        timing = text(p, "Follow-Up Timing")
        if "Needs Review" in timing or text(p, "Review Resolution") == "Closed - historical unverified":
            raise Skip("needs review")
        if timing != f"Follow-up {step}: ready":
            raise Skip("not ready")
        if date(p, "First Reply Confirmed At"):
            raise Skip("reply already confirmed")
        due = date(p, "Safe Next Due")
        if not due or sync.parse_stamp(due) > now:
            raise Skip("not due")
        if last and sync.parse_stamp(due) <= sync.parse_stamp(last):
            raise Skip("due date not after last follow-up")
        if step == 2 and not config.get("athlete_followup_2_auto", True):
            raise Skip("follow-up 2 needs a manual check (config)")
        dm = text(p, "Copy Follow-Up").strip()
        if not dm:
            raise Skip("empty Copy Follow-Up")
        return step, profile_handle(p, "Verified Profile URL"), dm

    def sort_key(self, page):
        p = page["properties"]
        return (date(p, "Safe Next Due") or "", -(p.get("Priority Score", {}).get("number") or 0))

    def can_apply(self, props, step):
        return (text(props, STAGE) == "Contacted" and (text(props, "Follow-Ups Sent") or "0") == str(step - 1)
                and not date(props, f"Follow-Up {step} Sent At"))

    def patch(self, step, sent_at):
        stamp = notion_minute(sent_at).astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return {"Follow-Ups Sent": {"select": {"name": str(step)}},
                f"Follow-Up {step} Sent At": sync.date_patch(stamp),
                "Last Follow-Up Sent": sync.date_patch(stamp)}

    def applied(self, props, step, sent_at):
        stamp = self.patch(step, sent_at)["Last Follow-Up Sent"]["date"]["start"]
        return (text(props, "Follow-Ups Sent") == str(step)
                and sync.same_date_value(date(props, f"Follow-Up {step} Sent At"), stamp)
                and sync.same_date_value(date(props, "Last Follow-Up Sent"), stamp))

    def recorded(self, props, step):
        return int(text(props, "Follow-Ups Sent") or "0") >= step or bool(date(props, f"Follow-Up {step} Sent At"))


class AthleteWarm(Campaign):
    """3B signup nudges; same checks as tools/confirm_notion_warm_send.live()."""
    name = "athlete_warm_3b"
    query = {"or": [{"property": STAGE, "select": {"equals": s}} for s in ("Replied", "Accepted")]}

    def eligible(self, page, now, config):
        p = page["properties"]
        stage = text(p, STAGE)
        if stage not in sync.WARM_MESSAGES:
            raise Skip("not a warm stage")
        if sync.warm_review(page):
            raise Skip("historical warm count needs review")
        count, _, error = sync.warm_nudge_progress(p)
        if error:
            raise Skip(error)
        if p["Synced Signup Nudges Sent"].get("number") != count or count not in (0, 1):
            raise Skip("synced count disagrees or nudges complete")
        due, _ = sync.warm_schedule(p, now)
        if not due or sync.parse_stamp(due) > now:
            raise Skip("not due")
        timing = text(p, "Follow-Up Timing")
        if re.search("review|hold", timing, re.I):
            raise Skip("needs review")
        message = sync.WARM_MESSAGES[stage][count]
        if text(p, "Copy Follow-Up").strip() != message:
            raise Skip("Copy Follow-Up is not the approved message")
        return count + 1, profile_handle(p, "Verified Profile URL"), message

    def sort_key(self, page):
        return date(page["properties"], "Safe Next Due") or ""

    def can_apply(self, props, step):
        count, _, error = sync.warm_nudge_progress(props)
        return not error and count == step - 1 and text(props, STAGE) in sync.WARM_MESSAGES

    def patch(self, step, sent_at):
        stamp = notion_minute(sent_at).astimezone(sync.LONDON).isoformat(timespec="seconds")
        patch = {"Signup Nudges Sent": {"select": {"name": str(step)}},
                 "Synced Signup Nudges Sent": {"number": step},
                 "Warm Last Nudge At": sync.date_patch(stamp)}
        if step == 1:
            patch["Signup Nudge 1 At"] = sync.date_patch(stamp)
        return patch

    def applied(self, props, step, sent_at):
        stamp = self.patch(step, sent_at)["Warm Last Nudge At"]["date"]["start"]
        return (text(props, "Signup Nudges Sent") == str(step)
                and sync.same_date_value(date(props, "Warm Last Nudge At"), stamp))

    def recorded(self, props, step):
        return int(text(props, "Signup Nudges Sent") or "0") >= step


class CoachFirst(Campaign):
    name, source, first = "coach_first", "coaches", True
    query = {"property": "Status", "select": {"equals": "To Contact"}}

    def eligible(self, page, now, config):
        p = page["properties"]
        if text(p, "Status") != "To Contact" or date(p, "Last Contacted"):
            raise Skip("not To Contact")
        dm = text(p, "Draft DM").strip()
        if not dm:
            raise Skip("empty Draft DM")
        return 0, profile_handle(p, "Instagram"), dm

    def can_apply(self, props, step):
        return text(props, "Status") == "To Contact" and not date(props, "Last Contacted")

    def patch(self, step, sent_at):
        return {"Status": {"select": {"name": "Contacted"}},
                "Last Contacted": sync.date_patch(london_date(sent_at))}

    def applied(self, props, step, sent_at):
        return text(props, "Status") != "To Contact" and date(props, "Last Contacted") == london_date(sent_at)

    def recorded(self, props, step):
        return bool(date(props, "Last Contacted")) or text(props, "Status") not in ("To Contact", "")


# Vital's Notion formulas (Coaches CRM, supplied 2026-12-09):
#   Follow-Up Due  = Last Contacted + 3 days, while Status = Contacted, Follow-Up Sent unticked
#   Copy Follow-Up = the text below once now() >= that date, otherwise ""
COACH_FOLLOW_UP = ("Hey, just following up on this. We\u2019re keeping the early coach pilot small, "
                   "so wanted to see if you\u2019d be interested in getting involved?")
COACH_FOLLOW_UP_DAYS = 3


class CoachFollowUp(Campaign):
    """One coach follow-up. Recomputes both formulas locally and requires Notion to agree."""
    name, source = "coach_followup", "coaches"
    query = {"and": [{"property": "Status", "select": {"equals": "Contacted"}},
                     {"property": "Follow-Up Sent", "checkbox": {"equals": False}}]}

    def eligible(self, page, now, config):
        if not config.get("coach_formulas_verified"):
            raise Skip("coach follow-up formulas not verified")
        p = page["properties"]
        if text(p, "Status") != "Contacted" or p.get("Follow-Up Sent", {}).get("checkbox"):
            raise Skip("not awaiting a follow-up")
        contacted = date(p, "Last Contacted")
        if not contacted:
            raise Skip("no Last Contacted")
        due = sync.parse_stamp(contacted).date() + timedelta(days=COACH_FOLLOW_UP_DAYS)
        if now.astimezone(sync.LONDON).date() < due:
            raise Skip("not due")
        notion_due = text(p, "Follow-Up Due")
        if not notion_due or notion_due[:10] != due.isoformat():
            raise Skip("Follow-Up Due formula disagrees with Last Contacted + 3 days")
        if text(p, "Copy Follow-Up").strip() != COACH_FOLLOW_UP:
            raise Skip("Copy Follow-Up is not the approved coach follow-up")
        return 1, profile_handle(p, "Instagram"), COACH_FOLLOW_UP

    def can_apply(self, props, step):
        return text(props, "Status") == "Contacted" and not props.get("Follow-Up Sent", {}).get("checkbox")

    def patch(self, step, sent_at):
        return {"Follow-Up Sent": {"checkbox": True}}

    def applied(self, props, step, sent_at):
        return bool(props.get("Follow-Up Sent", {}).get("checkbox"))

    def recorded(self, props, step):
        return bool(props.get("Follow-Up Sent", {}).get("checkbox"))


CAMPAIGNS = {c.name: c for c in (AthleteWarm(), AthleteFollowUp(), CoachFollowUp(), AthleteFirst(), CoachFirst())}

# Terminal stages feed the shared suppression list (declined, closed or already in conversation).
# Review Hold and Duplicate are left out: the sync puts duplicate pages of a live prospect in
# Review Hold, and suppressing that handle would wrongly stop the primary page's follow-ups.
TERMINAL = {
    "athletes": (STAGE, ("Rejected", "Inactive", "Screened Out")),
    "coaches": ("Status", ("Not Interested", "Replied", "Demo Booked", "Pilot Agreed")),
}
HANDLE_FIELD = {"athletes": "Verified Profile URL", "coaches": "Instagram"}

__all__ = ["CAMPAIGNS", "Skip", "TERMINAL", "HANDLE_FIELD", "page_id", "profile_handle", "snapshot"]
