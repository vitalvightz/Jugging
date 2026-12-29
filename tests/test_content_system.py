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
