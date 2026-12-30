"""Lightweight, dependency-free HTTP server for the UNLXCK private content dashboard.

Uses Python's built-in ThreadingHTTPServer + ContentStore (SQLite) + headless Chromium.
Supports cookie + CSRF authentication, live carousel/Reel preview (with HTTP Range
streaming for iOS/Android Safari video playback), inline edits + regeneration,
approve/reject workflow, ZIP package downloads, and 24h/72h performance tracking.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from content.auth import COOKIE_NAME, SESSION_TTL_SECONDS, DashboardAuth
from content.db import ContentStore
from content.generator import MODEL_CATALOG, generate_week, regenerate_part
from content.history import find_similar_posts
from content.media_discovery import discover_external_images
from content.notion_sync import sync_strategy_from_notion
from content.render_queue import RenderWorker, compute_render_hash
from content.renderer import build_package_zip_bytes, render_post_package
from content.templates import BRAND_DIR, CONTENT_DIR, FONTS_DIR, MEDIA_DIR, resolve_asset_file

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SAFE_ASSET_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_BYTES = 180 * 1024 * 1024  # 180 MB for raw 1080p Reels
MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB for library photos/images


def _detect_image_ext(raw: bytes) -> str | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if raw.startswith(b"RIFF") and len(raw) >= 12 and raw[8:12] == b"WEBP":
        return ".webp"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    return None


def _is_safe_public_url(url: str) -> tuple[bool, str]:
    import ipaddress
    import socket

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False, "Only http:// and https:// image URLs are supported."
    host = parsed.hostname.strip().lower()
    if host in ("localhost", "localhost.localdomain"):
        return False, "Localhost URLs are not allowed."
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        return False, "Could not resolve image host."
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False, "Invalid resolved IP address."
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False, "Private or internal network URLs are not allowed."
    return True, ""


def _safe_media_filename(raw_name: str, ext: str) -> str:
    import secrets

    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(raw_name or "image").stem).strip("-").lower()[:48]
    if not stem:
        stem = "image"
    return f"{stem}-{secrets.token_hex(3)}{ext}"


def list_available_images(uploads_dir: Path) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if uploads_dir.is_dir():
        for p in sorted(uploads_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                items.append({"value": p.name, "label": f"Uploaded · {p.name}"})
    if MEDIA_DIR.is_dir():
        for p in sorted(MEDIA_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                items.append({"value": f"media/{p.name}", "label": f"Combat Media · {p.name}"})
    if BRAND_DIR.is_dir():
        for sub in ("coach-tour", "tour", ""):
            folder = BRAND_DIR / sub if sub else BRAND_DIR
            if not folder.is_dir():
                continue
            for p in sorted(folder.iterdir()):
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    rel = f"{sub}/{p.name}" if sub else p.name
                    items.append({"value": rel, "label": f"App UI · {rel}"})
    return items


def enrich_post_assets(post: dict[str, Any], data_dir: Path) -> dict[str, Any]:
    out = dict(post)
    pkg_dir = data_dir / "packages" / post["content_id"]
    slides_rendered: list[str] = []
    if pkg_dir.is_dir():
        slides_rendered = sorted(p.name for p in pkg_dir.glob("slide_*.png"))
    out["rendered_slides"] = slides_rendered
    out["has_render"] = len(slides_rendered) == len(post.get("slides") or []) and len(slides_rendered) > 0
    out["has_reel_cover"] = (pkg_dir / "reel_cover.png").is_file()
    out["needs_rerender"] = (not out["has_render"]) or (
        post.get("post_type") == "reel" and not out["has_reel_cover"]
    ) or (bool(post.get("render_hash")) and post.get("render_hash") != compute_render_hash(post))
    reel_video_file = None
    if post.get("reel_filename"):
        rf = data_dir / "reels" / Path(post["reel_filename"]).name
        if rf.is_file():
            reel_video_file = rf.name
    out["reel_video_file"] = reel_video_file
    return out


class ContentHTTPServer(ThreadingHTTPServer):
    def __init__(
        self,
        server_address: tuple[str, int],
        store: ContentStore,
        data_dir: Path,
        auth: DashboardAuth,
        chrome_bin: str | None = None,
        auto_render: bool = True,
        notion_client: Any | None = None,
    ) -> None:
        super().__init__(server_address, ContentRequestHandler)
        self.store = store
        self.data_dir = Path(data_dir)
        self.auth = auth
        self.chrome_bin = chrome_bin
        self.notion_client = notion_client
        (self.data_dir / "packages").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "reels").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "uploads").mkdir(parents=True, exist_ok=True)
        self.render_worker = RenderWorker(
            store=self.store,
            data_dir=self.data_dir,
            chrome_bin=self.chrome_bin,
            auto_start=auto_render,
        )

    def server_close(self) -> None:
        if hasattr(self, "render_worker") and self.render_worker:
            self.render_worker.stop()
        super().server_close()


class ContentRequestHandler(BaseHTTPRequestHandler):
    server: ContentHTTPServer

    def log_message(self, fmt: str, *args: Any) -> None:
        # Quiet structured single-line log without leaking cookies or query tokens
        return

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        return xff or (self.client_address[0] if self.client_address else "unknown")

    def _is_secure(self) -> bool:
        if os.environ.get("CONTENT_COOKIE_SECURE", "").strip() == "1":
            return True
        return self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'",
        )

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _serve_file_with_range(
        self, file_path: Path, content_type: str, download_filename: str | None = None
    ) -> None:
        size = file_path.stat().st_size
        disp = f'attachment; filename="{download_filename}"' if download_filename else None
        range_hdr = None if download_filename else self.headers.get("Range")
        if range_hdr and range_hdr.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", range_hdr)
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = int(m.group(2)) if m.group(2) else size - 1
                end = min(end, size - 1)
                if start <= end and start < size:
                    length = end - start + 1
                    self.send_response(HTTPStatus.PARTIAL_CONTENT)
                    self._send_security_headers()
                    self.send_header("Content-Type", content_type)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.send_header("Content-Length", str(length))
                    self.end_headers()
                    with open(file_path, "rb") as f:
                        f.seek(start)
                        remaining = length
                        while remaining > 0:
                            chunk = f.read(min(65536, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                    return

        self.send_response(HTTPStatus.OK)
        self._send_security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(size))
        if disp:
            self.send_header("Content-Disposition", disp)
        self.end_headers()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                self.wfile.write(chunk)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        if length > MAX_JSON_BYTES:
            raise ValueError("JSON payload exceeds 2 MB limit.")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object.")
        return data

    def _require_auth(self, require_csrf: bool = False) -> str | None:
        """Return csrf_token (or 'basic') when authorized, otherwise send 401/403 and return None."""
        auth = self.server.auth
        token = auth.extract_cookie_token(self.headers.get("Cookie"))
        csrf = auth.verify_session_token(token)
        if csrf:
            if require_csrf:
                sent_csrf = self.headers.get("X-CSRF-Token", "")
                if not sent_csrf or sent_csrf != csrf:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid or missing CSRF token."})
                    return None
            return csrf

        if auth.check_basic_auth(self.headers.get("Authorization")):
            return "basic"

        self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Authentication required."})
        return None

    # ------------------------------------------------------------------
    # GET ROUTES
    # ------------------------------------------------------------------
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/health":
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        if path == "/":
            ui_html = (CONTENT_DIR / "ui.html").read_bytes()
            self._send_bytes(HTTPStatus.OK, ui_html, "text/html; charset=utf-8")
            return

        if path.startswith("/fonts/"):
            fname = path.removeprefix("/fonts/")
            if not SAFE_ASSET_RE.match(fname):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid font name."})
                return
            fpath = (FONTS_DIR / fname).resolve()
            if not fpath.is_relative_to(FONTS_DIR.resolve()) or not fpath.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Font not found."})
                return
            self._send_bytes(HTTPStatus.OK, fpath.read_bytes(), "font/woff2")
            return

        if path == "/api/session":
            token = self.server.auth.extract_cookie_token(self.headers.get("Cookie"))
            csrf = self.server.auth.verify_session_token(token)
            if csrf:
                self._send_json(HTTPStatus.OK, {"authenticated": True, "csrf_token": csrf})
            else:
                self._send_json(HTTPStatus.OK, {"authenticated": False})
            return

        # All endpoints below require authentication
        if not self._require_auth(require_csrf=False):
            return

        if path == "/api/posts":
            posts = [
                enrich_post_assets(p, self.server.data_dir)
                for p in self.server.store.list_posts()
            ]
            self._send_json(
                HTTPStatus.OK,
                {
                    "posts": posts,
                    "summary": self.server.store.summary_counts(),
                    "available_images": list_available_images(self.server.data_dir / "uploads"),
                    "render_queue": self.server.render_worker.status_snapshot(),
                    "strategy_count": len(self.server.store.list_strategy_docs()),
                },
            )
            return

        if path == "/api/render/status":
            self._send_json(HTTPStatus.OK, self.server.render_worker.status_snapshot())
            return

        if path == "/api/strategy":
            self._send_json(HTTPStatus.OK, {"docs": self.server.store.list_strategy_docs()})
            return

        if path == "/api/history":
            self._send_json(HTTPStatus.OK, {"history": self.server.store.list_content_history()})
            return

        if path == "/api/media":
            from urllib.parse import parse_qs

            qs = parse_qs(parsed.query)
            category = (qs.get("category") or [None])[0]
            q = (qs.get("q") or [None])[0]
            include_retired = (qs.get("include_retired") or ["0"])[0] == "1"
            assets = self.server.store.list_media(
                category=category, q=q, include_retired=include_retired
            )
            self._send_json(HTTPStatus.OK, {"media": assets})
            return

        m_media_file = re.match(r"^/api/media/([A-Za-z0-9_-]{1,64})/file$", path)
        if m_media_file:
            asset = self.server.store.get_media(m_media_file.group(1))
            if not asset:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Media asset not found."})
                return
            fpath = resolve_asset_file(asset["filename"], self.server.data_dir / "uploads")
            if not fpath.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Media file missing on disk."})
                return
            ctype = mimetypes.guess_type(fpath.name)[0] or "application/octet-stream"
            self._serve_file_with_range(fpath, ctype)
            return

        if path == "/api/generate/logs":
            self._send_json(
                HTTPStatus.OK,
                {
                    "logs": self.server.store.list_generation_logs(limit=30),
                    "models": MODEL_CATALOG,
                },
            )
            return

        if path == "/api/export/report.md":
            md = self.server.store.generate_weekly_report().encode("utf-8")
            self._send_bytes(
                HTTPStatus.OK,
                md,
                "text/markdown; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="unlxck-weekly-report.md"'},
            )
            return

        if path == "/api/export/insights.csv":
            csv_bytes = self.server.store.export_insights_csv().encode("utf-8")
            self._send_bytes(
                HTTPStatus.OK,
                csv_bytes,
                "text/csv; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="unlxck-insights.csv"'},
            )
            return

        m_zip = re.match(r"^/api/posts/([A-Za-z0-9_-]{1,64})/download\.zip$", path)
        if m_zip:
            cid = m_zip.group(1)
            post = self.server.store.get_post(cid)
            if not post:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Post not found."})
                return
            pkg_dir = self.server.data_dir / "packages" / cid
            if not pkg_dir.is_dir() or not list(pkg_dir.glob("slide_*.png")):
                render_post_package(post, self.server.data_dir, chrome_bin=self.server.chrome_bin)
                self.server.store.mark_rendered(cid)
            zbytes = build_package_zip_bytes(cid, self.server.data_dir)
            self._send_bytes(
                HTTPStatus.OK,
                zbytes,
                "application/zip",
                {"Content-Disposition": f'attachment; filename="{cid}.zip"'},
            )
            return

        m_asset = re.match(r"^/api/posts/([A-Za-z0-9_-]{1,64})/asset/([A-Za-z0-9._-]{1,120})$", path)
        if m_asset:
            from urllib.parse import parse_qs

            cid, fname = m_asset.group(1), m_asset.group(2)
            want_download = parse_qs(parsed.query).get("download", ["0"])[0] == "1"
            post = self.server.store.get_post(cid)
            if not post:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Post not found."})
                return
            if fname.startswith("reel_video:"):
                return
            # Check reels dir if requesting attached raw video
            if post.get("reel_filename") and fname == Path(post["reel_filename"]).name:
                vpath = (self.server.data_dir / "reels" / fname).resolve()
                if vpath.is_relative_to((self.server.data_dir / "reels").resolve()) and vpath.is_file():
                    ctype = mimetypes.guess_type(vpath.name)[0] or "video/mp4"
                    dl_name = f"{cid}{vpath.suffix}" if want_download else None
                    self._serve_file_with_range(vpath, ctype, download_filename=dl_name)
                    return

            pkg_dir = (self.server.data_dir / "packages" / cid).resolve()
            fpath = (pkg_dir / fname).resolve()
            if not fpath.is_relative_to(pkg_dir) or not fpath.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Asset not found."})
                return
            ctype = mimetypes.guess_type(fpath.name)[0] or "application/octet-stream"
            dl_name = f"{cid}-{fpath.name}" if want_download else None
            self._serve_file_with_range(fpath, ctype, download_filename=dl_name)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    # ------------------------------------------------------------------
    # POST / PATCH ROUTES
    # ------------------------------------------------------------------
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/api/login":
            ip = self._client_ip()
            if self.server.auth.is_rate_limited(ip):
                self._send_json(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    {"error": "Too many failed login attempts. Try again in 10 minutes."},
                )
                return
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if not self.server.auth.check_password(str(body.get("password") or "")):
                self.server.auth.record_failure(ip)
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid password."})
                return

            self.server.auth.clear_failures(ip)
            token = self.server.auth.issue_session_token()
            csrf = self.server.auth.verify_session_token(token)
            cookie_flags = [
                f"{COOKIE_NAME}={token}",
                "HttpOnly",
                "SameSite=Strict",
                "Path=/",
                f"Max-Age={SESSION_TTL_SECONDS}",
            ]
            if self._is_secure():
                cookie_flags.append("Secure")
            self._send_json(
                HTTPStatus.OK,
                {"authenticated": True, "csrf_token": csrf},
                {"Set-Cookie": "; ".join(cookie_flags)},
            )
            return

        if path == "/api/logout":
            cookie_flags = [
                f"{COOKIE_NAME}=deleted",
                "HttpOnly",
                "SameSite=Strict",
                "Path=/",
                "Max-Age=0",
            ]
            if self._is_secure():
                cookie_flags.append("Secure")
            self._send_json(HTTPStatus.OK, {"ok": True}, {"Set-Cookie": "; ".join(cookie_flags)})
            return

        if not self._require_auth(require_csrf=True):
            return

        try:
            if path == "/api/strategy/sync":
                result = sync_strategy_from_notion(
                    self.server.store, notion=self.server.notion_client
                )
                self._send_json(
                    HTTPStatus.OK,
                    {**result, "docs": self.server.store.list_strategy_docs()},
                )
                return

            if path == "/api/history/check":
                payload = self._read_json()
                exclude_id = payload.get("exclude_content_id")
                matches = find_similar_posts(
                    payload,
                    self.server.store.list_posts(),
                    exclude_content_id=str(exclude_id) if exclude_id else None,
                )
                self._send_json(
                    HTTPStatus.OK,
                    {"matches": matches, "has_conflict": bool(matches)},
                )
                return

            if path == "/api/media/upload":
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    length = 0
                if length <= 0 or length > MAX_IMAGE_BYTES:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": f"Image size must be between 1 byte and {MAX_IMAGE_BYTES // (1024 * 1024)} MB."},
                    )
                    return
                raw = self.rfile.read(length)
                ext = _detect_image_ext(raw)
                if not ext:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Unsupported image format. Upload PNG, JPG, WebP, or GIF."},
                    )
                    return
                raw_name = unquote(self.headers.get("X-Filename") or "upload")
                safe_name = _safe_media_filename(raw_name, ext)
                media_dir = (self.server.data_dir / "media").resolve()
                media_dir.mkdir(parents=True, exist_ok=True)
                dest = media_dir / safe_name
                dest.write_bytes(raw)
                asset = self.server.store.upsert_media(
                    {
                        "filename": f"library/{safe_name}",
                        "label": unquote(self.headers.get("X-Label") or Path(raw_name).stem),
                        "category": unquote(self.headers.get("X-Category") or "photo_scene"),
                        "tags": unquote(self.headers.get("X-Tags") or ""),
                        "source_type": unquote(self.headers.get("X-Source-Type") or "upload"),
                        "source_url": unquote(self.headers.get("X-Source-Url") or ""),
                        "license_note": unquote(self.headers.get("X-License-Note") or "Uploaded manually from dashboard."),
                        "rights_status": unquote(self.headers.get("X-Rights-Status") or "review_required"),
                        "has_human": (self.headers.get("X-Has-Human") or "0") == "1",
                        "consent_verified": (self.headers.get("X-Consent-Verified") or "0") == "1",
                        "is_active": True,
                    }
                )
                self._send_json(HTTPStatus.CREATED, {"asset": asset})
                return

            if path == "/api/media/import-url":
                import urllib.request

                payload = self._read_json()
                url = str(payload.get("url") or "").strip()
                ok, reason = _is_safe_public_url(url)
                if not ok:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": reason})
                    return
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "UNLXCK-ContentOS/1.0 (+https://unlxck.com)"},
                )
                try:
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        raw = resp.read(MAX_IMAGE_BYTES + 1)
                except Exception as exc:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": f"Could not download image from URL: {exc}"},
                    )
                    return
                if len(raw) > MAX_IMAGE_BYTES:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Remote image exceeds 20 MB limit."})
                    return
                ext = _detect_image_ext(raw)
                if not ext:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "URL did not return a direct PNG, JPG, WebP, or GIF image. Copy the direct image address."},
                    )
                    return
                url_name = Path(urlparse(url).path).name or "imported-image"
                safe_name = _safe_media_filename(url_name, ext)
                media_dir = (self.server.data_dir / "media").resolve()
                media_dir.mkdir(parents=True, exist_ok=True)
                (media_dir / safe_name).write_bytes(raw)

                host_low = (urlparse(url).hostname or "").lower()
                inferred_source = str(payload.get("source_type") or "").strip()
                if not inferred_source:
                    if "pinimg.com" in host_low or "pinterest" in host_low:
                        inferred_source = "pinterest"
                    elif "pexels.com" in host_low:
                        inferred_source = "pexels"
                    elif "unsplash.com" in host_low:
                        inferred_source = "unsplash"
                    elif "pixabay.com" in host_low:
                        inferred_source = "pixabay"
                    else:
                        inferred_source = "url_import"

                asset = self.server.store.upsert_media(
                    {
                        "filename": f"library/{safe_name}",
                        "label": str(payload.get("label") or Path(url_name).stem.replace("-", " ").replace("_", " ")),
                        "category": str(payload.get("category") or "photo_scene"),
                        "tags": str(payload.get("tags") or ""),
                        "source_type": inferred_source,
                        "source_url": str(payload.get("source_url") or url),
                        "license_note": str(payload.get("license_note") or "Imported via URL — verify usage rights before publishing."),
                        "rights_status": str(payload.get("rights_status") or "review_required"),
                        "has_human": bool(payload.get("has_human", False)),
                        "consent_verified": bool(payload.get("consent_verified", False)),
                        "is_active": True,
                    }
                )
                self._send_json(HTTPStatus.CREATED, {"asset": asset})
                return

            if path == "/api/media/discover":
                payload = self._read_json()
                query = str(payload.get("query") or "").strip()
                source = str(payload.get("source") or "all").strip()
                limit = int(payload.get("limit") or 8)
                data = discover_external_images(query, source=source, limit=max(1, min(12, limit)))
                self._send_json(HTTPStatus.OK, data)
                return

            if path == "/api/generate/week":
                payload = self._read_json()
                try:
                    res = generate_week(
                        self.server.store,
                        week_key=payload.get("week_key") or None,
                        provider=payload.get("provider") or None,
                        model=payload.get("model") or None,
                        include_story=bool(payload.get("include_story", True)),
                        research_queries=payload.get("research_queries") or None,
                        force=bool(payload.get("force", False)),
                    )
                except ValueError as exc:
                    status_code = HTTPStatus.CONFLICT if "already has generated posts" in str(exc) else HTTPStatus.BAD_REQUEST
                    self._send_json(status_code, {"error": str(exc)})
                    return
                for p in res["created"]:
                    self.server.render_worker.enqueue(p["content_id"], force=False)
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        **res,
                        "posts": [enrich_post_assets(p, self.server.data_dir) for p in res["created"]],
                        "summary": self.server.store.summary_counts(),
                        "render_queue": self.server.render_worker.status_snapshot(),
                    },
                )
                return

            m_regen_part = re.match(r"^/api/posts/([A-Za-z0-9_-]{1,64})/regenerate-part$", path)
            if m_regen_part:
                cid = m_regen_part.group(1)
                payload = self._read_json()
                target = str(payload.get("target") or "").strip()
                slide_idx = payload.get("slide_idx")
                instruction = str(payload.get("instruction") or "")
                res = regenerate_part(
                    self.server.store,
                    cid,
                    target=target,
                    slide_idx=int(slide_idx) if slide_idx is not None else None,
                    instruction=instruction,
                    provider=payload.get("provider") or None,
                    model=payload.get("model") or None,
                )
                if target in ("concept", "slide"):
                    self.server.render_worker.enqueue(cid, force=True)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "post": enrich_post_assets(res["post"], self.server.data_dir),
                        "usage": res["usage"],
                        "summary": self.server.store.summary_counts(),
                        "render_queue": self.server.render_worker.status_snapshot(),
                    },
                )
                return

            if path == "/api/posts":
                payload = self._read_json()
                allow_revisit = bool(payload.pop("allow_revisit", False))
                sync_render = bool(payload.pop("sync_render", False))
                render_now = bool(payload.pop("render_now", True))
                matches = find_similar_posts(payload, self.server.store.list_posts())
                if matches and not allow_revisit:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {
                            "error": "Similar or duplicate content already exists in history. Adjust the topic or confirm revisiting from a different angle.",
                            "similar_posts": matches,
                            "requires_revisit_confirmation": True,
                        },
                    )
                    return
                if matches and allow_revisit:
                    payload["similarity_override"] = True
                    if not payload.get("revisit_of"):
                        payload["revisit_of"] = matches[0]["content_id"]
                created = self.server.store.create_post(payload)
                if render_now:
                    if sync_render:
                        self.server.render_worker.render_sync(created["content_id"], force=True)
                    else:
                        self.server.render_worker.enqueue(created["content_id"], force=False)
                    created = self.server.store.get_post(created["content_id"]) or created
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "post": enrich_post_assets(created, self.server.data_dir),
                        "render_queue": self.server.render_worker.status_snapshot(),
                    },
                )
                return

            if path == "/api/render-missing":
                queued_res = self.server.render_worker.enqueue_missing()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        **queued_res,
                        "rendered": queued_res["queued"],  # backwards compatibility
                        "render_queue": self.server.render_worker.status_snapshot(),
                    },
                )
                return

            if path == "/api/uploads":
                raw_name = self.headers.get("X-Filename", "upload.webp")
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(raw_name).name)
                if Path(safe_name).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Only .png, .jpg, .jpeg, or .webp images are allowed."},
                    )
                    return
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0 or length > 20 * 1024 * 1024:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid image upload size."})
                    return
                data = self.rfile.read(length)
                dst = (self.server.data_dir / "uploads" / safe_name).resolve()
                dst.write_bytes(data)
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "filename": safe_name,
                        "available_images": list_available_images(self.server.data_dir / "uploads"),
                    },
                )
                return

            if path == "/api/import/insights.csv":
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0 or length > MAX_JSON_BYTES:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid CSV upload size."})
                    return
                csv_text = self.rfile.read(length).decode("utf-8")
                count = self.server.store.import_insights_csv(csv_text)
                self._send_json(HTTPStatus.OK, {"updated": count})
                return

            m_action = re.match(
                r"^/api/posts/([A-Za-z0-9_-]{1,64})/(status|render|metrics|reel)$", path
            )
            if m_action:
                cid, action = m_action.group(1), m_action.group(2)
                post = self.server.store.get_post(cid)
                if not post:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Post not found."})
                    return

                if action == "status":
                    body = self._read_json()
                    next_status = str(body.get("status") or "").strip().lower()
                    allow_revisit = bool(body.get("allow_revisit", False))
                    if (
                        next_status == "ready_for_review"
                        and post.get("status") != "ready_for_review"
                        and not allow_revisit
                        and not post.get("similarity_override")
                    ):
                        matches = find_similar_posts(
                            post,
                            self.server.store.list_posts(),
                            exclude_content_id=cid,
                        )
                        if matches:
                            self._send_json(
                                HTTPStatus.CONFLICT,
                                {
                                    "error": "Similar or duplicate content already exists in history. Confirm revisiting from a different angle before queueing for review.",
                                    "similar_posts": matches,
                                    "requires_revisit_confirmation": True,
                                },
                            )
                            return
                    if next_status == "ready_for_review" and allow_revisit:
                        self.server.store.update_post_content(
                            cid,
                            {
                                "similarity_override": True,
                                "angle": body.get("angle") or post.get("angle") or "",
                                "revisit_of": body.get("revisit_of") or post.get("revisit_of") or "",
                            },
                        )
                    updated = self.server.store.set_status(
                        cid,
                        status=next_status,
                        reviewer_note=body.get("reviewer_note"),
                        media_id=body.get("media_id"),
                        permalink=body.get("permalink"),
                        publish_timestamp=body.get("publish_timestamp"),
                    )
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "post": enrich_post_assets(updated, self.server.data_dir),
                            "summary": self.server.store.summary_counts(),
                        },
                    )
                    return

                if action == "render":
                    body = self._read_json()
                    force = bool(body.get("force", True))
                    result = self.server.render_worker.render_sync(cid, force=force)
                    refreshed = self.server.store.get_post(cid) or post
                    status_code = HTTPStatus.OK if result["status"] != "error" else HTTPStatus.INTERNAL_SERVER_ERROR
                    self._send_json(
                        status_code,
                        {
                            "status": result["status"],
                            "error": result.get("error"),
                            "manifest": result.get("manifest"),
                            "post": enrich_post_assets(refreshed, self.server.data_dir),
                            "render_queue": self.server.render_worker.status_snapshot(),
                        },
                    )
                    return

                if action == "metrics":
                    body = self._read_json()
                    updated = self.server.store.update_metrics(cid, body)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "post": enrich_post_assets(updated, self.server.data_dir),
                            "summary": self.server.store.summary_counts(),
                        },
                    )
                    return

                if action == "reel":
                    raw_name = self.headers.get("X-Filename", f"{cid}.mp4")
                    ext = Path(raw_name).suffix.lower()
                    if ext not in (".mp4", ".mov", ".m4v"):
                        ext = ".mp4"
                    length = int(self.headers.get("Content-Length") or "0")
                    if length <= 0 or length > MAX_UPLOAD_BYTES:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Reel upload must be between 1 byte and 180 MB."},
                        )
                        return
                    reel_fname = f"{cid}{ext}"
                    dst = (self.server.data_dir / "reels" / reel_fname).resolve()
                    hasher = hashlib.sha256()
                    remaining = length
                    with open(dst, "wb") as out_f:
                        while remaining > 0:
                            chunk = self.rfile.read(min(65536, remaining))
                            if not chunk:
                                break
                            out_f.write(chunk)
                            hasher.update(chunk)
                            remaining -= len(chunk)
                    digest = hasher.hexdigest()
                    updated = self.server.store.attach_reel(cid, reel_fname, digest)
                    # Copy untouched bytes into package folder sequentially if already rendered
                    pkg_dir = self.server.data_dir / "packages" / cid
                    if pkg_dir.is_dir():
                        self.server.render_worker.render_sync(cid, force=True)
                        updated = self.server.store.get_post(cid) or updated
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "reel_sha256": digest,
                            "post": enrich_post_assets(updated, self.server.data_dir),
                        },
                    )
                    return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
        except (KeyError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if not self._require_auth(require_csrf=True):
            return

        m_media = re.match(r"^/api/media/([A-Za-z0-9_-]{1,64})$", path)
        if m_media:
            try:
                body = self._read_json()
                updated = self.server.store.update_media(m_media.group(1), body)
                self._send_json(HTTPStatus.OK, {"asset": updated})
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Media asset not found."})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        m_post = re.match(r"^/api/posts/([A-Za-z0-9_-]{1,64})$", path)
        if not m_post:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
            return

        cid = m_post.group(1)
        try:
            body = self._read_json()
            regenerate = bool(body.pop("regenerate", False))
            auto_render = bool(body.pop("auto_render", True))
            before = self.server.store.get_post(cid)
            if not before:
                raise KeyError(f"Unknown content_id: {cid}")
            before_hash = compute_render_hash(before)
            updated = self.server.store.update_post_content(cid, body)
            after_hash = compute_render_hash(updated)
            visual_changed = after_hash != before_hash

            manifest = None
            render_action = "unchanged"
            if regenerate:
                res = self.server.render_worker.render_sync(cid, force=visual_changed)
                render_action = res["status"]
                manifest = res.get("manifest")
                updated = self.server.store.get_post(cid) or updated
            elif auto_render and visual_changed:
                render_action = self.server.render_worker.enqueue(cid, force=False)
                updated = self.server.store.get_post(cid) or updated
            elif auto_render and not visual_changed:
                render_action = "skipped"
            self._send_json(
                HTTPStatus.OK,
                {
                    "post": enrich_post_assets(updated, self.server.data_dir),
                    "manifest": manifest,
                    "render_action": render_action,
                    "render_queue": self.server.render_worker.status_snapshot(),
                    "summary": self.server.store.summary_counts(),
                },
            )
        except (KeyError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
