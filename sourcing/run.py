"""Coach sourcing: find, qualify, de-duplicate and add coaches to the Coaches CRM.

    python -m sourcing.run run   [--write]          # daily sourcing; report only unless --write and dry_run=false
    python -m sourcing.run audit [--status S] [--limit N] [--apply]   # re-check coaches already in the CRM
    python -m sourcing.run status

New coaches are created with Status = config.new_status ("Review"), so the live sender (which only
reads "To Contact") never messages them until a person approves them.
"""
import argparse
import itertools
import json
import sqlite3
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from outreach.notion import Notion, sync, text

from . import research
from .llm import BudgetExceeded, OpenAI

HERE = Path(__file__).resolve().parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS candidates(
  handle TEXT PRIMARY KEY, name TEXT, outcome TEXT NOT NULL, reasons TEXT, result TEXT,
  source TEXT, page_id TEXT, checked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS queries(query TEXT PRIMARY KEY, last_run TEXT NOT NULL, found INTEGER);
"""


def load_config(path=HERE / "config.toml"):
    with open(path, "rb") as handle:
        return tomllib.load(handle)


def connect(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def now_iso(now):
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


def coach_handle(props):
    return research.handle_key(sync.outreach_handle({"Instagram Handle": {"rich_text": []},
                                                     "Verified Profile URL": {"url": text(props, "Instagram") or ""}}))


class Known:
    """Every handle UNLXCK already has: both CRMs (any status), the sender's journal, and past research."""

    def __init__(self, notion, config, db, now):
        self.notion, self.config, self.db, self.now = notion, config, db, now
        self.handles, self.names = {}, {}
        for page in notion.query(config["notion"]["coaches"]):
            props = page["properties"]
            handle = coach_handle(props)
            if handle:
                self.handles[handle] = f"Coaches CRM ({text(props, 'Status') or 'no status'})"
            name = (text(props, "Coach / Gym") or "").strip().casefold()
            if name:
                self.names[name] = page["id"]
        for page in notion.query(config["notion"]["athletes"]):
            handle = research.handle_key(sync.outreach_handle(page["properties"]))
            if handle:
                self.handles.setdefault(handle, "athlete CRM")
        journal = Path(config["paths"]["outreach_journal"])
        if journal.exists():
            self._read_journal(journal)

    def _read_journal(self, journal):
        # The journal is mounted read-only and uses WAL. Plain read-only mode can fail without a
        # writable -shm file; immutable mode then reads the main file only. Anything it misses was
        # also written to Notion, and the sender's own unique index refuses a second first DM anyway.
        for query in ("mode=ro", "mode=ro&immutable=1"):
            try:
                ro = sqlite3.connect(f"file:{journal}?{query}", uri=True)
                sends = ro.execute("SELECT handle FROM sends").fetchall()
                suppressed = ro.execute("SELECT key FROM suppression WHERE key LIKE 'handle:%'").fetchall()
                ro.close()
                break
            except sqlite3.OperationalError:
                continue
        else:
            raise RuntimeError(f"cannot read the sender journal {journal}")
        for (handle,) in sends:
            self.handles.setdefault(research.handle_key(handle), "sender journal")
        for (key,) in suppressed:
            self.handles.setdefault(research.handle_key(key[7:]), "sender suppression")

    def why_skip(self, handle, name=""):
        if not research.valid_handle(handle):
            return "invalid handle"
        if handle in self.handles:
            return f"duplicate: {self.handles[handle]}"
        if name and name.strip().casefold() in self.names:
            return "duplicate name already in Coaches CRM"
        row = self.db.execute("SELECT outcome, checked_at FROM candidates WHERE handle=?", (handle,)).fetchone()
        if row:
            if row["outcome"] in ("added", "qualified"):
                return f"already {row['outcome']}"
            age = (self.now - datetime.fromisoformat(row["checked_at"])).days
            if age < self.config["recheck_rejected_after_days"]:
                return f"researched {age} days ago ({row['outcome']})"
        return None

    def add(self, handle, why):
        self.handles[handle] = why


def next_queries(db, config):
    """Every sport x location x template, least recently run first."""
    sports = config["sports"]
    queries = [t.format(sport=s, location=loc) for loc, s, t in
               itertools.product(config["locations"], sports, config["query_templates"])]
    last = {r["query"]: r["last_run"] for r in db.execute("SELECT query, last_run FROM queries")}
    return sorted(queries, key=lambda q: (last.get(q, ""), queries.index(q)))


def create_payload(config, result, source):
    handle = research.handle_key(result["instagram_handle"])
    name = result.get("full_name") or result.get("gym") or handle
    return {
        "Coach / Gym": {"title": [{"text": {"content": name}}]},
        "Instagram": {"url": f"https://www.instagram.com/{handle}/"},
        "Sport": {"select": {"name": result["sport"]}},
        "Status": {"select": {"name": config["new_status"]}},
        "Draft DM": {"rich_text": [{"text": {"content": config["draft_dm"]}}]},
        "Notes": {"rich_text": [{"text": {"content": research.notes(result, source)[:1990]}}]},
    }


class Sourcer:
    def __init__(self, config, db, notion, llm, clock=None, log=print, create=None):
        self.config, self.db, self.notion, self.llm, self.log = config, db, notion, llm, log
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.create = create or (lambda props: sync.request("POST", "/pages", {
            "parent": {"type": "data_source_id", "data_source_id": config["notion"]["coaches"]},
            "properties": props}))

    def qualify(self, name, handle, sport, source):
        c = self.config
        prompt = research.QUALIFY.format(today=self.clock().date().isoformat(), name=name, handle=handle,
                                         sport=sport or "?", source=source, roles=", ".join(c["roles"]),
                                         sports=", ".join(c["sports"]))
        result, sources = self.llm.ask(research.RULES, prompt, "coach_check",
                                       research.qualify_schema(c["sports"], c["roles"]))
        if research.handle_key(result.get("instagram_handle")) != handle:
            result.setdefault("red_flags", []).append("handle_belongs_to_someone_else")
        return result, research.decide(result, sources, c, self.clock().date())

    def record(self, handle, name, outcome, reasons, result, source, page_id=None):
        self.db.execute("INSERT OR REPLACE INTO candidates VALUES (?,?,?,?,?,?,?,?)",
                        (handle, name, outcome, json.dumps(reasons), json.dumps(result), source, page_id,
                         now_iso(self.clock())))

    def run(self, write, report):
        c, now = self.config, self.clock()
        live = write and not c.get("dry_run", True)
        known = Known(self.notion, c, self.db, now)
        added = 0
        try:
            for query in next_queries(self.db, c):
                if added >= c["daily_target"]:
                    break
                found, _ = self.llm.ask(research.RULES, research.DISCOVER.format(
                    n=10, query=query, sports=", ".join(c["sports"]), countries=", ".join(c["countries"])),
                    "coach_candidates",
                    research.DISCOVER_SCHEMA)
                self.db.execute("INSERT OR REPLACE INTO queries VALUES (?,?,?)",
                                (query, now_iso(self.clock()), len(found["candidates"])))
                for cand in found["candidates"]:
                    if added >= c["daily_target"]:
                        break
                    handle = research.handle_key(cand["instagram_handle"])
                    skip = known.why_skip(handle, cand.get("name", ""))
                    if skip:
                        report({"handle": handle, "name": cand.get("name"), "outcome": "skipped", "reasons": [skip]})
                        continue
                    source = cand.get("source_url") or query
                    result, reasons = self.qualify(cand.get("name"), handle, cand.get("sport"), source)
                    if reasons:
                        self.record(handle, cand.get("name"), "rejected", reasons, result, source)
                        known.add(handle, "researched this run")
                        report({"handle": handle, "name": cand.get("name"), "outcome": "rejected", "reasons": reasons})
                        continue
                    # Re-check Notion right before writing: a person may have added them meanwhile.
                    if any(coach_handle(p["properties"]) == handle for p in self.notion.query(
                            c["notion"]["coaches"], {"property": "Instagram", "url": {"contains": handle}})):
                        known.add(handle, "Coaches CRM (added meanwhile)")
                        report({"handle": handle, "outcome": "skipped", "reasons": ["added to CRM meanwhile"]})
                        continue
                    page_id = None
                    if live:
                        page_id = self.create(create_payload(c, result, source))["id"]
                    outcome = "added" if live else "qualified"
                    self.record(handle, cand.get("name"), outcome, [], result, source, page_id)
                    known.add(handle, outcome)
                    added += 1
                    report({"handle": handle, "name": result.get("full_name"), "outcome": outcome,
                            "sport": result.get("sport"), "country": result.get("country_code"),
                            "notes": research.notes(result, source)})
        except BudgetExceeded as exc:
            self.log(f"stopped: {exc}")
        self.log(f"{'added' if live else 'qualified (dry run)'}: {added}; OpenAI calls: {self.llm.calls}")
        return added

    def audit(self, status, limit, apply, report):
        """Re-check coaches already in the CRM. --apply moves failures to Not Interested (sender then skips them)."""
        c = self.config
        pages = list(self.notion.query(c["notion"]["coaches"], {"property": "Status", "select": {"equals": status}}))
        checked = failed = 0
        try:
            for page in pages[:limit]:
                props = page["properties"]
                handle, name = coach_handle(props), text(props, "Coach / Gym")
                result, reasons = self.qualify(name, handle, text(props, "Sport"), "existing CRM record")
                checked += 1
                report({"page": page["id"], "handle": handle, "name": name, "outcome": "fail" if reasons else "pass",
                        "reasons": reasons, "summary": result.get("summary")})
                if reasons:
                    failed += 1
                    if apply and not c.get("dry_run", True):
                        old = text(props, "Notes") or ""
                        note = (f"Auto-audit {self.clock().date().isoformat()}: failed ({'; '.join(reasons)}). "
                                f"Set to Not Interested so the sender skips it.\n{old}")[:1990]
                        self.notion.patch(page["id"], {"Status": {"select": {"name": "Not Interested"}},
                                                       "Notes": {"rich_text": [{"text": {"content": note}}]}})
        except BudgetExceeded as exc:
            self.log(f"stopped: {exc}")
        self.log(f"audited {checked} of {len(pages)} '{status}': {failed} failed")
        return checked, failed


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m sourcing.run")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--write", action="store_true")
    a = sub.add_parser("audit")
    a.add_argument("--status", default="To Contact")
    a.add_argument("--limit", type=int, default=1000)
    a.add_argument("--apply", action="store_true")
    sub.add_parser("status")
    args = parser.parse_args(argv)

    config = load_config()
    data = Path(config["paths"]["data"])
    (data / "reports").mkdir(parents=True, exist_ok=True)
    db = connect(data / "sourcing.db")
    if args.cmd == "status":
        print(json.dumps({r["outcome"]: r["n"] for r in db.execute(
            "SELECT outcome, COUNT(*) n FROM candidates GROUP BY outcome")}, indent=2))
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = data / "reports" / f"{args.cmd}-{stamp}.jsonl"
    with open(path, "a", encoding="utf-8") as out:
        def report(row):
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
        sourcer = Sourcer(config, db, Notion(), OpenAI(config["model"], config["max_openai_calls"]))
        if args.cmd == "run":
            sourcer.run(args.write, report)
        else:
            sourcer.audit(args.status, args.limit, args.apply, report)
    print(f"report: {path}")


if __name__ == "__main__":
    main()
