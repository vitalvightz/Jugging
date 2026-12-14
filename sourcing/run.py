"""Daily coach and athlete sourcing. Independent of the sender, follow worker and discovery services.

    python -m sourcing.run run [--write] [--max-profiles N]  # Notion only with --write AND dry_run = false
    python -m sourcing.run status                            # month-to-date spend and verdict counts

1. Discover: profiles the existing Instagram discovery stored (read-only), bio keyword filter.
2. Check duplicates: both CRMs, the sender journal and past research.
3. Recent posts from Meta's official API where supported (professional accounts), then Luna, in batches,
   quotes the bio and captions; code checks every quote and decides the verdict.
4. Qualified prospects go to the right Notion CRM, with score-based routing for coaches.
"""
import argparse
import fcntl
import json
import resource
import signal
import sqlite3
import sys
import time
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from itertools import islice

from outreach.notion import Notion, sync, text

from . import research
from .campaign import contact_keys, identities, import_review, recover_contacts, research_coach, run_campaign
from .distribution import assess, draft, coach_status
from .instagram import Graph, candidates, handle_from_url, read_only
from .llm import BudgetExceeded, Incomplete, Ledger, OpenAI

HERE = Path(__file__).resolve().parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS prospects(
  handle TEXT PRIMARY KEY, type TEXT, name TEXT, verdict TEXT NOT NULL, missing TEXT, data TEXT,
  source TEXT, dry_run INTEGER NOT NULL, page_id TEXT, checked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS campaign_checked(
  name TEXT, url TEXT, live INTEGER, checked TEXT, PRIMARY KEY(name,url,live));
CREATE TABLE IF NOT EXISTS campaign_written(identity TEXT PRIMARY KEY, page_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS review_checked(page_id TEXT PRIMARY KEY, checked TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS spend(at TEXT NOT NULL, kind TEXT NOT NULL, usd REAL NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS runs(started TEXT, finished TEXT, dry_run INTEGER, summary TEXT);
"""


def load_config(path=HERE / "config.toml"):
    with open(path, "rb") as handle:
        return tomllib.load(handle)


def connect(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


class Known:
    """Handles and names UNLXCK already has: both CRMs (any status), the sender journal and past research."""

    def __init__(self, notion, config, db, today, exclude_page=""):
        self.config, self.db, self.today = config, db, today
        self.handles, self.names, self.contacts = {}, set(), set()
        for page in notion.query(config["notion"]["coaches"]):
            if exclude_page and page["id"] == exclude_page:
                continue
            p = page["properties"]
            if h := handle_from_url(text(p, "Instagram")):
                self.handles[h] = f"Coaches CRM ({text(p, 'Status') or 'no status'})"
            self.names.add(research.norm(text(p, "Coach / Gym")))
            self.contacts.update(contact_keys(" ".join(
                p.get(field, {}).get(kind) or "" for field, kind in
                (("Business Email", "email"), ("LinkedIn", "url")))))
            self.contacts.update(contact_keys(text(p, "Notes") or ""))
        for page in notion.query(config["notion"]["athletes"]):
            p = page["properties"]
            if h := (sync.outreach_handle(p) or "").lower():
                self.handles.setdefault(h, "athlete CRM")
            self.names.add(research.norm(text(p, "Candidate")))
            self.contacts.update(contact_keys(text(p, "Notes") or ""))
        for handle, name in db.execute("SELECT handle, name FROM prospects WHERE page_id != ?", (exclude_page,)):
            self.handles.setdefault(handle, "previously written")
            self.names.add(research.norm(name))
        for key, in db.execute("SELECT identity FROM campaign_written WHERE page_id != ?", (exclude_page,)):
            if key.startswith("ig:"):
                self.handles[key[3:]] = "campaign"
            elif key.startswith("name:"):
                self.names.add(key[5:])
            else:
                self.contacts.add(key)
        self.names.discard("")
        journal = Path(config["paths"]["outreach_journal"])
        if journal.exists():
            for h in read_journal(journal):
                self.handles.setdefault(h, "sender journal")

    def coach_duplicate(self, handle, name):
        # A first name alone is too weak to link two accounts.
        name = research.norm(name)
        return handle in self.handles or (" " in name and name in self.names)

    def why_skip(self, handle, name=""):
        if handle in self.handles:
            return f"duplicate: {self.handles[handle]}"
        if name and research.norm(name) in self.names:
            return "duplicate: same name in a CRM"
        row = self.db.execute("SELECT verdict, page_id, checked_at FROM prospects WHERE handle=?",
                              (handle,)).fetchone()
        if not row:
            return None
        age = (self.today - date.fromisoformat(row["checked_at"][:10])).days
        c = self.config
        if row["verdict"] == "qualified":
            if row["page_id"]:
                return "already written to Notion"
            if age <= c["reuse_dry_run_results_days"]:
                return "qualified recently (written by the next live run)"
            return None  # stale dry-run result: research again rather than block it forever
        limit = c["recheck_insufficient_after_days"] if row["verdict"] == "insufficient" \
            else c["recheck_disqualified_after_days"]
        return f"{row['verdict']} {age} days ago" if age < limit else None


def read_journal(path):
    """Handles the sender already messaged or suppressed (its journal, mounted read-only). The sender's own
    unique index still refuses a second first DM, so a slightly stale read can't cause a duplicate message."""
    db = read_only(path)
    rows = db.execute("SELECT handle FROM sends UNION SELECT substr(key, 8) FROM suppression "
                      "WHERE key LIKE 'handle:%'").fetchall()
    db.close()
    return {r[0].lower() for r in rows if r[0]}


def rich(value):
    return {"rich_text": [{"text": {"content": (value or "")[:1990]}}]}


def coach_crm_fields(fit, contacts):
    fields = {
        "Lead Type": {"select": {"name": "Distribution Partner" if fit["lane"] == "partner" else "Commercial Customer"}},
        "Commercial Score": {"number": fit["scores"]["customer"]},
        "Distribution Score": {"number": fit["scores"]["partner"]},
    }
    for value, name, kind, channel in (
        (contacts.get("business_email"), "Business Email", "email", "Email"),
        (contacts.get("instagram"), "Instagram", "url", "Instagram"),
        (contacts.get("linkedin"), "LinkedIn", "url", "LinkedIn"),
        (contacts.get("contact_form") or contacts.get("website"), "Website / Contact Form", "url", "Website / Contact Form"),
    ):
        if value:
            fields[name] = {kind: value}
            fields.setdefault("Preferred Contact Channel", {"select": {"name": channel}})
    return fields


def coach_props(config, p, evidence, profile, today):
    fit = assess(p, evidence)
    summary = (f"{fit['lane']} | {fit['score']}/100 {fit['tier']} | DM {fit['route']} | CTA {fit['cta'] or 'n/a'} | "
               f"roster {fit['roster'] or 'unknown'} | {', '.join(fit['signals'])}\n")
    summary += (f"Commercial {fit['scores']['customer']}/100 | Distribution {fit['scores']['partner']}/100"
                f" | Authority {fit['authority']} | Adult squad {fit['adult_team']}\n")
    props = {**coach_crm_fields(fit, {"instagram": f"https://www.instagram.com/{p['handle']}/"}),
             "Coach / Gym": {"title": [{"text": {"content": p["name"][:200]}}]},
             "Status": {"select": {"name": coach_status(fit)}},
             "Draft DM": rich(draft(fit)),
             "Personalised DM Angle": rich(fit["route"]),
             "Notes": rich(summary + research.notes(evidence, profile, today))}
    if p["sport"] in config["coach"]["sports"]:
        props["Sport"] = {"select": {"name": p["sport"]}}
    return props


def athlete_props(config, p, evidence, profile, today):
    dated = max((e["date"] for e in evidence if e["supports"] == "hook" and e["date"]), default="")
    level = {"professional": "Professional", "amateur": "Amateur"}.get(p["level"], "Unknown")
    return {"Candidate": {"title": [{"text": {"content": p["name"][:200]}}]},
            "Verified Profile URL": {"url": f"https://www.instagram.com/{p['handle']}/"},
            "Stage (AI Fills First)": {"select": {"name": config["athlete"]["new_stage"]}},
            "Personalised DM Angle": rich(f"{p['hook']} ({dated})" if dated else p["hook"]),
            "Sport": {"select": {"name": p["sport"] if p["sport"] in config["athlete"]["notion_sports"] else "Other"}},
            "Experience": {"select": {"name": level}},
            "Source": {"select": {"name": "Existing follower" if profile["connected"] else "Instagram"}},
            "Source Detail": rich(profile["seed_detail"]), "City": rich(p.get("city")),
            "Location": rich(p.get("country_code")),
            "Notes": rich(research.notes(evidence, profile, today))}


class Sourcer:
    def __init__(self, config, db, notion, llm, graph, clock=None, log=print, create=None):
        self.config, self.db, self.notion, self.llm, self.graph = config, db, notion, llm, graph
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.log = log
        self.create = create or (lambda source, props: notion.request("POST", "/pages", {
            "parent": {"type": "data_source_id", "data_source_id": config["notion"][source]},
            "properties": props}))
        self.stats = {"profiles_read": 0, "duplicates_skipped": 0, "analysed": 0, "with_posts": 0, "batches_split": 0,
                      "verdicts": {}, "written": {"coach": 0, "athlete": 0}}

    def now_iso(self):
        return self.clock().isoformat(timespec="seconds")

    def done(self, found):
        return all(found[k] >= self.config["targets"][k] for k in found)

    def in_notion(self, kind, handle):
        """Live re-check just before writing, in case someone added the prospect since the run started."""
        if kind == "coach":
            pages = self.notion.query(self.config["notion"]["coaches"],
                                      {"property": "Instagram", "url": {"contains": handle}})
            return any(handle_from_url(text(p["properties"], "Instagram")) == handle for p in pages)
        pages = self.notion.query(self.config["notion"]["athletes"],
                                  {"property": "Verified Profile URL", "url": {"contains": handle}})
        return any((sync.outreach_handle(p["properties"]) or "").lower() == handle for p in pages)

    def write_web(self, row):
        # Refresh both CRMs before creating a page. No update or send path.
        current = Known(self.notion, self.config, self.db, self.clock().date())
        if (row.get("handle") in current.handles or research.norm(row["name"]) in current.names
                or identities(row) & current.contacts):
            return None
        fit = row["fit"]
        qualified = row["verdict"] == "qualified"
        scores = fit.get("scores", {}) if fit.get("score") is not None else {}
        lane = fit.get("lane") or row.get("lane")
        evidence = row.get("evidence")
        notes = [f"{row.get('queue', row['verdict'])} | {row.get('segment', 'web')} | {lane or 'unknown'}",
                 f"Authority {fit.get('authority', 'unknown')} | Adult squad {fit.get('adult_team', 'unknown')} | Competitive roster {fit.get('roster') or 'unknown'}",
                 row.get("role") or "", row.get("organisation") or "", row["url"]]
        if scores:
            notes.insert(1, f"Commercial {scores['customer']}/100 | Distribution {scores['partner']}/100")
        if qualified:
            notes.append(f"CTA {fit['cta'] or 'n/a'} | {', '.join(fit['signals'])}")
        if row.get("missing"):
            notes.append("Research needed: " + ", ".join(row["missing"]))
        notes.extend(f"{k}: {v}" for k, v in row["contacts"].items())
        if isinstance(evidence, list):
            notes.extend(dict.fromkeys(f"{e['date']} {e['url']}" for e in evidence if e.get("historical")))
            notes.extend(f"{e['supports']}: {e['quote'][:140]}" for e in evidence)
        if row.get("discovery_url"):
            notes.append(row["discovery_url"])
        fields = coach_crm_fields({"lane": lane, "scores": {k: scores.get(k) for k in ("customer", "partner")}},
                                  row["contacts"])
        if lane not in ("customer", "partner"):
            del fields["Lead Type"]
        props = {**fields,
                 "Coach / Gym": {"title": [{"text": {"content": row["name"][:200]}}]},
                 "Status": {"select": {"name": coach_status(fit) if qualified else "Review"}},
                 "Notes": rich("\n".join(notes))}
        if qualified:
            props["Personalised DM Angle"] = rich(fit["route"])
            props["Draft DM"] = rich(row["draft"])
        if row.get("sport") in self.config["coach"]["sports"]:
            props["Sport"] = {"select": {"name": row["sport"]}}
        return self.create("coaches", props)["id"]

    def review_inputs(self, reports, checked, cutoff):
        if reports:
            seen = set()
            for path in reports:
                with path.open(encoding="utf-8") as stream:
                    for line in stream:
                        row = json.loads(line)
                        verdict = row["verdict"]
                        if (row.get("type") == "coach" and verdict == "qualified"
                                or "type" not in row and verdict in ("qualified", "research", "insufficient")):
                            name, handle = row.get("name") or "", row.get("handle")
                            key = handle or research.norm(name)
                            if key and key not in seen:
                                seen.add(key)
                                contacts = dict(row.get("contacts") or {})
                                if handle:
                                    contacts.setdefault("instagram", f"https://www.instagram.com/{handle}/")
                                yield None, name, handle, row.get("sport") or "", contacts
            return
        status_filter = {"property": "Status", "select": {"equals": "Review"}}
        pages = self.notion.query(self.config["notion"]["coaches"], status_filter)
        for page in sorted(pages, key=lambda p: checked.get(p["id"], "")):
            props = page["properties"]
            if text(props, "Status") != "Review" or checked.get(page["id"], "") > cutoff:
                continue
            name = text(props, "Coach / Gym") or ""
            instagram = text(props, "Instagram")
            handle = handle_from_url(instagram)
            if name.strip() or handle:
                contacts = {key: value for key, value in (
                    ("instagram", instagram if handle else None),
                    ("business_email", props.get("Business Email", {}).get("email")),
                    ("linkedin", text(props, "LinkedIn")),
                ) if value}
                yield page, name, handle, text(props, "Sport") or "", contacts

    def review(self, limit, write, report, reports=()):
        """Research existing Review rows, or preview saved reports."""
        live = write and not reports and not self.config.get("dry_run", True)
        today = self.clock().date()
        checked = dict(self.db.execute("SELECT page_id, checked FROM review_checked")) if live else {}
        cutoff = (today - timedelta(days=7)).isoformat()
        ledger = self.llm.ledger
        before, monthly_cap = ledger.month(), ledger.cap
        ledger.cap = min(monthly_cap, before + self.config.get("campaign_cap_usd", 0.75))
        summary = dict(live=live, reviewed=0, updated=0, promoted=0, stopped_by_budget=False)
        try:
            for page, name, handle, sport, contacts in islice(self.review_inputs(reports, checked, cutoff), limit):
                row = research_coach(self.llm, name, handle, sport, contacts, today)
                result = row or {"missing": ["No matching source confirmed the coach's role"]}
                status = "Review"
                if row and row["verdict"] == "qualified":
                    status = coach_status(row["fit"])
                if live and row:
                    applied = self.update_review(page, row, status)
                    summary["updated"] += applied
                    summary["promoted"] += applied and status == "To Contact"
                    result["updated"] = applied
                if live:
                    self.db.execute("INSERT OR REPLACE INTO review_checked VALUES (?,?)",
                                    (page["id"], today.isoformat()))
                summary["reviewed"] += 1
                report(dict(result, page_id=page["id"] if page else None, name=name, coach_status=status))
        except BudgetExceeded:
            summary["stopped_by_budget"] = True
        finally:
            ledger.cap = monthly_cap
        summary["spend_usd"] = round(ledger.month() - before, 6)
        return summary

    def update_review(self, page, row, status):
        page_id = page["id"]
        current = self.notion.get(page_id)
        props = current["properties"]
        if (current.get("archived") or current.get("in_trash")
                or text(props, "Status") != "Review"
                or current.get("last_edited_time") != page.get("last_edited_time")):
            return False
        known = Known(self.notion, self.config, self.db, self.clock().date(), exclude_page=page_id)
        if (row.get("handle") in known.handles or research.norm(row["name"]) in known.names
                or identities(row) & known.contacts):
            return False
        fields = coach_crm_fields(row["fit"], row["contacts"])
        # Keep existing contact details and channel preferences.
        for field in ("Instagram", "Business Email", "LinkedIn", "Preferred Contact Channel"):
            if field == "Business Email":
                existing = props.get(field, {}).get("email")
            else:
                existing = text(props, field)
            if existing:
                fields.pop(field, None)
        notes = [
            f"Review research {self.clock().date()} | {row['url']}",
            *[f"{e['supports']}: {e['quote'][:140]}" for e in row["evidence"]],
        ]
        if row["missing"]:
            notes.append("Research needed: " + ", ".join(row["missing"]))
        previous = text(props, "Notes") or ""
        content = "\n".join(notes) + ("\n\n" + previous if previous else "")
        fields["Notes"] = {"rich_text": [rich(content[i:i + 1990])["rich_text"][0]
                                         for i in range(0, len(content), 1990)]}
        if row["verdict"] == "qualified":
            fields["Status"] = {"select": {"name": status}}
            if not text(props, "Draft DM"):
                fields["Draft DM"] = rich(row["draft"])
                fields["Personalised DM Angle"] = rich(row["fit"]["route"])
        self.notion.patch(page_id, fields)
        return True

    def write(self, kind, p, evidence, profile):
        if kind == "coach" and self.db.execute(
                "SELECT 1 FROM campaign_written WHERE identity IN (?, ?)",
                ("name:" + research.norm(p["name"]), "ig:" + p["handle"])).fetchone():
            return None
        if self.in_notion(kind, p["handle"]):
            return None
        today = self.clock().date()
        props = coach_props(self.config, p, evidence, profile, today) if kind == "coach" \
            else athlete_props(self.config, p, evidence, profile, today)
        page = self.create("coaches" if kind == "coach" else "athletes", props)
        self.stats["written"][kind] += 1
        return page["id"]

    def analyse(self, batch, known, found, live, report):
        for profile in batch:
            if profile.setdefault("graph_checked", False):
                continue  # already asked Meta (this is half of a split batch)
            profile["graph_checked"] = True
            if (info := self.graph.profile(profile["handle"])) is not None:
                profile["posts"] = info["posts"]
                profile["followers"] = info["followers"] if info["followers"] is not None else profile["followers"]
                profile["name"] = info["name"]
                self.stats["with_posts"] += 1
        try:
            result = self.llm.ask(research.INSTRUCTIONS, research.prompt(batch), "profiles", research.SCHEMA)
        except Incomplete:  # answer too long: split the batch; a single profile that still fails is skipped
            self.stats["batches_split"] += 1
            if len(batch) > 1:
                half = len(batch) // 2
                self.analyse(batch[:half], known, found, live, report)
                self.analyse(batch[half:], known, found, live, report)
            return
        answers = {a["handle"].strip().lstrip("@").lower(): a for a in result["profiles"]}
        today = self.clock().date()
        reviewed = []
        for profile in batch:
            self.stats["analysed"] += 1
            a = answers.get(profile["handle"])
            if a is None:  # Luna skipped it: nothing invented, try again on a later run
                continue
            a = research.route_coach(a, profile)
            verdict, missing, evidence = research.decide(a, profile, self.config, today)
            kind = a["type"] if a["type"] in ("coach", "athlete") else "neither"
            fit = assess({**a, "handle": profile["handle"]}, evidence) if kind == "coach" else None
            reviewed.append(((fit["tier"] == "priority", bool(fit["intent"]), fit["score"]) if fit else (False, False, 0), profile, a, kind, verdict, missing, evidence, fit))
        # Allocate the last available coach slots to the strongest leads in this batch.
        for _, profile, a, kind, verdict, missing, evidence, fit in sorted(reviewed, key=lambda row: row[0], reverse=True):
            p = {**a, "handle": profile["handle"], "name": a.get("name") or profile.get("name") or profile["handle"]}
            if kind == "coach" and known.coach_duplicate(p["handle"], p["name"]):
                self.stats["duplicates_skipped"] += 1
                continue
            page_id = None
            if verdict == "qualified" and found[kind] < self.config["targets"][kind]:
                found[kind] += 1
                if kind == "coach":
                    known.names.add(research.norm(p["name"]))
                if live:
                    page_id = self.write(kind, p, evidence, profile)
            self.db.execute("INSERT OR REPLACE INTO prospects VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (profile["handle"], kind, p["name"], verdict, json.dumps(missing),
                             json.dumps({"prospect": p, "evidence": evidence, "profile": profile}),
                             profile["seed_detail"], 0 if live else 1, page_id, self.now_iso()))
            known.handles[profile["handle"]] = f"researched this run ({verdict})"
            k = f"{kind}:{verdict}"
            self.stats["verdicts"][k] = self.stats["verdicts"].get(k, 0) + 1
            report({"coach_status": coach_status(fit) if fit and verdict == "qualified" else None,
                    "fit": fit, "draft": draft(fit) if fit and verdict == "qualified" else None,
                    "handle": profile["handle"], "type": kind, "name": p["name"], "verdict": verdict,
                    "missing": missing, "role": a["role"], "sport": a["sport"], "level": a["level"],
                    "country": a.get("country_code"), "followers": profile["followers"],
                    "source": profile["seed_detail"], "bio": profile["bio"],
                    "posts_checked": len(profile["posts"]) if profile.get("posts") is not None else None,
                    "hook": a.get("hook"), "evidence": evidence, "page_id": page_id})

    def promote(self, found, report, known):
        """Live run: write recent dry-run qualifications without paying for the research again."""
        since = (self.clock() - timedelta(days=self.config["reuse_dry_run_results_days"])).isoformat()
        rows = self.db.execute("SELECT * FROM prospects WHERE verdict='qualified' AND page_id IS NULL "
                               "AND checked_at >= ? ORDER BY checked_at", (since,)).fetchall()
        for row in rows:
            kind = row["type"]
            if found[kind] >= self.config["targets"][kind]:
                continue
            if kind == "coach" and known.coach_duplicate(row["handle"], row["name"]):
                continue
            data = json.loads(row["data"])
            data["prospect"] = research.route_coach(data["prospect"], data["profile"])
            verdict, missing, evidence = research.decide(data["prospect"], data["profile"], self.config, self.clock().date())
            if verdict != "qualified":
                self.db.execute("UPDATE prospects SET verdict=?, missing=? WHERE handle=?",
                                (verdict, json.dumps(missing), row["handle"]))
                report({"handle": row["handle"], "type": kind, "verdict": verdict, "missing": missing})
                continue
            page_id = self.write(kind, data["prospect"], evidence, data["profile"])
            self.db.execute("UPDATE prospects SET page_id=?, dry_run=0 WHERE handle=?", (page_id, row["handle"]))
            if page_id:
                known.names.add(research.norm(row["name"]))
                known.handles[row["handle"]] = "promoted"
            found[kind] += 1
            report({"handle": row["handle"], "type": kind, "verdict": "qualified", "promoted": True,
                    "page_id": page_id})

    def run(self, write, report, max_profiles=None):
        live = write and not self.config.get("dry_run", True)
        started, t0 = self.now_iso(), time.monotonic()
        spent0 = self.llm.ledger.month()
        found = {"coach": 0, "athlete": 0}
        stop = error = None
        try:
            known = Known(self.notion, self.config, self.db, self.clock().date())
            if live:
                self.promote(found, report, known)
            limit = max_profiles or self.config["max_profiles_per_run"]
            batch = []
            written_ids = {row[0] for row in self.db.execute(
                "SELECT CAST(json_extract(data, '$.profile.user_id') AS TEXT) FROM prospects WHERE page_id IS NOT NULL")}
            self.stats["graph_enabled"] = self.graph.enabled
            for profile in candidates(self.config["paths"]["discovery_db"], self.config["bio_keywords"],
                                      self.config["coach_bio_words"], self.config["prefer_under_followers"],
                                      self.config["athlete_fight_words"]):
                if self.done(found) or self.stats["profiles_read"] >= limit:
                    break
                if not profile["coach_like"] and self.config["targets"]["athlete"] == 0:
                    continue
                if profile["coach_like"] and found["coach"] >= self.config["targets"]["coach"]:
                    continue  # coach target met: spend the rest on athletes
                if profile["user_id"] in written_ids or known.why_skip(profile["handle"]):
                    self.stats["duplicates_skipped"] += 1
                    continue
                self.stats["profiles_read"] += 1
                batch.append(profile)
                if len(batch) == self.config["batch_size"]:
                    self.analyse(batch, known, found, live, report)
                    batch = []
            if batch and not self.done(found):
                self.analyse(batch, known, found, live, report)
        except BudgetExceeded as exc:
            stop = str(exc)
        except BaseException as exc:  # crash, Ctrl-C or docker stop (SIGTERM): recorded in runs, then re-raised
            error = exc
        spent = self.llm.ledger.month() - spent0
        n = sum(found.values())
        summary = {**self.stats, "qualified": found, "live": live, "stopped_by_budget": stop,
                   "error": repr(error) if error else None,
                   "llm_calls": self.llm.calls, "instagram_graph_calls": self.graph.calls,
                   "spend_usd": round(spent, 6), "month_to_date_usd": round(self.llm.ledger.month(), 4),
                   "cost_per_qualified_usd": round(spent / n, 6) if n else None,
                   "seconds": round(time.monotonic() - t0, 1),
                   "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)}
        self.db.execute("INSERT INTO runs VALUES (?,?,?,?)",
                        (started, self.now_iso(), 0 if live else 1, json.dumps(summary)))
        self.log(json.dumps(summary, indent=2))
        if error:
            raise error
        return summary


def main(argv=None):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # docker stop: finish the runs row, then exit
    parser = argparse.ArgumentParser(prog="python -m sourcing.run")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--coaches-only", action="store_true")
    r.add_argument("--write", action="store_true")
    r.add_argument("--max-profiles", type=int)
    sub.add_parser("status")
    sub.add_parser("replay")
    saved = sub.add_parser("import-review")
    saved.add_argument("--write", action="store_true")
    recover = sub.add_parser("recover-contacts")
    recover.add_argument("--limit", type=int, default=2)
    web = sub.add_parser("web")
    web.add_argument("--report", type=Path)
    web.add_argument("--limit", type=int, default=7)
    web.add_argument("--sport", default="boxing")
    web.add_argument("--market", default="UK")
    campaign = sub.add_parser("campaign")
    campaign.add_argument("--limit", type=int, default=25)
    campaign.add_argument("--write", action="store_true")
    review = sub.add_parser("research-review")
    review.add_argument("--limit", type=int, choices=range(1, 26), default=6)
    review.add_argument("--write", action="store_true")
    review.add_argument("--report", type=Path, action="append", default=[])
    args = parser.parse_args(argv)
    if args.cmd == "research-review" and args.write and args.report:
        review.error("--report is preview only")


    config = load_config()
    if getattr(args, "coaches_only", False):
        config["targets"]["athlete"] = 0
    data = Path(config["paths"]["data"])
    if args.cmd == "replay":
        from .history import replay
        for row in replay(data / "reports", datetime.now(timezone.utc).date()):
            print(json.dumps(row, ensure_ascii=False))
        return
    (data / "reports").mkdir(parents=True, exist_ok=True)
    lock = open(data / "sourcing.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # held until the process exits
    except BlockingIOError:
        sys.exit("another sourcing run is in progress")
    db = connect(data / "sourcing.db")
    ledger = Ledger(db, config)
    if args.cmd == "status":
        print(json.dumps({"month_to_date_usd": round(ledger.month(), 4), "cap_usd": ledger.cap,
                          "verdicts": {f"{r['type']}:{r['verdict']}": r["n"] for r in db.execute(
                              "SELECT type, verdict, COUNT(*) n FROM prospects GROUP BY type, verdict")}},
                         indent=2))
        return
    if args.cmd in ("import-review", "recover-contacts"):
        service = Sourcer(config, db, Notion(), OpenAI(config, ledger), Graph())
        known = Known(service.notion, config, db, service.clock().date())
        if args.cmd == "import-review":
            for row in import_review(service, known, data / "reports", args.write):
                print(json.dumps(row, ensure_ascii=False))
        else:
            path = data / "reports" / f"campaign-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.jsonl"
            with path.open("x") as out:
                for row in recover_contacts(service, known, data / "reports", args.limit):
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"report: {path}")
        return
    if args.cmd == "research-review":
        path = data / "reports" / f"review-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.jsonl"
        service = Sourcer(config, db, Notion(), OpenAI(config, ledger), Graph())
        print(f"report: {path}", flush=True)
        with path.open("x", encoding="utf-8") as out:
            def report_review(row):
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
            print(json.dumps(service.review(args.limit, args.write, report_review, args.report), indent=2))
        return
    if args.cmd == "campaign":
        path = data / "reports" / f"campaign-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.jsonl"
        print(f"report: {path}", flush=True)
        with path.open("x") as out:
            service = Sourcer(config, db, Notion(), OpenAI(config, ledger), Graph())
            known = Known(service.notion, config, db, service.clock().date())
            print(json.dumps(run_campaign(service, known, out, args.limit, args.write), indent=2))
        return
    if args.cmd == "web":
        from .web import discover
        path = data / "reports" / f"web-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.jsonl"
        print(f"report: {path}", flush=True)
        with path.open("x") as out:
            discover(OpenAI(config, ledger), Known(Notion(), config, db, datetime.now(timezone.utc).date()),
                     out, args.report, args.limit, args.sport, args.market)
        return
    path = data / "reports" / f"run-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.jsonl"
    with open(path, "a", encoding="utf-8") as out:
        def report(row):
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
        Sourcer(config, db, Notion(), OpenAI(config, ledger), Graph()).run(args.write, report, args.max_profiles)
    print(f"report: {path}")


if __name__ == "__main__":
    main()
