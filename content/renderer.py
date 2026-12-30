"""Headless Chromium / Chrome renderer and package exporter for UNLXCK content.

Renders 4:5 carousel/feed PNGs (1080x1350) and 9:16 Reel covers (1080x1920),
writes caption.txt / script.txt / poll.txt / manifest.json, preserves attached
raw Reel video bytes verbatim (verified by SHA-256), and builds downloadable ZIPs.
"""

from __future__ import annotations

import glob
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from content.templates import build_reel_cover_html, build_slide_html, build_story_html


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def png_dimensions(png_path: Path) -> tuple[int, int]:
    with open(png_path, "rb") as f:
        header = f.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError(f"{png_path} is not a valid PNG file.")
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def find_chrome_binary() -> str:
    env_bin = os.environ.get("CONTENT_CHROME_BIN", "").strip()
    if env_bin and shutil.which(env_bin):
        return shutil.which(env_bin) or env_bin

    for candidate in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        found = shutil.which(candidate)
        if found:
            return found

    for pw_glob in (
        "/ms-playwright/chromium-*/chrome-linux/chrome",
        str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux/chrome"),
    ):
        matches = sorted(glob.glob(pw_glob))
        if matches:
            return matches[-1]

    raise RuntimeError(
        "No Chromium or Google Chrome binary found. Install `chromium` or set CONTENT_CHROME_BIN."
    )


def render_html_to_png(
    html_content: str,
    output_png: Path,
    width: int = 1080,
    height: int = 1350,
    chrome_bin: str | None = None,
) -> tuple[int, int]:
    binary = chrome_bin or find_chrome_binary()
    output_png = Path(output_png)
    output_png.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="unlxck-render-") as tmpdir:
        html_file = Path(tmpdir) / "frame.html"
        tmp_png = Path(tmpdir) / "out.png"
        html_file.write_text(html_content, encoding="utf-8")

        cmd = [
            binary,
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--force-device-scale-factor=1",
            f"--user-data-dir={tmpdir}/profile",
            f"--window-size={width},{height}",
            f"--screenshot={tmp_png}",
            html_file.resolve().as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if proc.returncode != 0 or not tmp_png.is_file():
            raise RuntimeError(
                f"Headless render failed (exit {proc.returncode}): {proc.stderr[-500:]}"
            )

        dims = png_dimensions(tmp_png)
        if dims != (width, height):
            raise RuntimeError(
                f"Unexpected PNG dimensions {dims}, expected {(width, height)}."
            )
        shutil.move(str(tmp_png), str(output_png))
        return dims


def render_post_package(
    post: dict[str, Any],
    data_dir: Path,
    chrome_bin: str | None = None,
) -> dict[str, Any]:
    """Render all slides (4:5 feed or 9:16 story), optional Reel cover, text sidecars, and byte-verified Reel video."""
    data_dir = Path(data_dir)
    cid = post["content_id"]
    pkg_dir = data_dir / "packages" / cid
    uploads_dir = data_dir / "uploads"
    reels_dir = data_dir / "reels"
    pkg_dir.mkdir(parents=True, exist_ok=True)

    binary = chrome_bin or find_chrome_binary()

    # Remove stale slide_XX.png files if slide count shrank
    for old_slide in pkg_dir.glob("slide_*.png"):
        old_slide.unlink()

    slide_files: list[str] = []
    slides = post.get("slides") or []
    post_is_story = post.get("post_type") == "story"
    for idx, slide in enumerate(slides, start=1):
        fname = f"slide_{idx:02d}.png"
        out_png = pkg_dir / fname
        slide_is_story = post_is_story or str(slide.get("kind") or "").startswith("story-")
        if slide_is_story:
            html_doc = build_story_html(slide, uploads_dir=uploads_dir)
            render_html_to_png(html_doc, out_png, width=1080, height=1920, chrome_bin=binary)
        else:
            html_doc = build_slide_html(slide, uploads_dir=uploads_dir)
            render_html_to_png(html_doc, out_png, width=1080, height=1350, chrome_bin=binary)
        slide_files.append(fname)

    reel_cover_file: str | None = None
    if post.get("post_type") == "reel" and slides:
        reel_cover_file = "reel_cover.png"
        cover_html = build_reel_cover_html(slides[0], uploads_dir=uploads_dir)
        render_html_to_png(
            cover_html, pkg_dir / reel_cover_file, width=1080, height=1920, chrome_bin=binary
        )
    elif (pkg_dir / "reel_cover.png").exists():
        (pkg_dir / "reel_cover.png").unlink()

    # Write verbatim text exports (never append Story poll automatically to caption!)
    (pkg_dir / "caption.txt").write_text(post.get("caption") or "", encoding="utf-8")

    script_txt = (post.get("script") or "").strip()
    if script_txt:
        (pkg_dir / "script.txt").write_text(post["script"], encoding="utf-8")
    elif (pkg_dir / "script.txt").exists():
        (pkg_dir / "script.txt").unlink()

    poll_q = (post.get("poll_question") or "").strip()
    poll_opts = post.get("poll_options") or []
    if poll_q:
        poll_lines = [poll_q, ""] + [f"- {opt}" for opt in poll_opts]
        (pkg_dir / "poll.txt").write_text("\n".join(poll_lines) + "\n", encoding="utf-8")
    elif (pkg_dir / "poll.txt").exists():
        (pkg_dir / "poll.txt").unlink()

    # Preserve attached raw Reel video byte-for-byte
    exported_reel: str | None = None
    reel_filename = post.get("reel_filename")
    if reel_filename:
        src_reel = (reels_dir / Path(reel_filename).name).resolve()
        if src_reel.is_file():
            ext = src_reel.suffix or ".mp4"
            exported_reel = f"reel{ext}"
            dst_reel = pkg_dir / exported_reel
            if src_reel != dst_reel.resolve():
                shutil.copyfile(src_reel, dst_reel)
            actual_hash = sha256_file(dst_reel)
            expected_hash = post.get("reel_sha256")
            if expected_hash and actual_hash != expected_hash:
                raise RuntimeError(
                    f"Raw Reel byte integrity check failed for {cid}: expected {expected_hash}, got {actual_hash}"
                )

    manifest = {
        "content_id": cid,
        "post_type": post.get("post_type"),
        "format": post.get("format"),
        "status": post.get("status"),
        "hook": post.get("hook"),
        "slides": slide_files,
        "reel_cover": reel_cover_file,
        "reel_video": exported_reel,
        "reel_sha256": post.get("reel_sha256"),
    }
    (pkg_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return manifest


def build_package_zip_bytes(content_id: str, data_dir: Path) -> bytes:
    pkg_dir = Path(data_dir) / "packages" / content_id
    if not pkg_dir.is_dir():
        raise FileNotFoundError(f"Package directory for {content_id} does not exist yet.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(pkg_dir.iterdir()):
            if file_path.is_file():
                zf.write(file_path, arcname=f"{content_id}/{file_path.name}")
    return buf.getvalue()
