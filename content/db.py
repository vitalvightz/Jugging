"""SQLite state, review queue, insights tracker, and weekly Markdown reporting.

Preserves all Organic Growth Engine invariants:
- SQLite is the single operational source of truth.
- Missing 24h / 72h performance values stay NULL (never coerced to 0).
- Raw Reel video bytes are tracked by SHA-256 and never altered.
- Supports importing legacy/external JSON content banks and CSV insights.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

VALID_STATUSES = ("draft", "ready_for_review", "approved", "rejected", "published")
VALID_POST_TYPES = ("single", "carousel", "reel", "story")
VALID_LENSES = ("coach", "hybrid", "craft")

INT_METRIC_FIELDS = (
    "views_24h",
    "reach_24h",
    "follows_24h",
    "shares_24h",
    "saves_24h",
    "coach_visits_24h",
    "coach_dms_24h",
    "views_72h",
    "reach_72h",
    "follows_72h",
    "shares_72h",
    "saves_72h",
    "coach_visits_72h",
    "coach_dms_72h",
    "demos_booked",
    "app_registrations",
)
FLOAT_METRIC_FIELDS = ("avg_watch_sec_24h", "avg_watch_sec_72h")
ALL_METRIC_FIELDS = INT_METRIC_FIELDS + FLOAT_METRIC_FIELDS

REACH_COMPARISON_THRESHOLD = 500


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _parse_nullable_int(val: Any) -> int | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    return int(val)


def _parse_nullable_float(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    return float(val)


def _rate_per_1k(numerator: int | None, denominator: int | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round((numerator / denominator) * 1000.0, 2)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS posts (
    content_id TEXT PRIMARY KEY,
    grid_order INTEGER NOT NULL DEFAULT 0,
    pinned INTEGER NOT NULL DEFAULT 0,
    format TEXT NOT NULL DEFAULT 'combat_photo',
    post_type TEXT NOT NULL DEFAULT 'single',
    day_slot TEXT NOT NULL DEFAULT '',
    pillar TEXT NOT NULL DEFAULT '',
    commercial_lens TEXT NOT NULL DEFAULT 'hybrid',
    icp_value TEXT NOT NULL DEFAULT '',
    target_audience TEXT NOT NULL DEFAULT '',
    hook TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready_for_review',
    slides_json TEXT NOT NULL DEFAULT '[]',
    script TEXT NOT NULL DEFAULT '',
    caption TEXT NOT NULL DEFAULT '',
    poll_question TEXT NOT NULL DEFAULT '',
    poll_options_json TEXT NOT NULL DEFAULT '[]',
    reel_filename TEXT,
    reel_sha256 TEXT,
    reviewer_note TEXT NOT NULL DEFAULT '',
    rendered_at TEXT,
    render_status TEXT NOT NULL DEFAULT 'idle',
    render_error TEXT NOT NULL DEFAULT '',
    render_hash TEXT,
    topic TEXT NOT NULL DEFAULT '',
    angle TEXT NOT NULL DEFAULT '',
    revisit_of TEXT,
    similarity_override INTEGER NOT NULL DEFAULT 0,
    approved_at TEXT,
    publish_timestamp TEXT,
    media_id TEXT,
    permalink TEXT,
    views_24h INTEGER,
    reach_24h INTEGER,
    follows_24h INTEGER,
    shares_24h INTEGER,
    saves_24h INTEGER,
    avg_watch_sec_24h REAL,
    coach_visits_24h INTEGER,
    coach_dms_24h INTEGER,
    views_72h INTEGER,
    reach_72h INTEGER,
    follows_72h INTEGER,
    shares_72h INTEGER,
    saves_72h INTEGER,
    avg_watch_sec_72h REAL,
    coach_visits_72h INTEGER,
    coach_dms_72h INTEGER,
    demos_booked INTEGER,
    app_registrations INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS strategy_docs (
    doc_key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    notion_page_id TEXT NOT NULL,
    notion_url TEXT NOT NULL DEFAULT '',
    content_md TEXT NOT NULL DEFAULT '',
    notion_edited_at TEXT,
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_assets (
    asset_id TEXT PRIMARY KEY,
    filename TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'photo_scene',
    tags TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'upload',
    source_url TEXT NOT NULL DEFAULT '',
    license_note TEXT NOT NULL DEFAULT '',
    rights_status TEXT NOT NULL DEFAULT 'review_required',
    has_human INTEGER NOT NULL DEFAULT 0,
    consent_verified INTEGER NOT NULL DEFAULT 0,
    orientation TEXT NOT NULL DEFAULT 'unknown',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generation_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_type TEXT NOT NULL,
    week_key TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    search_queries INTEGER NOT NULL DEFAULT 0,
    estimated_usd REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'ok',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("render_status", "TEXT NOT NULL DEFAULT 'idle'"),
    ("render_error", "TEXT NOT NULL DEFAULT ''"),
    ("render_hash", "TEXT"),
    ("topic", "TEXT NOT NULL DEFAULT ''"),
    ("angle", "TEXT NOT NULL DEFAULT ''"),
    ("revisit_of", "TEXT"),
    ("similarity_override", "INTEGER NOT NULL DEFAULT 0"),
    ("week_key", "TEXT NOT NULL DEFAULT ''"),
    ("objective", "TEXT NOT NULL DEFAULT ''"),
    ("media_request", "TEXT NOT NULL DEFAULT ''"),
    ("research_sources", "TEXT NOT NULL DEFAULT ''"),
    ("media_candidates", "TEXT NOT NULL DEFAULT '[]'"),
    ("scheduled_at", "TEXT NOT NULL DEFAULT ''"),
)


class ContentStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA_SQL)
            self._ensure_migrations()
            self._conn.commit()

    def _ensure_migrations(self) -> None:
        existing = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(posts)").fetchall()
        }
        for col, col_def in MIGRATION_COLUMNS:
            if col not in existing:
                self._conn.execute(f"ALTER TABLE posts ADD COLUMN {col} {col_def}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _log(self, content_id: str, action: str, detail: str = "") -> None:
        self._conn.execute(
            "INSERT INTO audit_log (content_id, action, detail, created_at) VALUES (?, ?, ?, ?)",
            (content_id, action, detail, utc_now_iso()),
        )

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["pinned"] = bool(d["pinned"])
        d["similarity_override"] = bool(d.get("similarity_override", 0))
        d["slides"] = json.loads(d.pop("slides_json") or "[]")
        d["poll_options"] = json.loads(d.pop("poll_options_json") or "[]")
        raw_mc = d.get("media_candidates")
        if isinstance(raw_mc, str):
            try:
                d["media_candidates"] = json.loads(raw_mc) if raw_mc.strip() else []
            except json.JSONDecodeError:
                d["media_candidates"] = []
        elif raw_mc is None:
            d["media_candidates"] = []
        # Computed experiment rates (never coerce missing values to 0)
        d["follows_per_1k_views_24h"] = _rate_per_1k(d["follows_24h"], d["views_24h"])
        d["shares_per_1k_reach_24h"] = _rate_per_1k(d["shares_24h"], d["reach_24h"])
        d["follows_per_1k_views_72h"] = _rate_per_1k(d["follows_72h"], d["views_72h"])
        d["shares_per_1k_reach_72h"] = _rate_per_1k(d["shares_72h"], d["reach_72h"])
        d["reach_threshold_met_72h"] = (
            d["reach_72h"] >= REACH_COMPARISON_THRESHOLD
            if d["reach_72h"] is not None
            else None
        )
        return d

    def seed_from_json(self, bank_path: Path, overwrite: bool = False) -> int:
        items = json.loads(Path(bank_path).read_text(encoding="utf-8"))
        if isinstance(items, dict) and "posts" in items:
            items = items["posts"]
        if not isinstance(items, list):
            raise ValueError("Content bank JSON must be a list of post objects.")
        return self.import_items(items, overwrite=overwrite)

    def import_items(self, items: list[dict[str, Any]], overwrite: bool = False) -> int:
        now = utc_now_iso()
        inserted = 0
        with self._lock:
            for idx, raw in enumerate(items, start=1):
                cid = str(raw.get("content_id") or raw.get("id") or f"UNLXCK-{idx:03d}").strip()
                existing = self._conn.execute(
                    "SELECT 1 FROM posts WHERE content_id = ?", (cid,)
                ).fetchone()
                if existing and not overwrite:
                    continue

                status = str(raw.get("status") or "ready_for_review").strip().lower()
                if status not in VALID_STATUSES:
                    status = "ready_for_review"

                post_type = str(raw.get("post_type") or "single").strip().lower()
                slides = raw.get("slides")
                if not slides:
                    # Backwards compatibility for legacy Organic Growth Engine DNA/Fight IQ records
                    slides = [
                        {
                            "kind": "hud-photo-minimal",
                            "img": "obsidian",
                            "kicker": str(raw.get("format") or "UNLXCK").upper(),
                            "headline": str(raw.get("hook") or raw.get("script") or cid),
                            "metricLeft": "UNLXCK",
                            "metricRight": "STANDARD",
                        }
                    ]
                    if raw.get("reel_path") or str(raw.get("format", "")).lower() in ("dna", "fight_iq"):
                        post_type = "reel"
                elif len(slides) > 1 and post_type == "single":
                    post_type = "carousel"

                if post_type not in VALID_POST_TYPES:
                    post_type = "single"

                lens = str(raw.get("commercial_lens") or "hybrid").strip().lower()
                if lens not in VALID_LENSES:
                    lens = "hybrid"

                params = (
                    cid,
                    int(raw.get("grid_order") or idx),
                    1 if raw.get("pinned") else 0,
                    str(raw.get("format") or "combat_photo"),
                    post_type,
                    str(raw.get("day_slot") or ""),
                    str(raw.get("pillar") or ""),
                    lens,
                    str(raw.get("icp_value") or ""),
                    str(raw.get("target_audience") or raw.get("audience") or ""),
                    str(raw.get("hook") or raw.get("title") or cid),
                    status,
                    json.dumps(slides, ensure_ascii=False),
                    str(raw.get("script") or ""),
                    str(raw.get("caption") or ""),
                    str(raw.get("poll_question") or ""),
                    json.dumps(raw.get("poll_options") or [], ensure_ascii=False),
                    str(raw.get("topic") or raw.get("pillar") or ""),
                    str(raw.get("angle") or ""),
                    (str(raw["revisit_of"]).strip() or None) if raw.get("revisit_of") else None,
                    1 if raw.get("similarity_override") else 0,
                    str(raw.get("week_key") or ""),
                    str(raw.get("objective") or ""),
                    str(raw.get("media_request") or ""),
                    str(raw.get("research_sources") or ""),
                    json.dumps(raw.get("media_candidates") or [], ensure_ascii=False)
                    if isinstance(raw.get("media_candidates"), list)
                    else str(raw.get("media_candidates") or "[]"),
                    str(raw.get("scheduled_at") or ""),
                    now,
                    now,
                )
                self._conn.execute(
                    """
                    INSERT INTO posts (
                        content_id, grid_order, pinned, format, post_type,
                        day_slot, pillar, commercial_lens, icp_value, target_audience,
                        hook, status, slides_json, script, caption,
                        poll_question, poll_options_json,
                        topic, angle, revisit_of, similarity_override,
                        week_key, objective, media_request, research_sources, media_candidates,
                        scheduled_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(content_id) DO UPDATE SET
                        grid_order=excluded.grid_order,
                        pinned=excluded.pinned,
                        format=excluded.format,
                        post_type=excluded.post_type,
                        day_slot=excluded.day_slot,
                        pillar=excluded.pillar,
                        commercial_lens=excluded.commercial_lens,
                        icp_value=excluded.icp_value,
                        target_audience=excluded.target_audience,
                        hook=excluded.hook,
                        status=excluded.status,
                        slides_json=excluded.slides_json,
                        script=excluded.script,
                        caption=excluded.caption,
                        poll_question=excluded.poll_question,
                        poll_options_json=excluded.poll_options_json,
                        topic=excluded.topic,
                        angle=excluded.angle,
                        revisit_of=excluded.revisit_of,
                        similarity_override=excluded.similarity_override,
                        week_key=excluded.week_key,
                        objective=excluded.objective,
                        media_request=excluded.media_request,
                        research_sources=excluded.research_sources,
                        media_candidates=excluded.media_candidates,
                        scheduled_at=excluded.scheduled_at,
                        updated_at=excluded.updated_at
                    """,
                    params,
                )
                self._log(cid, "seeded", f"status={status}")
                inserted += 1
            self._conn.commit()
        return inserted

    def list_posts(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM posts ORDER BY pinned DESC, grid_order ASC, content_id ASC"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_post(self, content_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM posts WHERE content_id = ?", (content_id,)
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def create_post(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            count = self._conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
            cid = str(payload.get("content_id") or f"UNLXCK-{count + 1:03d}").strip()
            if self._conn.execute("SELECT 1 FROM posts WHERE content_id = ?", (cid,)).fetchone():
                raise ValueError(f"Post {cid} already exists.")
            item = dict(payload)
            item["content_id"] = cid
            item.setdefault("grid_order", count + 1)
            item.setdefault("status", "draft")
            self.import_items([item], overwrite=True)
        post = self.get_post(cid)
        assert post is not None
        return post

    def update_post_content(self, content_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.get_post(content_id)
            if not current:
                raise KeyError(f"Unknown content_id: {content_id}")

            patch = dict(patch)
            if "scheduled_at" in patch and patch["scheduled_at"] and "week_key" not in patch:
                sched_str = str(patch["scheduled_at"]).strip()
                if len(sched_str) >= 10:
                    try:
                        d_obj = dt.date.fromisoformat(sched_str[:10])
                        iso = d_obj.isocalendar()
                        patch["week_key"] = f"{iso.year}-W{iso.week:02d}"
                    except ValueError:
                        pass

            fields: list[str] = []
            values: list[Any] = []

            text_cols = (
                "format",
                "day_slot",
                "pillar",
                "icp_value",
                "target_audience",
                "hook",
                "script",
                "caption",
                "poll_question",
                "reviewer_note",
                "topic",
                "angle",
                "revisit_of",
                "media_id",
                "permalink",
                "publish_timestamp",
                "week_key",
                "objective",
                "media_request",
                "research_sources",
                "scheduled_at",
            )
            for col in text_cols:
                if col in patch and patch[col] is not None:
                    fields.append(f"{col} = ?")
                    values.append(str(patch[col]))

            if "similarity_override" in patch:
                fields.append("similarity_override = ?")
                values.append(1 if patch["similarity_override"] else 0)

            if "post_type" in patch and patch["post_type"] in VALID_POST_TYPES:
                fields.append("post_type = ?")
                values.append(patch["post_type"])

            if "commercial_lens" in patch and patch["commercial_lens"] in VALID_LENSES:
                fields.append("commercial_lens = ?")
                values.append(patch["commercial_lens"])

            if "pinned" in patch:
                fields.append("pinned = ?")
                values.append(1 if patch["pinned"] else 0)

            if "grid_order" in patch and patch["grid_order"] is not None:
                fields.append("grid_order = ?")
                values.append(int(patch["grid_order"]))

            if "slides" in patch and isinstance(patch["slides"], list):
                if not patch["slides"]:
                    raise ValueError("A post must contain at least one slide.")
                fields.append("slides_json = ?")
                values.append(json.dumps(patch["slides"], ensure_ascii=False))

            if "poll_options" in patch and isinstance(patch["poll_options"], list):
                fields.append("poll_options_json = ?")
                values.append(json.dumps(patch["poll_options"], ensure_ascii=False))

            if "media_candidates" in patch and isinstance(patch["media_candidates"], list):
                fields.append("media_candidates = ?")
                values.append(json.dumps(patch["media_candidates"], ensure_ascii=False))

            if fields:
                fields.append("updated_at = ?")
                values.append(utc_now_iso())
                values.append(content_id)
                self._conn.execute(
                    f"UPDATE posts SET {', '.join(fields)} WHERE content_id = ?",
                    values,
                )
                self._log(content_id, "edited", ", ".join(f.split()[0] for f in fields[:-1]))
                self._conn.commit()

        updated = self.get_post(content_id)
        assert updated is not None
        return updated

    def set_status(
        self,
        content_id: str,
        status: str,
        reviewer_note: str | None = None,
        media_id: str | None = None,
        permalink: str | None = None,
        publish_timestamp: str | None = None,
    ) -> dict[str, Any]:
        status = status.strip().lower()
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status {status!r}; expected one of {VALID_STATUSES}")
        now = utc_now_iso()
        with self._lock:
            cur = self.get_post(content_id)
            if not cur:
                raise KeyError(f"Unknown content_id: {content_id}")

            updates = ["status = ?", "updated_at = ?"]
            vals: list[Any] = [status, now]

            if reviewer_note is not None:
                updates.append("reviewer_note = ?")
                vals.append(reviewer_note)
            if status == "approved":
                updates.append("approved_at = ?")
                vals.append(now)
            if status == "published":
                updates.append("publish_timestamp = ?")
                vals.append(publish_timestamp or cur.get("publish_timestamp") or now)
            if media_id is not None:
                updates.append("media_id = ?")
                vals.append(media_id.strip() or None)
            if permalink is not None:
                updates.append("permalink = ?")
                vals.append(permalink.strip() or None)

            vals.append(content_id)
            self._conn.execute(
                f"UPDATE posts SET {', '.join(updates)} WHERE content_id = ?",
                vals,
            )
            self._log(content_id, f"status:{status}", reviewer_note or "")
            self._conn.commit()

        out = self.get_post(content_id)
        assert out is not None
        return out

    def mark_rendered(self, content_id: str, render_hash: str | None = None) -> None:
        now = utc_now_iso()
        with self._lock:
            if render_hash is not None:
                self._conn.execute(
                    "UPDATE posts SET rendered_at = ?, render_status = 'done', render_error = '', render_hash = ?, updated_at = ? WHERE content_id = ?",
                    (now, render_hash, now, content_id),
                )
            else:
                self._conn.execute(
                    "UPDATE posts SET rendered_at = ?, render_status = 'done', render_error = '', updated_at = ? WHERE content_id = ?",
                    (now, now, content_id),
                )
            self._log(content_id, "rendered")
            self._conn.commit()

    def set_render_state(
        self,
        content_id: str,
        *,
        status: str,
        error: str = "",
        render_hash: str | None = None,
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            if render_hash is not None:
                self._conn.execute(
                    "UPDATE posts SET render_status = ?, render_error = ?, render_hash = ?, updated_at = ? WHERE content_id = ?",
                    (status, error, render_hash, now, content_id),
                )
            else:
                self._conn.execute(
                    "UPDATE posts SET render_status = ?, render_error = ?, updated_at = ? WHERE content_id = ?",
                    (status, error, now, content_id),
                )
            if status == "error":
                self._log(content_id, "render_error", error[:240])
            self._conn.commit()

    def upsert_strategy_doc(
        self,
        *,
        doc_key: str,
        title: str,
        notion_page_id: str,
        notion_url: str,
        content_md: str,
        notion_edited_at: str | None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO strategy_docs (doc_key, title, notion_page_id, notion_url, content_md, notion_edited_at, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_key) DO UPDATE SET
                    title=excluded.title,
                    notion_page_id=excluded.notion_page_id,
                    notion_url=excluded.notion_url,
                    content_md=excluded.content_md,
                    notion_edited_at=excluded.notion_edited_at,
                    synced_at=excluded.synced_at
                """,
                (doc_key, title, notion_page_id, notion_url, content_md, notion_edited_at, now),
            )
            self._log(f"strategy:{doc_key}", "strategy_synced", f"chars={len(content_md)}")
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM strategy_docs WHERE doc_key = ?", (doc_key,)
            ).fetchone()
        return dict(row) if row else {}

    def list_strategy_docs(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM strategy_docs ORDER BY doc_key ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_strategy_doc(self, doc_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM strategy_docs WHERE doc_key = ?", (doc_key,)
            ).fetchone()
        return dict(row) if row else None

    def list_content_history(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT content_id, topic, pillar, hook, format, post_type, status,
                       day_slot, commercial_lens, angle, revisit_of, similarity_override,
                       publish_timestamp, approved_at, created_at, updated_at
                FROM posts
                ORDER BY COALESCE(publish_timestamp, approved_at, updated_at) DESC, content_id DESC
                """
            ).fetchall()
        history: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["topic"] = d["topic"] or d["pillar"] or d["format"]
            d["similarity_override"] = bool(d["similarity_override"])
            history.append(d)
        return history

    def _media_row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["has_human"] = bool(d.get("has_human"))
        d["consent_verified"] = bool(d.get("consent_verified"))
        d["is_active"] = bool(d.get("is_active"))
        return d

    def upsert_media(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        filename = str(payload.get("filename") or "").strip().lstrip("/")
        if not filename:
            raise ValueError("media filename is required.")
        asset_id = str(payload.get("asset_id") or "").strip()
        if not asset_id:
            import hashlib
            digest = hashlib.sha1(filename.encode("utf-8")).hexdigest()[:8].upper()
            asset_id = f"MED-{digest}"

        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM media_assets WHERE filename = ? OR asset_id = ?",
                (filename, asset_id),
            ).fetchone()
            if existing:
                return self._media_row_to_dict(existing)

            self._conn.execute(
                """
                INSERT INTO media_assets (
                    asset_id, filename, label, category, tags, source_type, source_url,
                    license_note, rights_status, has_human, consent_verified, orientation,
                    is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    filename,
                    str(payload.get("label") or Path(filename).stem.replace("_", " ").replace("-", " ")),
                    str(payload.get("category") or "photo_scene"),
                    str(payload.get("tags") or ""),
                    str(payload.get("source_type") or "upload"),
                    str(payload.get("source_url") or ""),
                    str(payload.get("license_note") or ""),
                    str(payload.get("rights_status") or "review_required"),
                    1 if payload.get("has_human") else 0,
                    1 if payload.get("consent_verified") else 0,
                    str(payload.get("orientation") or "unknown"),
                    1 if payload.get("is_active", True) else 0,
                    now,
                    now,
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM media_assets WHERE asset_id = ?", (asset_id,)
            ).fetchone()
        return self._media_row_to_dict(row) if row else {}

    def get_media(self, asset_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM media_assets WHERE asset_id = ?", (asset_id,)
            ).fetchone()
        return self._media_row_to_dict(row) if row else None

    def list_media(
        self,
        *,
        category: str | None = None,
        q: str | None = None,
        include_retired: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_retired:
            clauses.append("is_active = 1")
        if category and category != "all":
            clauses.append("category = ?")
            params.append(category)
        if q:
            like = f"%{q.strip().lower()}%"
            clauses.append(
                "(LOWER(label) LIKE ? OR LOWER(tags) LIKE ? OR LOWER(filename) LIKE ? OR LOWER(source_type) LIKE ?)"
            )
            params.extend([like, like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM media_assets {where} ORDER BY is_active DESC, created_at DESC, asset_id ASC",
                params,
            ).fetchall()
        return [self._media_row_to_dict(r) for r in rows]

    def update_media(self, asset_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        allowed_str = ("label", "category", "tags", "source_type", "source_url", "license_note", "rights_status", "orientation")
        allowed_bool = ("has_human", "consent_verified", "is_active")
        updates: list[str] = []
        params: list[Any] = []
        for k in allowed_str:
            if k in patch and patch[k] is not None:
                updates.append(f"{k} = ?")
                params.append(str(patch[k]).strip())
        for k in allowed_bool:
            if k in patch and patch[k] is not None:
                updates.append(f"{k} = ?")
                params.append(1 if patch[k] else 0)
        if not updates:
            existing = self.get_media(asset_id)
            if not existing:
                raise KeyError(asset_id)
            return existing
        updates.append("updated_at = ?")
        params.append(utc_now_iso())
        params.append(asset_id)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE media_assets SET {', '.join(updates)} WHERE asset_id = ?", params
            )
            if cur.rowcount == 0:
                raise KeyError(asset_id)
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM media_assets WHERE asset_id = ?", (asset_id,)
            ).fetchone()
        return self._media_row_to_dict(row) if row else {}

    def seed_default_media(self) -> int:
        """Idempotently catalogue verified built-in assets and retire legacy AI-human photos."""
        defaults: list[dict[str, Any]] = [
            # Verified non-human backgrounds & textures
            {
                "asset_id": "MED-BG-GRAFFITI",
                "filename": "media/white_graffiti.webp",
                "label": "White UNLXCK Micro-Graffiti Backdrop",
                "category": "texture_bg",
                "tags": "white,concrete,graffiti,t4,product,backdrop",
                "source_type": "generated_nonhuman",
                "license_note": "Approved non-human brand texture.",
                "rights_status": "verified",
                "has_human": False,
                "consent_verified": True,
                "orientation": "portrait_4_5",
                "is_active": True,
            },
            {
                "asset_id": "MED-BG-RINGSIDE",
                "filename": "ringside.webp",
                "label": "[RETIRED AUTO] Empty Ringside (Legacy)",
                "category": "photo_scene",
                "tags": "boxing,ring,legacy,retired",
                "source_type": "first_party",
                "license_note": "Retired from automatic selection per founder direction. Available only for historical posts.",
                "rights_status": "retired",
                "has_human": False,
                "consent_verified": True,
                "orientation": "landscape",
                "is_active": False,
            },
            # Verified UNLXCK Coach Workspace UI screenshots
            {"asset_id": "MED-UI-C-ALERTS", "filename": "coach-tour/alerts.webp", "label": "Coach UI — Alerts & Triage", "category": "ui_coach", "tags": "coach,alerts,triage,overview,roster", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-C-BUILD", "filename": "coach-tour/build.webp", "label": "Coach UI — Plan Builder (Copy/Move/Duplicate)", "category": "ui_coach", "tags": "coach,planner,build,copy,duplicate,week,sc,technical", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-C-CHAT", "filename": "coach-tour/chat.webp", "label": "Coach UI — Session-Linked Chat", "category": "ui_coach", "tags": "coach,chat,sparring,feedback", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-C-FEEDBACK", "filename": "coach-tour/feedback.webp", "label": "Coach UI — Coach Notes & Feedback", "category": "ui_coach", "tags": "coach,feedback,notes,adjust", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-C-IMPORT", "filename": "coach-tour/import.webp", "label": "Coach UI — Import PDF/Doc/Screenshot", "category": "ui_coach", "tags": "coach,import,pdf,programme,draft", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-C-WEIGHT", "filename": "coach-tour/weight.webp", "label": "Coach UI — Fight Weight Trend", "category": "ui_coach", "tags": "coach,weight,cut,trend,safety", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-C-WORKLOAD", "filename": "coach-tour/workload.webp", "label": "Coach UI — Weekly Workload & RPE", "category": "ui_coach", "tags": "coach,workload,rpe,sunday,rounds", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-C-LAPTOP", "filename": "coach-laptop-calendar-2200.webp", "label": "Coach UI — Laptop Calendar (HD)", "category": "ui_coach", "tags": "coach,laptop,calendar,roster,landscape", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "landscape", "is_active": True},
            # Verified UNLXCK Fighter UI screenshots
            {"asset_id": "MED-UI-F-CAMP", "filename": "tour/camp.webp", "label": "Fighter UI — Camp Block & Safety Priority", "category": "ui_fighter", "tags": "fighter,camp,week,baseline,safety", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-F-INJURY", "filename": "tour/injury.webp", "label": "Fighter UI — Injury Body Map (Right Hip)", "category": "ui_fighter", "tags": "fighter,injury,hip,knock,body,recovery", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-F-IQ", "filename": "tour/iq.webp", "label": "[IN-APP EXCLUSIVE] Fighter UI — UNLXCK / IQ", "category": "ui_fighter", "tags": "fighter,iq,in_app_exclusive,retired", "source_type": "first_party", "license_note": "UNLXCK IQ is an exclusive in-app feature — retired from social generation.", "rights_status": "retired", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": False},
            {"asset_id": "MED-UI-F-ROUNDS", "filename": "tour/rounds.webp", "label": "Fighter UI — Round Timer", "category": "ui_fighter", "tags": "fighter,rounds,timer,taper", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-F-SETS", "filename": "tour/sets.webp", "label": "Fighter UI — Live Rest Timer & Set Logger", "category": "ui_fighter", "tags": "fighter,sets,rest,timer,rpe,squat,sc", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-F-SPARRING", "filename": "tour/sparring.webp", "label": "Fighter UI — 15s Sparring Log", "category": "ui_fighter", "tags": "fighter,sparring,log,cue,head_contact", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            {"asset_id": "MED-UI-F-WEIGHT", "filename": "tour/weight.webp", "label": "Fighter UI — Fight Weight Log", "category": "ui_fighter", "tags": "fighter,weight,cut,log", "source_type": "first_party", "license_note": "Live UNLXCK sample UI.", "rights_status": "verified", "has_human": False, "consent_verified": True, "orientation": "portrait_9_16", "is_active": True},
            # Legacy AI-generated human photos — retired from active picker, preserved on disk for historical renders
            {"asset_id": "MED-RET-COACH", "filename": "media/coach_corner.webp", "label": "[RETIRED AI] Coach & Fighter Corner", "category": "photo_human", "tags": "legacy,ai,retired,replace", "source_type": "legacy_ai_human", "license_note": "AI-generated human — retired per policy. Replace with real photo.", "rights_status": "retired", "has_human": True, "consent_verified": False, "orientation": "portrait_4_5", "is_active": False},
            {"asset_id": "MED-RET-COMBAT-SC", "filename": "media/combat_sc.webp", "label": "[RETIRED AI] Med Ball Slam", "category": "photo_human", "tags": "legacy,ai,retired,replace", "source_type": "legacy_ai_human", "license_note": "AI-generated human — retired per policy. Replace with real photo.", "rights_status": "retired", "has_human": True, "consent_verified": False, "orientation": "portrait_4_5", "is_active": False},
            {"asset_id": "MED-RET-EDITORIAL", "filename": "media/editorial_bw.webp", "label": "[RETIRED AI] Editorial B&W Ring", "category": "photo_human", "tags": "legacy,ai,retired,replace", "source_type": "legacy_ai_human", "license_note": "AI-generated human — retired per policy. Replace with real photo.", "rights_status": "retired", "has_human": True, "consent_verified": False, "orientation": "portrait_4_5", "is_active": False},
            {"asset_id": "MED-RET-MITTS", "filename": "media/mitts_action.webp", "label": "[RETIRED AI] Mitts Action", "category": "photo_human", "tags": "legacy,ai,retired,replace", "source_type": "legacy_ai_human", "license_note": "AI-generated human — retired per policy. Replace with real photo.", "rights_status": "retired", "has_human": True, "consent_verified": False, "orientation": "portrait_4_5", "is_active": False},
            {"asset_id": "MED-RET-SPARRING", "filename": "media/sparring_ring.webp", "label": "[RETIRED AI] Sparring Ring", "category": "photo_human", "tags": "legacy,ai,retired,replace", "source_type": "legacy_ai_human", "license_note": "AI-generated human — retired per policy. Replace with real photo.", "rights_status": "retired", "has_human": True, "consent_verified": False, "orientation": "portrait_4_5", "is_active": False},
            {"asset_id": "MED-RET-WRAPS", "filename": "media/wraps_closeup.webp", "label": "[RETIRED AI] Hands Wrapping", "category": "photo_human", "tags": "legacy,ai,retired,replace", "source_type": "legacy_ai_human", "license_note": "AI-generated human — retired per policy. Replace with real photo.", "rights_status": "retired", "has_human": True, "consent_verified": False, "orientation": "portrait_4_5", "is_active": False},
        ]
        added = 0
        with self._lock:
            existing_ids = {
                r["asset_id"] for r in self._conn.execute("SELECT asset_id FROM media_assets").fetchall()
            }
        for item in defaults:
            if item["asset_id"] not in existing_ids:
                self.upsert_media(item)
                added += 1
        with self._lock:
            self._conn.execute(
                "UPDATE media_assets SET is_active = 0, rights_status = 'retired' "
                "WHERE asset_id IN ('MED-BG-RINGSIDE', 'MED-UI-F-IQ') AND is_active = 1"
            )
            self._conn.commit()
        return added

    def has_week_posts(self, week_key: str) -> list[str]:
        """Return existing content_ids already generated for week_key (prevents duplicate weekly runs)."""
        wk = str(week_key or "").strip()
        if not wk:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT content_id FROM posts WHERE week_key = ? ORDER BY content_id ASC",
                (wk,),
            ).fetchall()
        return [str(r["content_id"]) for r in rows]

    def log_generation(
        self,
        *,
        run_type: str,
        week_key: str = "",
        provider: str = "",
        model: str = "",
        input_tokens: int = 0,
        output_tokens: int = 0,
        search_queries: int = 0,
        estimated_usd: float = 0.0,
        status: str = "ok",
        detail: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO generation_log (
                    run_type, week_key, provider, model, input_tokens, output_tokens,
                    search_queries, estimated_usd, status, detail, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_type,
                    week_key,
                    provider,
                    model,
                    int(input_tokens or 0),
                    int(output_tokens or 0),
                    int(search_queries or 0),
                    float(estimated_usd or 0.0),
                    status,
                    str(detail or "")[:1000],
                    now,
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM generation_log WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return dict(row) if row else {}

    def list_generation_logs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM generation_log ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(r) for r in rows]

    def list_recent_feedback(self, limit: int = 12) -> list[dict[str, Any]]:
        """Collect recent approvals, rejections, reviewer notes, and edits for the generator learning loop."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT content_id, hook, pillar, status, reviewer_note, objective,
                       reach_72h, shares_72h, saves_72h, follows_72h,
                       coach_visits_72h, coach_dms_72h, demos_booked, updated_at
                FROM posts
                WHERE status IN ('approved', 'rejected', 'published') OR reviewer_note != ''
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def attach_reel(self, content_id: str, reel_filename: str, reel_sha256: str) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            if not self.get_post(content_id):
                raise KeyError(f"Unknown content_id: {content_id}")
            self._conn.execute(
                "UPDATE posts SET reel_filename = ?, reel_sha256 = ?, updated_at = ? WHERE content_id = ?",
                (reel_filename, reel_sha256, now, content_id),
            )
            self._log(content_id, "reel_attached", f"sha256={reel_sha256[:12]}")
            self._conn.commit()
        out = self.get_post(content_id)
        assert out is not None
        return out

    def update_metrics(self, content_id: str, metrics: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if not self.get_post(content_id):
                raise KeyError(f"Unknown content_id: {content_id}")

            cols: list[str] = []
            vals: list[Any] = []
            for field in INT_METRIC_FIELDS:
                if field in metrics:
                    cols.append(f"{field} = ?")
                    vals.append(_parse_nullable_int(metrics[field]))
            for field in FLOAT_METRIC_FIELDS:
                if field in metrics:
                    cols.append(f"{field} = ?")
                    vals.append(_parse_nullable_float(metrics[field]))

            for str_field in ("media_id", "permalink", "publish_timestamp"):
                if str_field in metrics:
                    cols.append(f"{str_field} = ?")
                    v = str(metrics[str_field]).strip() if metrics[str_field] is not None else ""
                    vals.append(v or None)

            if cols:
                cols.append("updated_at = ?")
                vals.append(utc_now_iso())
                vals.append(content_id)
                self._conn.execute(
                    f"UPDATE posts SET {', '.join(cols)} WHERE content_id = ?",
                    vals,
                )
                self._log(content_id, "metrics_updated")
                self._conn.commit()

        out = self.get_post(content_id)
        assert out is not None
        return out

    def export_insights_csv(self) -> str:
        posts = self.list_posts()
        headers = [
            "content_id",
            "format",
            "post_type",
            "commercial_lens",
            "status",
            "hook",
            "publish_timestamp",
            "media_id",
            *ALL_METRIC_FIELDS,
            "follows_per_1k_views_24h",
            "shares_per_1k_reach_24h",
            "follows_per_1k_views_72h",
            "shares_per_1k_reach_72h",
        ]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        for p in posts:
            writer.writerow(["" if p.get(h) is None else p.get(h) for h in headers])
        return buf.getvalue()

    def import_insights_csv(self, csv_text: str) -> int:
        reader = csv.DictReader(io.StringIO(csv_text))
        updated = 0
        for row in reader:
            cid = (row.get("content_id") or "").strip()
            if not cid or not self.get_post(cid):
                continue
            patch: dict[str, Any] = {}
            for k in (*ALL_METRIC_FIELDS, "media_id", "publish_timestamp"):
                if k in row:
                    patch[k] = row[k]
            self.update_metrics(cid, patch)
            updated += 1
        return updated

    def summary_counts(self) -> dict[str, Any]:
        posts = self.list_posts()
        by_status = {s: 0 for s in VALID_STATUSES}
        coach_visits = 0
        coach_dms = 0
        demos = 0
        for p in posts:
            st = p["status"]
            by_status[st] = by_status.get(st, 0) + 1
            if p["coach_visits_72h"] is not None:
                coach_visits += p["coach_visits_72h"]
            elif p["coach_visits_24h"] is not None:
                coach_visits += p["coach_visits_24h"]
            if p["coach_dms_72h"] is not None:
                coach_dms += p["coach_dms_72h"]
            elif p["coach_dms_24h"] is not None:
                coach_dms += p["coach_dms_24h"]
            if p["demos_booked"] is not None:
                demos += p["demos_booked"]
        return {
            "total": len(posts),
            "by_status": by_status,
            "coach_visits_total": coach_visits,
            "coach_dms_total": coach_dms,
            "demos_booked_total": demos,
        }

    def generate_weekly_report(self) -> str:
        posts = self.list_posts()
        counts = self.summary_counts()
        lines = [
            "# UNLXCK Content Production & Growth Report",
            "",
            f"Generated: `{utc_now_iso()}`",
            "",
            "## Pipeline Summary",
            "",
            f"- **Total Posts in Queue:** {counts['total']}",
            f"- **Ready for Review:** {counts['by_status']['ready_for_review']}",
            f"- **Approved:** {counts['by_status']['approved']}",
            f"- **Published:** {counts['by_status']['published']}",
            f"- **Drafts:** {counts['by_status']['draft']} · **Rejected:** {counts['by_status']['rejected']}",
            "",
            "## Commercial Funnel Signals (CONTENT OS)",
            "",
            f"- **Coach Profile Visits Logged:** {counts['coach_visits_total']}",
            f"- **Qualified Coach DMs:** {counts['coach_dms_total']}",
            f"- **Demos / Pilots Booked:** {counts['demos_booked_total']}",
            "",
            "## Published & Tracked Creatives (72h Window)",
            "",
            "| ID | Format | Hook | Status | Reach (72h) | Follows / 1k Views | Shares / 1k Reach | Sample Gate |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for p in posts:
            if p["status"] not in ("published", "approved") and p["reach_72h"] is None and p["reach_24h"] is None:
                continue
            reach = "—" if p["reach_72h"] is None else str(p["reach_72h"])
            fpk = "—" if p["follows_per_1k_views_72h"] is None else f"{p['follows_per_1k_views_72h']:.2f}"
            spk = "—" if p["shares_per_1k_reach_72h"] is None else f"{p['shares_per_1k_reach_72h']:.2f}"
            if p["reach_72h"] is None:
                gate = "Pending 72h"
            elif p["reach_72h"] < REACH_COMPARISON_THRESHOLD:
                gate = f"<{REACH_COMPARISON_THRESHOLD} reach (hold)"
            else:
                gate = "Comparable"
            lines.append(
                f"| `{p['content_id']}` | {p['format']} | {p['hook']} | {p['status']} | {reach} | {fpk} | {spk} | {gate} |"
            )
        lines.append("")
        return "\n".join(lines)
