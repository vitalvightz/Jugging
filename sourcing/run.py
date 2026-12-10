"""Daily coach and athlete sourcing. Independent of the sender, follow worker and discovery services.

    python -m sourcing.run run [--write] [--max-gyms N]   # research; Notion only with --write AND dry_run = false
    python -m sourcing.run status                         # month-to-date spend and verdict counts

Flow per location (least recently searched first): OpenStreetMap combat gyms -> gym website pages
(robots.txt respected) -> Instagram handles found on those pages -> optional Instagram Graph API
profile data -> one GPT call per gym that must quote the pages -> code checks every quote, date and
handle -> optional paid web search for one missing item -> Notion, held for human approval.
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
from urllib.parse import urlsplit

from outreach.notion import Notion, sync, text

from . import research
from .llm import BudgetExceeded, Ledger, OpenAI
from .web import InstagramGraph, Web, handle_from_url

HERE = Path(__file__).resolve().parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS prospects(
  handle TEXT PRIMARY KEY, type TEXT, name TEXT, verdict TEXT NOT NULL, missing TEXT, data TEXT,
  source TEXT, dry_run INTEGER NOT NULL, page_id TEXT, checked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gyms(key TEXT PRIMARY KEY, checked_at TEXT NOT NULL, outcome TEXT);
CREATE TABLE IF NOT EXISTS osm(location TEXT PRIMARY KEY, fetched_at TEXT NOT NULL, gyms TEXT NOT NULL);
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

    def __init__(self, notion, config, db, today):
        self.config, self.db, self.today = config, db, today
        self.handles, self.names = {}, set()
        for page in notion.query(config["notion"]["coaches"]):
            p = page["properties"]
            if h := handle_from_url(text(p, "Instagram")):
                self.handles[h] = f"Coaches CRM ({text(p, 'Status') or 'no status'})"
            self.names.add(research.norm(text(p, "Coach / Gym")))
        for page in notion.query(config["notion"]["athletes"]):
            p = page["properties"]
            if h := (sync.outreach_handle(p) or "").lower():
                self.handles.setdefault(h, "athlete CRM")
            self.names.add(research.norm(text(p, "Candidate")))
        self.names.discard("")
        journal = Path(config["paths"]["outreach_journal"])
        if journal.exists():
            for h in read_journal(journal):
                self.handles.setdefault(h, "sender journal")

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
    """Handles from the sender's journal (WAL, mounted read-only). Plain read-only mode can fail without a
    writable -shm file; immutable mode then reads the main file. The sender's own unique index still
    refuses a second first DM, so a slightly stale read can't cause a duplicate message."""
    for mode in ("mode=ro", "mode=ro&immutable=1"):
        try:
            ro = sqlite3.connect(f"file:{path}?{mode}", uri=True)
            rows = ro.execute("SELECT handle FROM sends UNION SELECT substr(key, 8) FROM suppression "
                              "WHERE key LIKE 'handle:%'").fetchall()
            ro.close()
            return {r[0].lower() for r in rows if r[0]}
        except sqlite3.OperationalError:
            continue
    raise RuntimeError(f"cannot read the sender journal {path}")


def rich(value):
    return {"rich_text": [{"text": {"content": (value or "")[:1990]}}]}


def coach_props(config, p, evidence, source, today):
    props = {"Coach / Gym": {"title": [{"text": {"content": p["name"][:200]}}]},
             "Instagram": {"url": f"https://www.instagram.com/{p['handle']}/"},
             "Status": {"select": {"name": config["coach"]["new_status"]}},
             "Draft DM": rich(config["coach"]["draft_dm"]),
             "Notes": rich(research.notes(evidence, source, today))}
    if p["sport"] in config["coach"]["sports"]:
        props["Sport"] = {"select": {"name": p["sport"]}}
    return props


def athlete_props(config, p, evidence, source, today, gym):
    dated = max((e["date"] for e in evidence if e["date"]), default="")
    level = {"professional": "Professional", "amateur": "Amateur"}.get(p["level"], "Unknown")
    return {"Candidate": {"title": [{"text": {"content": p["name"][:200]}}]},
            "Verified Profile URL": {"url": f"https://www.instagram.com/{p['handle']}/"},
            "Stage (AI Fills First)": {"select": {"name": config["athlete"]["new_stage"]}},
            "Personalised DM Angle": rich(f"{p['hook']} ({dated})" if dated else p["hook"]),
            "Sport": {"select": {"name": p["sport"] if p["sport"] in config["athlete"]["sports"] else "Other"}},
            "Experience": {"select": {"name": level}},
            "Source": {"select": {"name": "Gym or promotion"}}, "Source Detail": rich(source),
            "Gym": rich(gym.get("name")), "City": rich(gym.get("city")), "Location": rich(gym.get("country")),
            "Notes": rich(research.notes(evidence, source, today))}


class Sourcer:
    def __init__(self, config, db, notion, llm, web, graph, clock=None, log=print, create=None):
        self.config, self.db, self.notion, self.llm, self.web, self.graph = config, db, notion, llm, web, graph
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.log = log
        self.create = create or (lambda source, props: sync.request("POST", "/pages", {
            "parent": {"type": "data_source_id", "data_source_id": config["notion"][source]},
            "properties": props}))
        self.stats = {"gyms_seen": 0, "gyms_analysed": 0, "pages_fetched": 0, "handles_found": 0,
                      "handles_new": 0, "duplicates_skipped": 0, "web_searches": 0,
                      "osm_errors": 0, "verdicts": {}, "written": {"coach": 0, "athlete": 0}}

    def now_iso(self):
        return self.clock().isoformat(timespec="seconds")

    def done(self, found):
        return all(found[k] >= self.config["targets"][k] for k in found)

    def in_notion(self, kind, handle):
        if kind == "coach":
            pages = self.notion.query(self.config["notion"]["coaches"],
                                      {"property": "Instagram", "url": {"contains": handle}})
            return any(handle_from_url(text(p["properties"], "Instagram")) == handle for p in pages)
        pages = self.notion.query(self.config["notion"]["athletes"],
                                  {"property": "Verified Profile URL", "url": {"contains": handle}})
        return any((sync.outreach_handle(p["properties"]) or "").lower() == handle for p in pages)

    def write(self, kind, p, evidence, source, gym):
        """Create the Notion page, held for approval. Re-checks Notion for the handle first."""
        if self.in_notion(kind, p["handle"]):
            return "exists"
        today = self.clock().date()
        props = coach_props(self.config, p, evidence, source, today) if kind == "coach" \
            else athlete_props(self.config, p, evidence, source, today, gym)
        page = self.create("coaches" if kind == "coach" else "athletes", props)
        self.stats["written"][kind] += 1
        return page["id"]

    def locations(self):
        last = {r["location"]: r["fetched_at"] for r in self.db.execute("SELECT location, fetched_at FROM osm")}
        locs = self.config["osm"]["locations"]
        return sorted(locs, key=lambda loc: (last.get(loc[0], ""), locs.index(loc)))

    def gyms_near(self, name, lat, lon):
        row = self.db.execute("SELECT fetched_at, gyms FROM osm WHERE location=?", (name,)).fetchone()
        age = (self.clock() - datetime.fromisoformat(row["fetched_at"])).days if row else None
        if row and age < self.config["osm"]["cache_days"]:
            gyms = json.loads(row["gyms"])
        else:
            gyms = self.web.osm_gyms(lat, lon)
        self.db.execute("INSERT OR REPLACE INTO osm VALUES (?,?,?)", (name, self.now_iso(), json.dumps(gyms)))
        return gyms

    def analyse_gym(self, gym, country, known, found, live, report):
        key = urlsplit(gym["website"]).netloc.lower().removeprefix("www.") if gym.get("website") else gym["osm"]
        row = self.db.execute("SELECT checked_at FROM gyms WHERE key=?", (key,)).fetchone()
        if row and (self.clock() - datetime.fromisoformat(row["checked_at"])).days < \
                self.config["recheck_insufficient_after_days"]:
            return
        self.stats["gyms_seen"] += 1
        docs = self.web.site(gym["website"]) if gym.get("website") else []
        self.stats["pages_fetched"] += len(docs)
        if gym.get("handle") and not any(gym["handle"] in d["handles"] for d in docs):
            docs.append({"url": f"https://www.openstreetmap.org/{gym['osm']}",
                         "text": f"{gym['name']} [instagram:@{gym['handle']}]", "handles": [gym["handle"]]})
        handles = list(dict.fromkeys(h for d in docs for h in d["handles"]))
        fresh = [h for h in handles if not known.why_skip(h)]
        line = {"gym": gym["name"], "website": gym.get("website"), "city": gym.get("city"), "country": country,
                "pages": len([d for d in docs if "openstreetmap.org" not in d["url"]]),
                "handles": handles, "new": fresh}
        self.stats["handles_found"] += len(handles)
        self.stats["duplicates_skipped"] += len(handles) - len(fresh)
        self.stats["handles_new"] += len(fresh)
        if not fresh:
            outcome = "duplicates only" if handles else ("no Instagram handle on site" if docs else
                                                          "site unreachable, blocked by robots.txt or no website")
            report({**line, "outcome": outcome})
            self.db.execute("INSERT OR REPLACE INTO gyms VALUES (?,?,?)", (key, self.now_iso(), outcome))
            return
        last_posts = {}
        for h in fresh[:8]:
            if prof := self.graph.profile(h):
                docs.append(prof)
                last_posts[h] = prof.get("last_post")
        allowed = set(fresh)
        prompt = (f"Gym from OpenStreetMap: {gym['name']} ({gym.get('city') or ''}, {country}). "
                  f"Instagram handles you may use: {', '.join('@' + h for h in sorted(allowed))}.\n\n"
                  + research.documents(docs))
        result, _ = self.llm.ask(research.INSTRUCTIONS, prompt, "gym_prospects", research.SCHEMA)
        self.stats["gyms_analysed"] += 1
        source = gym.get("website") or f"https://www.openstreetmap.org/{gym['osm']}"
        today = self.clock().date()
        report({**line, "outcome": "analysed", "prospects_returned": len(result["prospects"]),
                "gym_assessment": result.get("gym")})
        for p in result["prospects"]:
            handle = p["instagram_handle"].strip().lstrip("@").lower()
            if handle not in allowed or known.why_skip(handle, p["name"]):
                continue
            decided = research.decide(p, docs, allowed, country, self.config, today, last_posts.get(handle))
            if not decided:
                continue
            verdict, missing, evidence = decided
            if verdict == "insufficient":
                verdict, missing, evidence = self.search_missing(p, handle, missing, evidence, docs, allowed,
                                                                 country, today, last_posts.get(handle))
            kind, p = p["type"], {**p, "handle": handle}
            page_id = None
            if verdict == "qualified" and found[kind] < self.config["targets"][kind]:
                found[kind] += 1
                if live:
                    page_id = self.write(kind, p, evidence, source, {**gym, "country": country})
            self.db.execute("INSERT OR REPLACE INTO prospects VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (handle, kind, p["name"], verdict, json.dumps(missing),
                             json.dumps({"prospect": p, "evidence": evidence, "gym": gym, "country": country}),
                             source, 0 if live else 1, page_id, self.now_iso()))
            known.handles[handle] = f"researched this run ({verdict})"
            k = f"{kind}:{verdict}"
            self.stats["verdicts"][k] = self.stats["verdicts"].get(k, 0) + 1
            report({"handle": handle, "type": kind, "name": p["name"], "verdict": verdict, "missing": missing,
                    "role": p["role"], "sport": p["sport"], "country": country, "source": source,
                    "hook": p.get("hook"), "evidence": evidence, "page_id": page_id})
        self.db.execute("INSERT OR REPLACE INTO gyms VALUES (?,?,?)", (key, self.now_iso(), "analysed"))

    def search_missing(self, p, handle, missing, evidence, docs, allowed, country, today, last_post):
        """Paid web search for one missing item (competitive proof or activity), within its budget share.
        The page it names is fetched here and its quote checked like any other."""
        if not set(missing) <= {"competitive", "activity"} or \
                self.stats["web_searches"] >= self.config["web_searches_per_run"]:
            return "insufficient", missing, evidence
        what = (f"{p['name']} (Instagram @{handle}) coaching fighters who competed" if p["type"] == "coach"
                else f"{p['name']} (Instagram @{handle}) competing in {p['sport']}")
        try:
            found, _ = self.llm.ask("Answer only from web search results.", research.FIND.format(what=what),
                                    "find_page", research.FIND_SCHEMA, web_search=True)
        except BudgetExceeded:
            return "insufficient", missing, evidence
        self.stats["web_searches"] += 1
        page = self.web.page(found["url"]) if found.get("url") else None
        if not page:
            return "insufficient", missing, evidence
        docs = docs + [page]
        extra = {"doc": len(docs), "quote": found.get("quote") or "", "date": found.get("date"),
                 "supports": ["competitive", "activity"]}
        return research.decide({**p, "evidence": p["evidence"] + [extra]}, docs, allowed, country,
                               self.config, today, last_post) or ("insufficient", missing, evidence)

    def promote(self, found, report):
        """Live run: write recent dry-run qualifications without paying for the research again."""
        since = (self.clock() - timedelta(days=self.config["reuse_dry_run_results_days"])).isoformat()
        rows = self.db.execute("SELECT * FROM prospects WHERE verdict='qualified' AND page_id IS NULL "
                               "AND checked_at >= ? ORDER BY checked_at", (since,)).fetchall()
        for row in rows:
            kind = row["type"]
            if found[kind] >= self.config["targets"][kind]:
                continue
            data = json.loads(row["data"])
            page_id = self.write(kind, data["prospect"], data["evidence"], row["source"],
                                 {**data["gym"], "country": data["country"]})
            self.db.execute("UPDATE prospects SET page_id=?, dry_run=0 WHERE handle=?", (page_id, row["handle"]))
            found[kind] += 1
            report({"handle": row["handle"], "type": kind, "verdict": "qualified", "promoted": True,
                    "page_id": page_id})

    def run(self, write, report, max_gyms=None):
        live = write and not self.config.get("dry_run", True)
        started, t0 = self.now_iso(), time.monotonic()
        spent0 = self.llm.ledger.month()
        found = {"coach": 0, "athlete": 0}
        known = Known(self.notion, self.config, self.db, self.clock().date())
        stop = error = None
        try:
            if live:
                self.promote(found, report)
            limit = max_gyms or self.config["max_gyms_per_run"]
            for name, country, lat, lon in self.locations():
                if self.done(found) or self.stats["gyms_seen"] >= limit:
                    break
                try:
                    gyms = self.gyms_near(name, lat, lon)
                except (OSError, ValueError) as exc:  # one location failing never ends the run
                    self.stats["osm_errors"] += 1
                    self.log(f"OpenStreetMap lookup failed for {name}: {exc}")
                    continue
                for gym in gyms:
                    if self.done(found) or self.stats["gyms_seen"] >= limit:
                        break
                    self.analyse_gym(gym, country, known, found, live, report)
        except BudgetExceeded as exc:
            stop = str(exc)
        except BaseException as exc:  # crash, Ctrl-C or docker stop (SIGTERM): recorded in runs, then re-raised
            error = exc
        spent = self.llm.ledger.month() - spent0
        summary = {**self.stats, "qualified": found, "live": live, "stopped_by_budget": stop,
                   "error": repr(error) if error else None,
                   "llm_calls": self.llm.calls, "instagram_graph_calls": self.graph.calls,
                   "spend_usd": round(spent, 6), "month_to_date_usd": round(self.llm.ledger.month(), 4),
                   "cost_per_qualified_usd": round(spent / sum(found.values()), 6) if sum(found.values()) else None,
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
    r.add_argument("--write", action="store_true")
    r.add_argument("--max-gyms", type=int)
    sub.add_parser("status")
    args = parser.parse_args(argv)

    config = load_config()
    data = Path(config["paths"]["data"])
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
    path = data / "reports" / f"run-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.jsonl"
    with open(path, "a", encoding="utf-8") as out:
        def report(row):
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
        Sourcer(config, db, Notion(), OpenAI(config, ledger), Web(config), InstagramGraph()).run(
            args.write, report, args.max_gyms)
    print(f"report: {path}")


if __name__ == "__main__":
    main()
