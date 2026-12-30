"""Sequential, single-worker render queue for IONOS VPS resource safety.

Guarantees:
- Only one headless Chromium process runs at a time (1 CPU / 2 GB RAM safe).
- Unchanged posts are skipped automatically using a canonical SHA-256 hash.
- Duplicate enqueues for the same content_id coalesce.
- Status (`queued`, `rendering`, `done`, `skipped`, `error`) and error details
  are persisted in the existing SQLite `posts` table and exposed to the dashboard.
"""

from __future__ import annotations

import hashlib
import json
import queue
import threading
from pathlib import Path
from typing import Any

from content.db import ContentStore
from content.renderer import render_post_package


def compute_render_hash(post: dict[str, Any]) -> str:
    """Canonical SHA-256 fingerprint of all fields that affect rendered outputs."""
    payload = {
        "post_type": post.get("post_type") or "single",
        "format": post.get("format") or "",
        "slides": post.get("slides") or [],
        "caption": post.get("caption") or "",
        "script": post.get("script") or "",
        "poll_question": post.get("poll_question") or "",
        "poll_options": post.get("poll_options") or [],
        "reel_filename": post.get("reel_filename") or "",
        "reel_sha256": post.get("reel_sha256") or "",
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def outputs_exist(post: dict[str, Any], data_dir: Path) -> bool:
    pkg_dir = Path(data_dir) / "packages" / str(post["content_id"])
    if not pkg_dir.is_dir():
        return False
    slides = post.get("slides") or []
    if not slides:
        return False
    for idx in range(1, len(slides) + 1):
        if not (pkg_dir / f"slide_{idx:02d}.png").is_file():
            return False
    if post.get("post_type") == "reel" and not (pkg_dir / "reel_cover.png").is_file():
        return False
    return True


class RenderWorker:
    def __init__(
        self,
        store: ContentStore,
        data_dir: Path,
        chrome_bin: str | None = None,
        *,
        auto_start: bool = True,
    ) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.chrome_bin = chrome_bin
        self._jobs: queue.Queue[tuple[str, bool]] = queue.Queue()
        self._state_lock = threading.Lock()
        self._render_lock = threading.Lock()
        self._pending: dict[str, bool] = {}  # content_id -> force
        self._active_id: str | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        if auto_start:
            self.start()

    def start(self) -> None:
        with self._state_lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="unlxck-render-worker", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        self._jobs.put(("", False))
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def needs_render(self, post: dict[str, Any]) -> bool:
        expected_hash = compute_render_hash(post)
        if post.get("render_hash") != expected_hash:
            return True
        if not outputs_exist(post, self.data_dir):
            return True
        return False

    def enqueue(self, content_id: str, *, force: bool = False) -> str:
        """Queue a post for sequential rendering. Returns 'queued', 'skipped', or 'already_queued'."""
        post = self.store.get_post(content_id)
        if not post:
            raise KeyError(f"Unknown content_id: {content_id}")

        if not force and not self.needs_render(post):
            self.store.set_render_state(
                content_id,
                status="skipped",
                error="",
                render_hash=compute_render_hash(post),
            )
            return "skipped"

        with self._state_lock:
            if content_id in self._pending:
                if force:
                    self._pending[content_id] = True
                return "already_queued"
            self._pending[content_id] = force

        self.store.set_render_state(content_id, status="queued", error="")
        self._jobs.put((content_id, force))
        return "queued"

    def enqueue_missing(self) -> dict[str, Any]:
        queued: list[str] = []
        skipped: list[str] = []
        for post in self.store.list_posts():
            cid = post["content_id"]
            res = self.enqueue(cid, force=False)
            if res in ("queued", "already_queued"):
                queued.append(cid)
            else:
                skipped.append(cid)
        return {"queued": queued, "skipped": skipped, "count": len(queued)}

    def render_sync(self, content_id: str, *, force: bool = False) -> dict[str, Any]:
        """Render sequentially right now (holding the same lock as the background worker)."""
        with self._render_lock:
            return self._execute_render(content_id, force=force)

    def _execute_render(self, content_id: str, *, force: bool = False) -> dict[str, Any]:
        post = self.store.get_post(content_id)
        if not post:
            return {"content_id": content_id, "status": "error", "error": "Post not found."}

        current_hash = compute_render_hash(post)
        if not force and post.get("render_hash") == current_hash and outputs_exist(post, self.data_dir):
            self.store.set_render_state(content_id, status="skipped", error="", render_hash=current_hash)
            return {"content_id": content_id, "status": "skipped", "manifest": None}

        with self._state_lock:
            self._active_id = content_id
        self.store.set_render_state(content_id, status="rendering", error="")

        try:
            manifest = render_post_package(post, self.data_dir, chrome_bin=self.chrome_bin)
            # Re-check in case post changed while rendering
            self.store.mark_rendered(content_id, render_hash=current_hash)
            return {"content_id": content_id, "status": "done", "manifest": manifest}
        except Exception as exc:
            err_msg = str(exc)[-500:]
            self.store.set_render_state(content_id, status="error", error=err_msg)
            return {"content_id": content_id, "status": "error", "error": err_msg}
        finally:
            with self._state_lock:
                if self._active_id == content_id:
                    self._active_id = None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                content_id, initial_force = self._jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            if not content_id:
                continue
            with self._state_lock:
                force = self._pending.pop(content_id, initial_force) or initial_force
            with self._render_lock:
                self._execute_render(content_id, force=force)

    def status_snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            active_id = self._active_id
            queued_ids = list(self._pending.keys())
        counts = {"queued": 0, "rendering": 0, "done": 0, "skipped": 0, "error": 0, "idle": 0}
        errors: list[dict[str, str]] = []
        for p in self.store.list_posts():
            st = str(p.get("render_status") or "idle")
            counts[st] = counts.get(st, 0) + 1
            if st == "error":
                errors.append(
                    {
                        "content_id": p["content_id"],
                        "error": str(p.get("render_error") or "Unknown render error"),
                    }
                )
        return {
            "active_id": active_id,
            "queued_ids": queued_ids,
            "busy": bool(active_id or queued_ids),
            "counts": counts,
            "errors": errors,
        }
