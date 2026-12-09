"""Import the six PAD-era logs verbatim and reconcile them with a Notion snapshot.

Every raw line is kept with its file hash and line number. Every legacy record blocks that
step for that person forever. `uncertain` and `conflict` records also block later steps
until a person resolves them as sent after checking the Instagram thread.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import journal
from .campaigns import CAMPAIGNS, HANDLE, HANDLE_FIELD, Skip, profile_handle
from .notion import page_id as norm_page

SCHEMA = """
CREATE TABLE IF NOT EXISTS legacy_file(
  file_id INTEGER PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
  bytes INTEGER NOT NULL, lines INTEGER NOT NULL, imported_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy_line(
  file_id INTEGER NOT NULL REFERENCES legacy_file, line_no INTEGER NOT NULL, raw TEXT NOT NULL,
  error TEXT, PRIMARY KEY(file_id, line_no));
CREATE TABLE IF NOT EXISTS legacy_event(
  file_id INTEGER NOT NULL, line_no INTEGER NOT NULL,
  campaign TEXT NOT NULL, step INTEGER NOT NULL,
  event TEXT NOT NULL CHECK(event IN ('attempted','reserved','marked')),
  kind TEXT NOT NULL CHECK(kind IN ('handle','page')), value TEXT NOT NULL,
  at_raw TEXT, at_utc TEXT, PRIMARY KEY(file_id, line_no));
CREATE TABLE IF NOT EXISTS notion_snapshot(
  page_id TEXT PRIMARY KEY, source TEXT NOT NULL, handle TEXT, properties TEXT NOT NULL,
  fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy_status(
  campaign TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, step INTEGER NOT NULL,
  class TEXT NOT NULL CHECK(class IN ('legacy_marked','notion_marked','uncertain','conflict')),
  evidence TEXT NOT NULL, resolved_sent_at TEXT, resolved_note TEXT,
  PRIMARY KEY(campaign, kind, value, step));
"""

LOGS = ("unlxck_confirmed_sends.jsonl", "followup_attempts.jsonl", "unlxck_followup_attempts.jsonl",
        "unlxck_3b_attempts.jsonl", "coaches_attempted.txt", "coaches_followups_attempted.txt")
PAGE = re.compile(r"^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$")
RESERVED = {"p", "reel", "reels", "stories", "explore", "tv", "direct", "accounts"}


def setup(db):
    db.executescript(SCHEMA)


def url_handle(url):
    parts = urlsplit(url if "://" in url else "https://" + url)
    if (parts.hostname or "").lower() not in ("instagram.com", "www.instagram.com", "m.instagram.com"):
        raise ValueError("not an Instagram URL")
    segments = [s for s in parts.path.split("/") if s]
    handle = segments[0].lower().lstrip("@") if len(segments) == 1 else ""
    if not HANDLE.match(handle) or handle in RESERVED:
        raise ValueError("not a profile URL")
    return handle


def page(value):
    value = value.strip().lower()
    if not PAGE.match(value):
        raise ValueError("invalid page id")
    return value.replace("-", "")


def utc(value):
    if not value:
        return None
    stamp = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", value.replace("Z", "+00:00")))
    return stamp.astimezone(timezone.utc).isoformat(timespec="seconds") if stamp.tzinfo else None


def parse(name, line):
    """One raw line -> (campaign, step, event, kind, value, time). Raises on anything unexpected."""
    if name.endswith(".txt"):
        coach_first = name == "coaches_attempted.txt"
        return ("coach_first" if coach_first else "coach_followup", 0 if coach_first else 1,
                "attempted", "page", page(line), None)
    obj = json.loads(line)
    if name == "unlxck_confirmed_sends.jsonl":
        event = {"send_attempted": "attempted", "verified_sent": "marked"}[obj["status"]]
        return "athlete_first", 0, event, "handle", obj["handle"].strip().lower().lstrip("@"), obj["time"]
    if name == "followup_attempts.jsonl":
        event = {"attempted": "attempted", "marked": "marked"}[obj["status"]]
        return ("athlete_cold_followup", int(obj["step"]), event, "handle",
                obj["handle"].strip().lower().lstrip("@"), obj["at"])
    if name == "unlxck_followup_attempts.jsonl":
        url, step = obj["key"].rsplit("|", 1)
        return "athlete_cold_followup", int(step), "attempted", "handle", url_handle(url), obj["attempted_at"]
    if name == "unlxck_3b_attempts.jsonl":
        pid, step = obj["key"].split("|")
        event = {"reserved": "reserved", "marked": "marked"}[obj["status"]]
        return ("athlete_warm_3b", int(step), event, "page", page(pid),
                obj.get("reserved_at") or obj.get("confirmed_at"))
    raise ValueError(f"unknown log {name}")


def import_logs(db, folder, now):
    """Idempotent per file hash. Returns {name: (lines, events, errors)}."""
    setup(db)
    report = {}
    for name in LOGS:
        path = folder / name
        if not path.exists():
            report[name] = "missing"
            continue
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if db.execute("SELECT 1 FROM legacy_file WHERE sha256=?", (digest,)).fetchone():
            report[name] = "already imported"
            continue
        lines = raw.decode("utf-8-sig").splitlines()
        events = errors = 0
        with journal.tx(db):
            file_id = db.execute("INSERT INTO legacy_file(name, sha256, bytes, lines, imported_at) "
                                 "VALUES (?,?,?,?,?)", (name, digest, len(raw), len(lines),
                                                        journal.iso(now))).lastrowid
            for number, line in enumerate(lines, 1):
                try:
                    campaign, step, event, kind, value, at = parse(name, line.strip())
                    error = None
                except Exception as exc:  # keep the raw line; it blocks nothing it cannot name
                    error = f"{type(exc).__name__}: {exc}"
                db.execute("INSERT INTO legacy_line VALUES (?,?,?,?)", (file_id, number, line, error))
                if error:
                    errors += 1
                    continue
                db.execute("INSERT INTO legacy_event VALUES (?,?,?,?,?,?,?,?,?)",
                           (file_id, number, campaign, step, event, kind, value, at, utc(at)))
                events += 1
        report[name] = (len(lines), events, errors)
    return report


def snapshot_notion(db, notion, config, now):
    """Read-only: store every page of both CRMs with its handle (maps page IDs to people)."""
    setup(db)
    count = 0
    with journal.tx(db):
        for source in ("athletes", "coaches"):
            for item in notion.query(config["notion"][source]):
                try:
                    handle = profile_handle(item["properties"], HANDLE_FIELD[source])
                except Skip:
                    handle = None
                db.execute("INSERT OR REPLACE INTO notion_snapshot VALUES (?,?,?,?,?)",
                           (norm_page(item["id"]), source, handle, json.dumps(item["properties"]),
                            journal.iso(now)))
                count += 1
    return count


def classify(db):
    """Rebuild legacy_status from events and the snapshot, keeping manual resolutions."""
    setup(db)
    resolved = {tuple(r[:4]): (r[4], r[5]) for r in db.execute(
        "SELECT campaign, kind, value, step, resolved_sent_at, resolved_note FROM legacy_status "
        "WHERE resolved_sent_at IS NOT NULL")}
    snap = {}
    for pid, source, handle, props in db.execute(
            "SELECT page_id, source, handle, properties FROM notion_snapshot"):
        snap[pid] = (source, handle, json.loads(props))
    by_handle = {}
    for pid, (source, handle, _) in snap.items():
        if handle:
            by_handle.setdefault((source, handle), []).append(pid)

    def pages_for(campaign, kind, value):
        source = CAMPAIGNS[campaign].source
        return [value] if kind == "page" else by_handle.get((source, value), [])

    groups = {}
    for row in db.execute("SELECT campaign, kind, value, step, event, at_utc FROM legacy_event"):
        groups.setdefault(tuple(row[:4]), []).append((row[4], row[5]))
    with journal.tx(db):
        db.execute("DELETE FROM legacy_status")
        for key, events in groups.items():
            campaign, kind, value, step = key
            kinds = [e for e, _ in events]
            pages = pages_for(campaign, kind, value)
            in_snapshot = [p for p in pages if p in snap]
            notion_says = any(CAMPAIGNS[campaign].recorded(snap[p][2], step) for p in in_snapshot)
            marked = "marked" in kinds
            if len(in_snapshot) > 1:
                cls, why = "conflict", f"handle is on {len(in_snapshot)} Notion pages"
            elif kinds.count("attempted") + kinds.count("reserved") > 1:
                cls, why = "conflict", "more than one attempt recorded for this step"
            elif marked and in_snapshot and not notion_says:
                cls, why = "conflict", "log says marked but Notion does not show the step"
            elif marked:
                cls, why = "legacy_marked", "marked in the PAD log"
            elif notion_says:
                cls, why = "notion_marked", "attempt only in the log; Notion shows the step"
            elif not in_snapshot:
                cls, why = "uncertain", "attempt only; page not found in Notion"
            else:
                cls, why = "uncertain", "attempt only; Notion does not show the step"
            evidence = f"{why}; events: " + ", ".join(f"{e}@{t or '?'}" for e, t in events)
            sent_at, note = resolved.get(key, (None, None))
            db.execute("INSERT INTO legacy_status VALUES (?,?,?,?,?,?,?,?)",
                       (campaign, kind, value, step, cls, evidence, sent_at, note))
        journal.meta(db, "history_reconciled_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return dict(db.execute("SELECT class, COUNT(*) FROM legacy_status GROUP BY class").fetchall())


def resolve_sent(db, campaign, value, step, sent_at, note):
    """A person checked the thread and confirms the legacy step was sent."""
    with journal.tx(db):
        return db.execute("UPDATE legacy_status SET resolved_sent_at=?, resolved_note=? WHERE campaign=? "
                          "AND value=? AND step=?", (sent_at, note, campaign, value, step)).rowcount


def legacy_block(db, campaign, pid, handle, step):
    """Reason the legacy history forbids this send, or None. Runs inside reserve()'s transaction."""
    people = {("page", pid), ("handle", handle)}
    people |= {("handle", h) for (h,) in db.execute(
        "SELECT handle FROM notion_snapshot WHERE page_id=? AND handle IS NOT NULL", (pid,))}
    people |= {("page", p) for (p,) in db.execute(
        "SELECT page_id FROM notion_snapshot WHERE handle=?", (handle,))}
    for kind, value in people:
        for row in db.execute("SELECT campaign, step, class, resolved_sent_at FROM legacy_status "
                              "WHERE kind=? AND value=?", (kind, value)):
            if step == 0:
                return f"legacy: previously contacted ({row['campaign']} step {row['step']}, {row['class']})"
            if row["campaign"] != campaign:
                continue
            if row["step"] == step:
                return f"legacy: step already recorded ({row['class']})"
            if row["step"] < step and row["class"] in ("uncertain", "conflict") and not row["resolved_sent_at"]:
                return f"legacy: earlier step {row['step']} is {row['class']}"
    return None
