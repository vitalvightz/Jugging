"""SQLite journal: the duplicate guard, crash recovery, quotas, holds, replies and suppression.

Status flow of one send: reserved -> attempted -> api_accepted -> verified.
A crash or error before verification leaves the row `uncertain`; it is never retried
automatically. Only `verified` rows update Notion. `verified` means the message ID was
read back in the recipient's own thread; it says nothing about delivery or reading.
"""
import json
import os
from pathlib import Path
from hashlib import sha256
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

OPEN = ("reserved", "attempted", "api_accepted", "uncertain")
COLD = ("athlete_first", "athlete_cold_followup", "coach_first", "coach_followup")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sends(
  id INTEGER PRIMARY KEY,
  campaign TEXT NOT NULL, page_id TEXT NOT NULL, step INTEGER NOT NULL,
  handle TEXT NOT NULL, user_id TEXT, thread_id TEXT, message_id TEXT UNIQUE,
  text TEXT NOT NULL, text_sha256 TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN
    ('reserved','attempted','api_accepted','verified','uncertain','resolved_not_sent')),
  reserved_at TEXT NOT NULL, updated_at TEXT NOT NULL, sent_at TEXT,
  notion_applied_at TEXT, crm_previous_values TEXT, note TEXT);
-- One live row per (campaign, page, step); resolved_not_sent rows are kept as history.
CREATE UNIQUE INDEX IF NOT EXISTS sends_step ON sends(campaign, page_id, step)
  WHERE status != 'resolved_not_sent';
-- At most one first DM per handle and per Instagram user, across both first-DM campaigns.
CREATE UNIQUE INDEX IF NOT EXISTS first_dm_handle ON sends(handle)
  WHERE step = 0 AND status != 'resolved_not_sent';
CREATE UNIQUE INDEX IF NOT EXISTS first_dm_user ON sends(user_id)
  WHERE step = 0 AND user_id IS NOT NULL AND status != 'resolved_not_sent';
CREATE TABLE IF NOT EXISTS holds(
  campaign TEXT NOT NULL, page_id TEXT NOT NULL, step INTEGER NOT NULL, handle TEXT,
  reason TEXT NOT NULL, created_at TEXT NOT NULL, released_at TEXT);
CREATE TABLE IF NOT EXISTS replies(
  message_id TEXT PRIMARY KEY, page_id TEXT NOT NULL, handle TEXT NOT NULL, user_id TEXT,
  campaign TEXT NOT NULL, step INTEGER NOT NULL, message_at TEXT, detected_at TEXT NOT NULL,
  notion_noted_at TEXT, crm_previous_values TEXT);
CREATE TABLE IF NOT EXISTS suppression(
  key TEXT PRIMARY KEY,               -- 'handle:x', 'user:123' or 'page:abc'
  reason TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS likes(
  media_id TEXT PRIMARY KEY, handle TEXT NOT NULL, liked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS account_events(
  at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


def iso(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.executescript(SCHEMA)
    return db


@contextmanager
def tx(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def meta(db, key, value=None):
    if value is None:
        row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None
    db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))


def recover(db, now):
    """After a crash, anything between reservation and an Instagram reply is uncertain."""
    with tx(db):
        return db.execute(
            "UPDATE sends SET status='uncertain', updated_at=?, note=COALESCE(note || '; ', '') || "
            "'interrupted before Instagram confirmed' WHERE status IN ('reserved','attempted')",
            (iso(now),)).rowcount


def live_block(db, campaign, page_id, step, handle, user_id=None):
    """Reason this send must not happen, from this system's own history, or None."""
    rows = db.execute(
        "SELECT campaign, step, status, handle, user_id FROM sends WHERE status != 'resolved_not_sent' "
        "AND (page_id=? OR handle=? OR (user_id IS NOT NULL AND user_id=?))",
        (page_id, handle, user_id)).fetchall()
    for row in rows:
        if row["campaign"] == campaign and row["step"] == step:
            return f"already journaled ({row['status']})"
        if step == 0:
            return f"previously messaged ({row['campaign']} step {row['step']})"
        if row["campaign"] == campaign and row["step"] < step and row["status"] in OPEN:
            return f"earlier step {row['step']} is {row['status']}"
        if user_id and row["user_id"] and row["user_id"] != user_id and row["handle"] == handle:
            return "Instagram user ID changed since the last message"
    hold = db.execute("SELECT reason FROM holds WHERE released_at IS NULL AND page_id=? AND "
                      "campaign=? AND step=?", (page_id, campaign, step)).fetchone()
    if hold:
        return f"held: {hold[0]}"
    if campaign in COLD and db.execute(
            "SELECT 1 FROM replies WHERE page_id=? OR handle=? OR (user_id IS NOT NULL AND user_id=?)",
            (page_id, handle, user_id)).fetchone():
        return "recipient has replied"
    keys = [f"handle:{handle}", f"page:{page_id}"] + ([f"user:{user_id}"] if user_id else [])
    row = db.execute(f"SELECT reason FROM suppression WHERE key IN ({','.join('?' * len(keys))})",
                     keys).fetchone()
    if row:
        return f"suppressed: {row[0]}"
    return None


def known_user_id(db, page_id, handle):
    row = db.execute("SELECT user_id FROM sends WHERE (page_id=? OR handle=?) AND user_id IS NOT NULL "
                     "ORDER BY id DESC LIMIT 1", (page_id, handle)).fetchone()
    return row[0] if row else None


def reserve(db, campaign, page_id, step, handle, user_id, text, now, extra_check=None):
    """Insert the reservation; raises sqlite3.IntegrityError or ValueError when blocked."""
    with tx(db):
        reason = live_block(db, campaign, page_id, step, handle, user_id)
        if reason is None and extra_check:
            reason = extra_check()
        if reason:
            raise ValueError(reason)
        return db.execute(
            "INSERT INTO sends(campaign, page_id, step, handle, user_id, text, text_sha256, status, "
            "reserved_at, updated_at) VALUES (?,?,?,?,?,?,?, 'reserved', ?, ?)",
            (campaign, page_id, step, handle, user_id, text, sha256(text.encode()).hexdigest(),
             iso(now), iso(now))).lastrowid


def update(db, send_id, now, **fields):
    fields["updated_at"] = iso(now)
    cols = ", ".join(f"{k}=?" for k in fields)
    with tx(db):
        db.execute(f"UPDATE sends SET {cols} WHERE id=?", (*fields.values(), send_id))


def hold(db, campaign, page_id, step, handle, reason, now):
    with tx(db):
        if not db.execute("SELECT 1 FROM holds WHERE released_at IS NULL AND campaign=? AND page_id=? "
                          "AND step=?", (campaign, page_id, step)).fetchone():
            db.execute("INSERT INTO holds VALUES (?,?,?,?,?,?,NULL)",
                       (campaign, page_id, step, handle, reason, iso(now)))


def suppress(db, key, reason, source, now):
    with tx(db):
        db.execute("INSERT OR IGNORE INTO suppression VALUES (?,?,?,?)", (key, reason, source, iso(now)))


def record_reply(db, message_id, page_id, handle, user_id, campaign, step, message_at, now):
    """Returns True when this reply is new."""
    with tx(db):
        return db.execute(
            "INSERT OR IGNORE INTO replies(message_id, page_id, handle, user_id, campaign, step, "
            "message_at, detected_at) VALUES (?,?,?,?,?,?,?,?)",
            (message_id, page_id, handle, user_id, campaign, step, message_at, iso(now))).rowcount == 1


def account_event(db, kind, detail, now):
    with tx(db):
        db.execute("INSERT INTO account_events VALUES (?,?,?)", (iso(now), kind, detail))


# --- quotas -----------------------------------------------------------------

def local_midnight(now, zone):
    local = now.astimezone(zone)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def daily_cap(db, config, now, zone):
    """Ramp by days since the first live send; after a warning, hold the last clean level."""
    start = meta(db, "first_live_day")
    if not start:
        return config["ramp"][0][1]
    first = datetime.fromisoformat(start).date()

    def level(day):
        n = (day - first).days + 1
        return max((i for i, (from_day, _) in enumerate(config["ramp"]) if n >= from_day), default=0)

    index = level(now.astimezone(zone).date())
    warnings = [datetime.fromisoformat(r[0]).astimezone(zone).date() for r in db.execute(
        "SELECT at FROM account_events WHERE kind='halt' AND at >= ?", (start,))]
    if warnings:
        index = min(index, max(level(max(warnings)) - 1, 0))
    return config["ramp"][index][1]


def quota_block(db, config, now, zone):
    local = now.astimezone(zone)
    start, end = (datetime.strptime(v, "%H:%M").time() for v in config["window"])
    if not start <= local.time() < end:
        return "outside the send window"
    today = iso(local_midnight(now, zone))
    sent_today = db.execute("SELECT COUNT(*) FROM sends WHERE reserved_at >= ?", (today,)).fetchone()[0]
    if sent_today >= daily_cap(db, config, now, zone):
        return "daily cap reached"
    last_hour = iso(now - timedelta(hours=1))
    if db.execute("SELECT COUNT(*) FROM sends WHERE reserved_at >= ?", (last_hour,)).fetchone()[0] \
            >= config["max_per_hour"]:
        return "hourly cap reached"
    next_at = meta(db, "next_send_at")
    if next_at and datetime.fromisoformat(next_at) > now:
        return "waiting for the random gap"
    return None


def status_summary(db):
    return {
        "sends": dict(db.execute("SELECT status, COUNT(*) FROM sends GROUP BY status").fetchall()),
        "awaiting_notion": db.execute("SELECT COUNT(*) FROM sends WHERE status='verified' AND "
                                      "notion_applied_at IS NULL").fetchone()[0],
        "open_holds": db.execute("SELECT COUNT(*) FROM holds WHERE released_at IS NULL").fetchone()[0],
        "replies": db.execute("SELECT COUNT(*) FROM replies").fetchone()[0],
        "suppressed": db.execute("SELECT COUNT(*) FROM suppression").fetchone()[0],
    }


def dumps(value):
    return json.dumps(value, sort_keys=True, default=str)


def open_uncertain(db):
    return db.execute("SELECT COUNT(*) FROM sends WHERE status IN ('uncertain','api_accepted') "
                      "AND user_id IS NOT NULL").fetchone()[0]


def heartbeat(data, at, state, pause, egress_ip=None):
    """data/heartbeat.json, rewritten each loop iteration; `run health` reads it."""
    path = Path(data) / "heartbeat.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"at": at.isoformat(timespec="seconds"), "state": state,
                               "next_check_in_s": int(pause), "egress_ip": egress_ip}), encoding="utf-8")
    os.replace(tmp, path)


def read_heartbeat(data):
    path = Path(data) / "heartbeat.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
