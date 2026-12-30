"""End-to-end tests for UNLXCK Content OS (`content/`).

Covers:
1. Seeding the 18-post approved bank into SQLite and preserving legacy JSON bank imports.
2. Rendering three distinct example posts end-to-end via headless Chrome/Chromium:
   - UNLXCK-001 (Reel: White UNLXCK Graffiti + 3D titanium iPhone + 1080x1920 Reel cover)
   - UNLXCK-002 (Reel: Fight IQ 3-option dark-lab card + raw MP4 byte-for-byte preservation)
   - UNLXCK-003 (4-slide Carousel: HUD Combat Photo + Segmented DIN Tick-Meters + 3D Phone + Landscape Calendar)
3. Authenticated HTTP dashboard workflow:
   - Unauthenticated rejection (401) & CSRF enforcement (403)
   - Cookie login + CSRF session
   - Editing headline/caption + live PNG regeneration (`PATCH /api/posts/<id>`)
   - Approving & rejecting posts (`POST /api/posts/<id>/status`)
   - Uploading & streaming raw `.mp4` Reel with HTTP `Range` (`206 Partial Content`) & SHA-256 byte verification
   - Downloading finished `.zip` package
   - Logging 24h & 72h performance metrics while keeping blank metrics strictly `NULL` (never `0`)
   - Exporting CSV insights and Weekly Markdown report
"""

from __future__ import annotations

import hashlib
import io
import json
import threading
import urllib.error
import urllib.request
import zipfile
from http.cookiejar import CookieJar
from pathlib import Path

import pytest

from content.auth import DashboardAuth, hash_password
from content.db import ContentStore
from content.renderer import png_dimensions, render_post_package
from content.server import ContentHTTPServer
from content.templates import CONTENT_DIR

DEFAULT_BANK = CONTENT_DIR / "bank" / "approved_18_posts.json"


def test_end_to_end_three_posts_and_dashboard_api(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    store = ContentStore(data_dir / "content.db")
    seeded = store.seed_from_json(DEFAULT_BANK)
    assert seeded == 18

    # Render three distinct example posts:
    # 1) UNLXCK-001: Product Walkthrough Reel (White UNLXCK Graffiti + 3D iPhone)
    # 2) UNLXCK-002: Fight IQ Reel (3-option dark lab)
    # 3) UNLXCK-003: 4-slide Coach Scale Carousel (HUD photo + DIN bars + 3D UI + Landscape UI)
    for cid in ("UNLXCK-001", "UNLXCK-002", "UNLXCK-003"):
        post = store.get_post(cid)
        assert post is not None
        manifest = render_post_package(post, data_dir)
        store.mark_rendered(cid)
        pkg_dir = data_dir / "packages" / cid
        assert (pkg_dir / "caption.txt").is_file()
        assert (pkg_dir / "poll.txt").is_file()
        # Poll must NEVER be appended automatically to caption.txt
        assert post["poll_question"] not in (pkg_dir / "caption.txt").read_text(encoding="utf-8")

        for slide_fname in manifest["slides"]:
            assert png_dimensions(pkg_dir / slide_fname) == (1080, 1350)

        if post["post_type"] == "reel":
            assert manifest["reel_cover"] == "reel_cover.png"
            assert png_dimensions(pkg_dir / "reel_cover.png") == (1080, 1920)
        else:
            assert len(manifest["slides"]) == 4

    # Start authenticated HTTP server on an ephemeral loopback port
    pw_hash = hash_password("UnlxckCorner2026!")
    auth = DashboardAuth(password_hash=pw_hash, secret_key="test-secret-key-for-ci")
    httpd = ContentHTTPServer(("127.0.0.1", 0), store=store, data_dir=data_dir, auth=auth)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    try:
        # 1. /health is reachable for Docker healthchecks
        with opener.open(f"{base}/health") as r:
            assert r.status == 200
            assert json.loads(r.read()) == {"ok": True}

        # 2. Protected /api/posts rejects unauthenticated requests with 401
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            opener.open(f"{base}/api/posts")
        assert exc_info.value.code == 401

        # 3. Login sets HttpOnly session cookie and returns CSRF token
        login_req = urllib.request.Request(
            f"{base}/api/login",
            data=json.dumps({"password": "UnlxckCorner2026!"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(login_req) as r:
            assert r.status == 200
            sess = json.loads(r.read())
            assert sess["authenticated"] is True
            csrf = sess["csrf_token"]
            assert len(csrf) == 32

        # 4. Mutating request WITHOUT X-CSRF-Token is rejected with 403
        bad_csrf_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-001/status",
            data=json.dumps({"status": "approved"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as csrf_err:
            opener.open(bad_csrf_req)
        assert csrf_err.value.code == 403

        # 5. Edit headline & caption on UNLXCK-001 and regenerate 1080x1350 + 1080x1920 PNGs live
        edited_slides = store.get_post("UNLXCK-001")["slides"]
        edited_slides[0]["headline"] = "18 FIGHTERS. 3 NEED ATTENTION."
        patch_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-001",
            data=json.dumps(
                {
                    "hook": "18 Fighters. 3 Need Attention.",
                    "slides": edited_slides,
                    "regenerate": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="PATCH",
        )
        with opener.open(patch_req) as r:
            assert r.status == 200
            patched = json.loads(r.read())["post"]
            assert patched["hook"] == "18 Fighters. 3 Need Attention."
            assert patched["has_render"] is True
            assert patched["has_reel_cover"] is True

        # 6. Attach raw MP4 bytes to UNLXCK-002 and verify byte-for-byte SHA-256 + Range streaming
        fake_mp4_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + (b"UNLXCK_RAW_FRAME" * 64)
        expected_sha = hashlib.sha256(fake_mp4_bytes).hexdigest()
        reel_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-002/reel",
            data=fake_mp4_bytes,
            headers={
                "Content-Type": "video/mp4",
                "X-Filename": "fight_iq_01.mp4",
                "X-CSRF-Token": csrf,
            },
            method="POST",
        )
        with opener.open(reel_req) as r:
            assert r.status == 200
            reel_res = json.loads(r.read())
            assert reel_res["reel_sha256"] == expected_sha

        # Verify HTTP Range request returns 206 Partial Content with exact raw byte slice
        range_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-002/asset/UNLXCK-002.mp4",
            headers={"Range": "bytes=0-23"},
            method="GET",
        )
        with opener.open(range_req) as r:
            assert r.status == 206
            assert r.read() == fake_mp4_bytes[:24]

        # Verify direct ?download=1 returns Content-Disposition attachment with exact raw bytes
        dl_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-002/asset/UNLXCK-002.mp4?download=1",
            method="GET",
        )
        with opener.open(dl_req) as r:
            assert r.status == 200
            assert "attachment" in (r.headers.get("Content-Disposition") or "")
            assert r.read() == fake_mp4_bytes

        dl_png_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-002/asset/reel_cover.png?download=1",
            method="GET",
        )
        with opener.open(dl_png_req) as r:
            assert r.status == 200
            assert "attachment" in (r.headers.get("Content-Disposition") or "")
            assert r.read().startswith(b"\x89PNG\r\n\x1a\n")

        # 7. Approve UNLXCK-001 & UNLXCK-002, Reject then Re-approve UNLXCK-003, Download ZIP
        for cid, st in (("UNLXCK-001", "approved"), ("UNLXCK-002", "published"), ("UNLXCK-003", "rejected")):
            st_req = urllib.request.Request(
                f"{base}/api/posts/{cid}/status",
                data=json.dumps({"status": st, "reviewer_note": f"Checked {cid}"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
                method="POST",
            )
            with opener.open(st_req) as r:
                assert r.status == 200
                assert json.loads(r.read())["post"]["status"] == st

        # Download ZIP for UNLXCK-002 and verify untouched reel.mp4 + PNGs + caption.txt + poll.txt
        with opener.open(f"{base}/api/posts/UNLXCK-002/download.zip") as r:
            assert r.status == 200
            zf = zipfile.ZipFile(io.BytesIO(r.read()))
            names = set(zf.namelist())
            assert "UNLXCK-002/slide_01.png" in names
            assert "UNLXCK-002/reel_cover.png" in names
            assert "UNLXCK-002/caption.txt" in names
            assert "UNLXCK-002/poll.txt" in names
            assert "UNLXCK-002/reel.mp4" in names
            assert zf.read("UNLXCK-002/reel.mp4") == fake_mp4_bytes

        # 8. Log 72h performance metrics on UNLXCK-002; leave 24h blank and verify NULL is preserved (never 0)
        m_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-002/metrics",
            data=json.dumps(
                {
                    "views_24h": "",
                    "views_72h": 4000,
                    "reach_72h": 3200,
                    "follows_72h": 28,
                    "shares_72h": 64,
                    "coach_visits_72h": 19,
                    "coach_dms_72h": 3,
                    "demos_booked": 1,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="POST",
        )
        with opener.open(m_req) as r:
            assert r.status == 200
            mp = json.loads(r.read())["post"]
            assert mp["views_24h"] is None
            assert mp["follows_per_1k_views_24h"] is None
            assert mp["follows_per_1k_views_72h"] == 7.0
            assert mp["shares_per_1k_reach_72h"] == 20.0
            assert mp["reach_threshold_met_72h"] is True

        # 9. Verify Markdown weekly report and CSV export
        with opener.open(f"{base}/api/export/report.md") as r:
            md_text = r.read().decode("utf-8")
            assert "UNLXCK-002" in md_text
            assert "Comparable" in md_text
            assert "Demos / Pilots Booked:** 1" in md_text

        with opener.open(f"{base}/api/export/insights.csv") as r:
            csv_text = r.read().decode("utf-8")
            assert "UNLXCK-002" in csv_text
    finally:
        httpd.shutdown()
        httpd.server_close()
        store.close()


class _FakeNotionClient:
    """Offline fake matching outreach.notion.Notion's get() and request() interface."""

    def get(self, page_id: str) -> dict:
        return {
            "id": page_id,
            "url": f"https://www.notion.so/{page_id}",
            "last_edited_time": "2026-12-29T12:00:00.000Z",
            "properties": {
                "title": {
                    "type": "title",
                    "title": [{"plain_text": f"Strategy {page_id[:6]}"}],
                }
            },
        }

    def request(self, method: str, path: str, body=None) -> dict:
        assert method == "GET"
        return {
            "results": [
                {
                    "type": "heading_2",
                    "heading_2": {"rich_text": [{"plain_text": "Coach-First Direction"}]},
                },
                {
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"plain_text": "Focus on B2B2C gyms and fight teams."}]},
                },
            ],
            "has_more": False,
        }


def test_auto_render_queue_notion_sync_and_content_history(tmp_path: Path) -> None:
    import time
    from content.notion_sync import sync_strategy_from_notion
    from content.render_queue import RenderWorker, compute_render_hash

    data_dir = tmp_path / "data"
    store = ContentStore(data_dir / "content.db")
    store.seed_from_json(DEFAULT_BANK)

    # 1. Verify existing approved post is NEVER overwritten by Notion sync
    store.set_status("UNLXCK-001", "approved", reviewer_note="Locked approved copy")
    original_hook = store.get_post("UNLXCK-001")["hook"]

    sync_res = sync_strategy_from_notion(store, notion=_FakeNotionClient())
    assert sync_res["count"] == 5
    assert sync_res["errors"] == []
    assert len(store.list_strategy_docs()) == 5
    approved_after = store.get_post("UNLXCK-001")
    assert approved_after["status"] == "approved"
    assert approved_after["hook"] == original_hook
    assert approved_after["reviewer_note"] == "Locked approved copy"

    # 2. Verify sequential render queue: render -> skip unchanged -> auto-re-render on edit -> capture error
    worker = RenderWorker(store, data_dir, auto_start=True)
    try:
        first = worker.render_sync("UNLXCK-001", force=False)
        assert first["status"] == "done"
        saved_hash = store.get_post("UNLXCK-001")["render_hash"]
        assert saved_hash == compute_render_hash(store.get_post("UNLXCK-001"))

        # Unchanged post MUST be skipped
        second = worker.render_sync("UNLXCK-001", force=False)
        assert second["status"] == "skipped"

        # Invalid chrome binary surfaces error cleanly
        bad_worker = RenderWorker(store, data_dir, chrome_bin="/nonexistent/chrome-bin", auto_start=False)
        err_res = bad_worker.render_sync("UNLXCK-002", force=True)
        assert err_res["status"] == "error"
        snap = bad_worker.status_snapshot()
        assert any(e["content_id"] == "UNLXCK-002" for e in snap["errors"])
    finally:
        worker.stop()

    # 3. Verify HTTP API integration for all 3 improvements
    pw_hash = hash_password("UnlxckCorner2026!")
    auth = DashboardAuth(password_hash=pw_hash, secret_key="test-secret-key-for-ci")
    httpd = ContentHTTPServer(
        ("127.0.0.1", 0),
        store=store,
        data_dir=data_dir,
        auth=auth,
        notion_client=_FakeNotionClient(),
    )
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    try:
        login_req = urllib.request.Request(
            f"{base}/api/login",
            data=json.dumps({"password": "UnlxckCorner2026!"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(login_req) as r:
            csrf = json.loads(r.read())["csrf_token"]

        # Strategy endpoints (now includes Expertise Content = 5 pages)
        with opener.open(f"{base}/api/strategy") as r:
            docs = json.loads(r.read())["docs"]
            assert len(docs) == 5

        sync_req = urllib.request.Request(
            f"{base}/api/strategy/sync",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="POST",
        )
        with opener.open(sync_req) as r:
            s_data = json.loads(r.read())
            assert s_data["count"] == 5

        # Content history endpoint
        with opener.open(f"{base}/api/history") as r:
            hist = json.loads(r.read())["history"]
            assert len(hist) == 18

        # Duplicate detection blocks duplicate post with 409 Conflict
        dup_payload = {
            "hook": original_hook,
            "topic": store.get_post("UNLXCK-001")["pillar"],
            "slides": store.get_post("UNLXCK-001")["slides"],
            "render_now": False,
        }
        dup_req = urllib.request.Request(
            f"{base}/api/posts",
            data=json.dumps(dup_payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as dup_err:
            opener.open(dup_req)
        assert dup_err.value.code == 409
        dup_body = json.loads(dup_err.value.read())
        assert dup_body["requires_revisit_confirmation"] is True
        assert dup_body["similar_posts"][0]["content_id"] == "UNLXCK-001"

        # Intentional revisit with allow_revisit + angle succeeds
        dup_payload["allow_revisit"] = True
        dup_payload["angle"] = "Coach perspective vs fighter perspective"
        dup_payload["content_id"] = "UNLXCK-REVISIT-01"
        revisit_req = urllib.request.Request(
            f"{base}/api/posts",
            data=json.dumps(dup_payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="POST",
        )
        with opener.open(revisit_req) as r:
            assert r.status == 201
            created = json.loads(r.read())["post"]
            assert created["similarity_override"] is True
            assert created["revisit_of"] == "UNLXCK-001"
            assert created["angle"] == "Coach perspective vs fighter perspective"

        # Editing visual content WITHOUT explicit regenerate=True auto-queues sequential render
        slides = store.get_post("UNLXCK-001")["slides"]
        slides[0]["headline"] = "AUTO QUEUED EDIT"
        patch_req = urllib.request.Request(
            f"{base}/api/posts/UNLXCK-001",
            data=json.dumps({"slides": slides}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="PATCH",
        )
        with opener.open(patch_req) as r:
            assert r.status == 200
            p_res = json.loads(r.read())
            assert p_res["render_action"] in ("queued", "already_queued")

        # Wait briefly for background worker to finish rendering UNLXCK-001
        deadline = time.time() + 30
        while time.time() < deadline:
            with opener.open(f"{base}/api/render/status") as r:
                q_snap = json.loads(r.read())
            if not q_snap["busy"]:
                break
            time.sleep(0.5)
        assert store.get_post("UNLXCK-001")["render_status"] == "done"

        # Calling render-missing skips the already up-to-date UNLXCK-001
        rm_req = urllib.request.Request(
            f"{base}/api/render-missing",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="POST",
        )
        with opener.open(rm_req) as r:
            rm_res = json.loads(r.read())
            assert "UNLXCK-001" in rm_res["skipped"]
    finally:
        httpd.shutdown()
        httpd.server_close()
        store.close()


def test_instagram_story_formats_render_and_dedupe(tmp_path: Path) -> None:
    from content.history import find_similar_posts

    data_dir = tmp_path / "data"
    store = ContentStore(data_dir / "content.db")
    try:
        otw = store.create_post(
            {
                "content_id": "STORY-OTW-TEST",
                "post_type": "story",
                "format": "one_to_watch",
                "hook": "One to Watch @sample_fighter",
                "slides": [
                    {
                        "kind": "story-one-to-watch",
                        "img": "media/wraps_closeup.webp",
                        "handle": "sample_fighter",
                    }
                ],
            }
        )
        m_otw = render_post_package(otw, data_dir)
        assert m_otw["slides"] == ["slide_01.png"]
        assert m_otw["reel_cover"] is None
        assert png_dimensions(data_dir / "packages" / "STORY-OTW-TEST" / "slide_01.png") == (1080, 1920)

        rem = store.create_post(
            {
                "content_id": "STORY-REM-TEST",
                "post_type": "story",
                "format": "short_reminder",
                "topic": "Short Reminder",
                "hook": "Sacrificing comfort today is like planting a tree.",
                "slides": [
                    {
                        "kind": "story-short-reminder",
                        "img": "media/coach_corner.webp",
                        "kicker": "SHORT REMINDER",
                        "headline": "Sacrificing comfort today is like planting a tree.",
                        "body": "You won't see the shade immediately, but one day it'll be there, protecting you when you need it most.",
                    }
                ],
            }
        )
        m_rem = render_post_package(rem, data_dir)
        assert m_rem["slides"] == ["slide_01.png"]
        assert m_rem["reel_cover"] is None
        assert png_dimensions(data_dir / "packages" / "STORY-REM-TEST" / "slide_01.png") == (1080, 1920)

        # Duplicate metaphor detection catches repeated Short Reminder messages
        dup_candidate = {
            "hook": "Short Reminder — Tree metaphor",
            "slides": [
                {
                    "kind": "story-short-reminder",
                    "headline": "Sacrificing comfort today is like planting a tree.",
                    "body": "You won't see the shade immediately, but one day it'll be there, protecting you when you need it most.",
                }
            ],
        }
        matches = find_similar_posts(dup_candidate, store.list_posts())
        assert matches and matches[0]["content_id"] == "STORY-REM-TEST"
    finally:
        store.close()


def test_media_library_upload_framing_and_poc_seed(tmp_path: Path) -> None:
    """Verify media_assets seeding, upload/patch APIs, SSRF guard, crop/zoom CSS, and POC posts."""
    import base64
    from content.templates import CONTENT_DIR, build_slide_html

    data_dir = tmp_path / "data"
    store = ContentStore(data_dir / "content.db")
    added_media = store.seed_default_media()
    assert added_media >= 20
    # Legacy AI-human assets must be retired (is_active=False)
    active = store.list_media(include_retired=False)
    all_media = store.list_media(include_retired=True)
    assert len(all_media) > len(active)
    assert all(m["source_type"] != "legacy_ai_human" for m in active)
    assert any(m["rights_status"] == "retired" and m["source_type"] == "legacy_ai_human" for m in all_media)

    # POC bank seeds cleanly with 3 new posts
    poc_bank = CONTENT_DIR / "bank" / "poc_posts.json"
    assert store.seed_from_json(poc_bank, overwrite=False) == 3
    wed = store.get_post("POC-WED-01")
    assert wed is not None
    assert wed["slides"][0]["imgPosX"] == 88
    html_wed = build_slide_html(wed["slides"][0])
    assert "object-position:88.0% 50.0%" in html_wed
    assert "scale(1.08)" in html_wed

    pw_hash = hash_password("UnlxckCorner2026!")
    auth = DashboardAuth(password_hash=pw_hash, secret_key="test-secret-key-for-ci")
    server = ContentHTTPServer(("127.0.0.1", 0), store=store, data_dir=data_dir, auth=auth, auto_render=False)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    import http.cookiejar

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    try:
        login_req = urllib.request.Request(
            f"{base}/api/login",
            data=json.dumps({"password": "UnlxckCorner2026!"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(login_req) as r:
            csrf = json.loads(r.read())["csrf_token"]

        # Direct 1x1 PNG upload into reusable Media Library
        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        up_req = urllib.request.Request(
            f"{base}/api/media/upload",
            data=tiny_png,
            headers={
                "X-CSRF-Token": csrf,
                "X-Filename": "ring-corner-test.png",
                "X-Category": "photo_scene",
                "X-Source-Type": "upload",
            },
            method="POST",
        )
        with opener.open(up_req) as r:
            assert r.status == 201
            asset = json.loads(r.read())["asset"]
            assert asset["filename"].startswith("library/")
            assert asset["rights_status"] == "review_required"

        # Serve uploaded asset back via /api/media/<id>/file
        with opener.open(f"{base}/api/media/{asset['asset_id']}/file") as r:
            assert r.status == 200
            assert r.read() == tiny_png

        # PATCH rights status -> verified
        patch_req = urllib.request.Request(
            f"{base}/api/media/{asset['asset_id']}",
            data=json.dumps({"rights_status": "verified", "consent_verified": True, "tags": "ring,red"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="PATCH",
        )
        with opener.open(patch_req) as r:
            assert r.status == 200
            updated = json.loads(r.read())["asset"]
            assert updated["rights_status"] == "verified"
            assert updated["tags"] == "ring,red"

        # SSRF guard blocks loopback URL import
        bad_url_req = urllib.request.Request(
            f"{base}/api/media/import-url",
            data=json.dumps({"url": "http://127.0.0.1:8090/health"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as bad_err:
            opener.open(bad_url_req)
        assert bad_err.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        store.close()


def test_weekly_generator_granular_regen_nested_notion_and_render(tmp_path: Path) -> None:
    """Verify nested Notion tables, weekly generator guardrails, duplicate-week lock, granular regen, and real PNG render."""
    from content.generator import generate_week, regenerate_part, run_model_bakeoff
    from content.notion_sync import _blocks_to_markdown

    # 1. Nested Notion toggle + table renders cleanly to Markdown
    blocks = [
        {
            "type": "toggle",
            "toggle": {"rich_text": [{"plain_text": "Weekly Plan"}]},
            "_children": [
                {
                    "type": "table",
                    "table": {"has_column_header": True},
                    "_children": [
                        {"type": "table_row", "table_row": {"cells": [[{"plain_text": "Day"}], [{"plain_text": "Feed"}]]}},
                        {"type": "table_row", "table_row": {"cells": [[{"plain_text": "Mon"}], [{"plain_text": "Corner Debate"}]]}},
                    ],
                }
            ],
        }
    ]
    md = _blocks_to_markdown(blocks)
    assert "### Weekly Plan" in md
    assert "| Day | Feed |" in md
    assert "| Mon | Corner Debate |" in md

    data_dir = tmp_path / "data"
    store = ContentStore(data_dir / "content.db")
    store.seed_default_media()

    def fake_llm(**kwargs):
        up = json.loads(kwargs["user_prompt"])
        if up.get("target") == "caption":
            return {
                "text": json.dumps({"caption": "Updated granular caption — zero clichés."}),
                "input_tokens": 500,
                "output_tokens": 80,
                "estimated_usd": 0.0036,
            }
        if up.get("target") == "slide":
            return {
                "text": json.dumps(
                    {
                        "slide": {
                            "kind": "ab-poll-lab",
                            "kicker": "TRANSLATION // 01/02",
                            "headline": "I'LL JUST GO LIGHT TODAY.",
                            "labelA": "FIGHTER SAYS",
                            "optionA": "TECHNICAL ROUNDS",
                            "labelB": "COACH HEARS",
                            "optionB": "FULL WAR BY ROUND TWO",
                            "footer": "COACHES — DROP YOUR LINE BELOW",
                        }
                    }
                ),
                "input_tokens": 600,
                "output_tokens": 120,
                "estimated_usd": 0.0048,
            }
        return {
            "text": json.dumps(
                {
                    "posts": [
                        {
                            "day_slot": "Monday · Gym Culture",
                            "pillar": "Gym Culture",
                            "objective": "community_reach",
                            "commercial_lens": "hybrid",
                            "post_type": "carousel",
                            "topic": "fighter translator",
                            "angle": "things fighters say vs what coaches hear",
                            "hook": "Things Fighters Say vs What Coaches Hear",
                            "caption": "Every gym has the same three lines on repeat.",
                            "media_request": "Dark candid gym corner photo (no AI humans).",
                            "slides": [
                                {
                                    "kind": "hud-photo-minimal",
                                    "img": "media/coach_corner.webp",  # retired AI -> MUST be replaced automatically!
                                    "kicker": "GYM CULTURE // 01/02",
                                    "headline": "FIGHTER VS COACH TRANSLATOR",
                                    "metricLeft": "GYM REALITY",
                                    "metricRight": "SWIPE →",
                                },
                                {
                                    "kind": "tactical-diagram",
                                    "kicker": "SIGNAL CHECK // 02/02",
                                    "headline": "ONE PLAN. TWO REALITIES.",
                                    "sub": "Illustrative qualitative load comparison.",
                                    "bars": [
                                        {"label": "FIGHTER A LOAD", "pct": 85, "valueLabel": "85%", "color": "#E0354F"},
                                    ],
                                },
                            ],
                        }
                    ]
                }
            ),
            "input_tokens": 1800,
            "output_tokens": 450,
            "estimated_usd": 0.0162,
        }

    try:
        # 2. Generate week with guardrails (ringside.webp & UNLXCK IQ retired, scheduled_at assigned)
        gen = generate_week(store, week_key="2027-W01", llm_caller=fake_llm)
        assert len(gen["created"]) == 1
        p0 = gen["created"][0]
        assert p0["week_key"] == "2027-W01"
        # 2027-W01 Monday is 2027-01-04
        assert p0["scheduled_at"] == "2027-01-04T18:00"
        # Retired AI human image AND ringside.webp are never selected automatically
        assert p0["slides"][0]["img"] == "obsidian"
        assert p0["slides"][0]["img"] != "ringside.webp"
        active_files = {m["filename"] for m in store.list_media(include_retired=False)}
        assert "ringside.webp" not in active_files
        assert "tour/iq.webp" not in active_files
        # Fake "%" valueLabel was automatically replaced with qualitative label
        assert "%" not in str(p0["slides"][1]["bars"][0]["valueLabel"])
        assert p0["slides"][1]["bars"][0]["valueLabel"] == "HIGH"
        assert len(store.list_generation_logs()) == 1

        # Verify accidental UNLXCK IQ / fight-iq-lab output is converted to athlete ab-poll-lab
        from content.generator import _sanitize_generated_post

        iq_sanitized = _sanitize_generated_post(
            {
                "pillar": "UNLXCK IQ",
                "hook": "UNLXCK / IQ Scenario 04",
                "slides": [
                    {
                        "kind": "fight-iq-lab",
                        "question": "SOUTHPAW STEPS OUTSIDE YOUR LEAD FOOT. YOUR CALL?",
                        "options": [{"key": "A", "text": "PIVOT"}, {"key": "B", "text": "CLINCH"}],
                    }
                ],
            },
            active_files,
        )
        assert "unlxck iq" not in iq_sanitized["pillar"].lower()
        assert "unlxck" not in iq_sanitized["hook"].lower()
        assert iq_sanitized["slides"][0]["kind"] == "ab-poll-lab"

        # Verify updating scheduled_at automatically updates week_key
        moved = store.update_post_content(p0["content_id"], {"scheduled_at": "2027-01-13T18:00"})
        assert moved["scheduled_at"] == "2027-01-13T18:00"
        assert moved["week_key"] == "2027-W02"
        # Move back to 2027-W01 for duplicate-week check
        store.update_post_content(p0["content_id"], {"scheduled_at": "2027-01-04T18:00"})
        assert store.get_post(p0["content_id"])["week_key"] == "2027-W01"

        # 3. Duplicate weekly generation is blocked unless force=True
        with pytest.raises(ValueError, match="already has generated posts"):
            generate_week(store, week_key="2027-W01", llm_caller=fake_llm)

        # 4. Granular regeneration updates ONLY caption, then ONLY slide 0
        rc = regenerate_part(store, p0["content_id"], target="caption", llm_caller=fake_llm)
        assert rc["post"]["caption"] == "Updated granular caption — zero clichés."
        assert rc["post"]["hook"] == p0["hook"]

        rs = regenerate_part(store, p0["content_id"], target="slide", slide_idx=0, llm_caller=fake_llm)
        assert rs["post"]["slides"][0]["labelA"] == "FIGHTER SAYS"
        assert rs["post"]["slides"][1]["kind"] == "tactical-diagram"

        # 5. Real Chromium render of the generated & granularly edited carousel
        manifest = render_post_package(rs["post"], data_dir)
        assert manifest["slides"] == ["slide_01.png", "slide_02.png"]
        assert png_dimensions(data_dir / "packages" / p0["content_id"] / "slide_01.png") == (1080, 1350)
        assert png_dimensions(data_dir / "packages" / p0["content_id"] / "slide_02.png") == (1080, 1350)

        # 6. Multi-model bakeoff logs each candidate cleanly
        bo = run_model_bakeoff(store, models=["claude-opus-5-6", "gpt-6.3-astra"], llm_caller=fake_llm)
        assert len(bo["results"]) == 2
        assert all(r["ok"] for r in bo["results"])

        # 7. Verify dashboard HTML serves calendar-date week selector, interactive schedule, and simplified menus
        ui_text = (CONTENT_DIR / "ui.html").read_text(encoding="utf-8")
        assert 'id="week-select"' in ui_text
        assert "data-sched-day=" in ui_text
        assert 'id="schedule-dt-input"' in ui_text
        assert 'class="menu-dd"' in ui_text
    finally:
        store.close()



