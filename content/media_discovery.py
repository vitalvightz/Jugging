"""Genuine external image discovery for UNLXCK Content OS (zero third-party pip deps).

Supports open authentic discovery across:
- Pinterest & open web / combat photography (via Tavily image search when TAVILY_API_KEY is set)
- Pexels API (when PEXELS_API_KEY is set)
- Unsplash API (when UNSPLASH_ACCESS_KEY is set)
- Wikimedia Commons API (always available, zero API key, explicit license metadata)

Rules:
- Never generates human imagery.
- Records source_type, source_url, and license_note on every candidate.
- Flags uncertain usage rights as `review_required` rather than hiding candidates.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import socket
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "UNLXCK-ContentOS/1.0 (+https://unlxck.com)"
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def detect_image_ext(raw: bytes) -> str | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if raw.startswith(b"RIFF") and len(raw) >= 12 and raw[8:12] == b"WEBP":
        return ".webp"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    return None


def is_safe_public_url(url: str) -> tuple[bool, str]:
    parsed = urllib.parse.urlparse(url)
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


def safe_media_filename(raw_name: str, ext: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(raw_name or "image").stem).strip("-").lower()[:48]
    if not stem:
        stem = "image"
    return f"{stem}-{secrets.token_hex(3)}{ext}"


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 12) -> Any:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_post_json(url: str, body: dict[str, Any], headers: dict[str, str] | None = None, timeout: int = 15) -> Any:
    hdrs = {"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    raw = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=raw, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _infer_source_type(url: str, fallback: str = "web") -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if "pinimg.com" in host or "pinterest." in host:
        return "pinterest"
    if "pexels.com" in host:
        return "pexels"
    if "unsplash.com" in host:
        return "unsplash"
    if "pixabay.com" in host:
        return "pixabay"
    if "wikimedia.org" in host or "wikipedia.org" in host:
        return "wikimedia"
    return fallback


def import_external_image(
    store: Any,
    data_dir: Path,
    url: str,
    *,
    label: str = "",
    category: str = "photo_scene",
    tags: str = "",
    source_type: str = "",
    source_url: str = "",
    license_note: str = "",
    rights_status: str = "review_required",
    has_human: bool = False,
    consent_verified: bool = False,
    timeout: int = 12,
) -> dict[str, Any]:
    """Safely validate, download, and register a remote authentic image in the reusable Media Library."""
    clean_url = str(url or "").strip()
    target_source_url = str(source_url or clean_url).strip()

    # Reuse existing library asset if this exact URL was already imported
    for existing in store.list_media(include_retired=True):
        if existing.get("source_url") in (clean_url, target_source_url) and existing.get("filename"):
            fname = Path(str(existing["filename"])).name
            if (Path(data_dir) / "media" / fname).is_file():
                if not existing.get("is_active"):
                    return store.update_media(existing["asset_id"], {"is_active": True})
                return existing

    ok, reason = is_safe_public_url(clean_url)
    if not ok:
        raise ValueError(reason)

    req = urllib.request.Request(
        clean_url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "image/webp,image/png,image/jpeg,image/*,*/*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_IMAGE_BYTES + 1)
    except Exception as exc:
        raise ValueError(f"Could not download image from URL: {exc}") from exc

    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Remote image exceeds 20 MB limit.")
    ext = detect_image_ext(raw)
    if not ext:
        raise ValueError(
            "URL did not return a direct PNG, JPG, WebP, or GIF image. Copy the direct image address."
        )

    url_name = Path(urllib.parse.urlparse(clean_url).path).name or "imported-image"
    safe_name = safe_media_filename(label or url_name, ext)
    media_dir = (Path(data_dir) / "media").resolve()
    media_dir.mkdir(parents=True, exist_ok=True)
    (media_dir / safe_name).write_bytes(raw)

    inferred_source = str(source_type or "").strip() or _infer_source_type(clean_url, "url_import")
    return store.upsert_media(
        {
            "filename": f"library/{safe_name}",
            "label": str(label or Path(url_name).stem.replace("-", " ").replace("_", " "))[:90],
            "category": str(category or "photo_scene"),
            "tags": str(tags or ""),
            "source_type": inferred_source,
            "source_url": target_source_url,
            "license_note": str(
                license_note or f"Discovered via {inferred_source} — verify usage rights before publishing."
            ),
            "rights_status": str(rights_status or "review_required"),
            "has_human": bool(has_human),
            "consent_verified": bool(consent_verified),
            "is_active": True,
        }
    )


def search_tavily_images(query: str, *, source: str = "all", limit: int = 8) -> list[dict[str, Any]]:
    api_key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not api_key:
        return []
    q = query.strip()
    payload: dict[str, Any] = {
        "query": q if source != "pinterest" else f"{q} site:pinterest.com",
        "search_depth": "basic",
        "include_images": True,
        "include_image_descriptions": True,
        "max_results": max(3, min(10, limit)),
    }
    if source == "pinterest":
        payload["include_domains"] = ["pinterest.com", "i.pinimg.com"]
    data = _http_post_json(
        "https://api.tavily.com/search",
        payload,
        headers={"Authorization": f"Bearer {api_key}"},
    )
    out: list[dict[str, Any]] = []
    for item in data.get("images") or []:
        if isinstance(item, str):
            img_url, desc = item, q
        elif isinstance(item, dict):
            img_url = str(item.get("url") or "").strip()
            desc = str(item.get("description") or q).strip()
        else:
            continue
        if not img_url.startswith(("http://", "https://")):
            continue
        stype = _infer_source_type(img_url, "pinterest" if source == "pinterest" else "web")
        out.append(
            {
                "image_url": img_url,
                "source_url": img_url,
                "title": desc[:90] or q,
                "source_type": stype,
                "license_note": f"Discovered via {stype} — verify usage rights & model release before publishing.",
                "rights_status": "review_required",
                "category": "photo_scene",
            }
        )
        if len(out) >= limit:
            break
    return out


def search_pexels(query: str, limit: int = 6) -> list[dict[str, Any]]:
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []
    qs = urllib.parse.urlencode({"query": query.strip(), "per_page": max(1, min(12, limit)), "orientation": "portrait"})
    data = _http_get_json(f"https://api.pexels.com/v1/search?{qs}", headers={"Authorization": api_key})
    out: list[dict[str, Any]] = []
    for p in data.get("photos") or []:
        src = p.get("src") or {}
        img_url = src.get("large2x") or src.get("large") or src.get("original") or ""
        if not img_url:
            continue
        photographer = str(p.get("photographer") or "Pexels contributor").strip()
        out.append(
            {
                "image_url": img_url,
                "source_url": str(p.get("url") or img_url),
                "title": str(p.get("alt") or f"Pexels by {photographer}")[:90],
                "source_type": "pexels",
                "license_note": f"Pexels License (photo by {photographer}). Commercial social use allowed; check recognizable people/logos.",
                "rights_status": "review_required",
                "category": "photo_scene",
            }
        )
    return out


def search_unsplash(query: str, limit: int = 6) -> list[dict[str, Any]]:
    access_key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not access_key:
        return []
    qs = urllib.parse.urlencode({"query": query.strip(), "per_page": max(1, min(12, limit)), "orientation": "portrait"})
    data = _http_get_json(
        f"https://api.unsplash.com/search/photos?{qs}",
        headers={"Authorization": f"Client-ID {access_key}"},
    )
    out: list[dict[str, Any]] = []
    for p in data.get("results") or []:
        urls = p.get("urls") or {}
        img_url = urls.get("regular") or urls.get("full") or ""
        if not img_url:
            continue
        user = (p.get("user") or {}).get("name") or "Unsplash contributor"
        out.append(
            {
                "image_url": img_url,
                "source_url": str((p.get("links") or {}).get("html") or img_url),
                "title": str(p.get("alt_description") or p.get("description") or f"Unsplash by {user}")[:90],
                "source_type": "unsplash",
                "license_note": f"Unsplash License (photo by {user}). Check recognizable people/trademarks.",
                "rights_status": "review_required",
                "category": "photo_scene",
            }
        )
    return out


def search_wikimedia(query: str, limit: int = 6) -> list[dict[str, Any]]:
    """Zero-key fallback: real combat sports photography from Wikimedia Commons with license metadata."""
    qs = urllib.parse.urlencode(
        {
            "action": "query",
            "generator": "search",
            "gsrsearch": f"{query.strip()} filetype:bitmap",
            "gsrnamespace": "6",
            "gsrlimit": str(max(1, min(12, limit))),
            "prop": "imageinfo",
            "iiprop": "url|extmetadata|mime",
            "iiurlwidth": "1200",
            "format": "json",
        }
    )
    data = _http_get_json(f"https://commons.wikimedia.org/w/api.php?{qs}")
    if data.get("error"):
        raise RuntimeError(str((data["error"] or {}).get("info") or data["error"]))
    pages = (data.get("query") or {}).get("pages") or {}
    out: list[dict[str, Any]] = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime") or "")
        if not mime.startswith(("image/jpeg", "image/png", "image/webp")):
            continue
        img_url = info.get("thumburl") or info.get("url") or ""
        if not img_url:
            continue
        meta = info.get("extmetadata") or {}
        lic_short = re.sub(r"<[^>]+>", "", str((meta.get("LicenseShortName") or {}).get("value") or "Check Commons license")).strip()
        artist = re.sub(r"<[^>]+>", "", str((meta.get("Artist") or {}).get("value") or "")).strip()[:60]
        title = str(page.get("title") or "").replace("File:", "").rsplit(".", 1)[0]
        rights = "verified" if any(k in lic_short.upper() for k in ("CC0", "PUBLIC DOMAIN")) else "review_required"
        out.append(
            {
                "image_url": img_url,
                "source_url": str(info.get("descriptionurl") or img_url),
                "title": title[:90],
                "source_type": "wikimedia",
                "license_note": f"Wikimedia Commons: {lic_short}" + (f" · {artist}" if artist else ""),
                "rights_status": rights,
                "category": "photo_scene",
            }
        )
        if len(out) >= limit:
            break
    return out


def discover_external_images(
    query: str,
    *,
    source: str = "all",
    limit: int = 8,
) -> dict[str, Any]:
    """Run external authentic image discovery across configured providers + Wikimedia fallback."""
    q = str(query or "").strip()
    if not q:
        raise ValueError("Search query is required.")
    src = str(source or "all").strip().lower()
    results: list[dict[str, Any]] = []
    providers_used: list[str] = []
    errors: list[str] = []

    def _run(name: str, fn: Any) -> None:
        try:
            items = fn()
            if items:
                providers_used.append(name)
                results.extend(items)
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    if src in ("all", "pinterest", "web"):
        _run("tavily", lambda: search_tavily_images(q, source=src, limit=limit))
    if src in ("all", "pexels"):
        _run("pexels", lambda: search_pexels(q, limit=min(6, limit)))
    if src in ("all", "unsplash"):
        _run("unsplash", lambda: search_unsplash(q, limit=min(6, limit)))
    if src in ("all", "wikimedia") or (not results and src in ("web", "pinterest")):
        _run("wikimedia", lambda: search_wikimedia(q, limit=min(6, limit)))

    # Deduplicate by image_url while skipping watermarked stock, e-commerce product shots, & off-topic hits
    blocked_hosts = (
        "istockphoto.",
        "shutterstock.",
        "gettyimages.",
        "alamy.",
        "dreamstime.",
        "123rf.",
        "ftcdn.",
        "vecteezy.",
        "depositphotos.",
        "bigstockphoto.",
        "canstockphoto.",
        "freepik.",
        "pond5.",
        "lookaside.instagram.",
        "fbsbx.com",
        "amazon.",
        "media-amazon.",
        "ssl-images-amazon.",
        "m.media-amazon.",
        "walmart",
        "ebay",
        "aliexpress",
        "alibaba.",
        "temu.",
        "shopify.",
        "cdn.shopify.",
        "dickssportinggoods.",
        "target.com",
        "goplus",
    )
    bad_desc_terms = (
        "vecteezy",
        "shutterstock",
        "getty",
        "watermark",
        "isolated on white",
        "white background",
        "product listing",
        "freestanding",
        "reflex bag stand",
        "suction cup",
        "infographic",
        "diagram",
        "screenshot",
        "business suit",
        "black suit",
        "red carpet",
        "press conference",
        "politician",
        "basketball",
        "baseball",
        "football",
        "soccer",
        "tennis",
        "golf",
    )
    combat_signals = (
        "box",
        "mma",
        "muay",
        "thai",
        "fight",
        "spar",
        "glove",
        "wrap",
        "ring",
        "cage",
        "octagon",
        "gym",
        "corner",
        "stool",
        "heavy bag",
        "punch",
        "kick",
        "clinch",
        "pad",
        "mitt",
        "sweat",
        "athlete",
        "coach",
        "trainer",
        "wrestl",
        "jiu",
        "bjj",
    )

    seen: set[str] = set()
    scored_candidates: list[tuple[int, dict[str, Any]]] = []
    for item in results:
        u = item.get("image_url") or ""
        if not u or u in seen:
            continue
        u_low = u.lower()
        host = (urllib.parse.urlparse(u).hostname or "").lower()
        if any(b in host or b in u_low for b in blocked_hosts):
            continue
        desc_low = f"{item.get('title') or ''} {u_low}".lower()
        if any(bad in desc_low for bad in bad_desc_terms):
            continue
        has_combat_signal = any(sig in desc_low for sig in combat_signals)
        # If Tavily provided a real sentence description (not just echoing the query) and it has zero combat/gym words, skip off-topic news photos
        title_clean = str(item.get("title") or "").strip().lower()
        if title_clean and title_clean != q.lower() and len(title_clean.split()) >= 5 and not has_combat_signal:
            continue
        seen.add(u)
        score = 0
        if item.get("source_type") == "pinterest":
            score += 3
        if has_combat_signal:
            score += 2
        if any(mood in desc_low for mood in ("dark", "moody", "black and white", "monochrome", "gritty", "sweat", "corner", "wrap", "spar")):
            score += 1
        scored_candidates.append((score, item))

    scored_candidates.sort(key=lambda pair: pair[0], reverse=True)
    deduped = [it for _, it in scored_candidates[:limit]]

    return {
        "query": q,
        "source": src,
        "providers_used": providers_used,
        "results": deduped,
        "errors": errors,
        "note": (
            "No TAVILY_API_KEY / PEXELS_API_KEY / UNSPLASH_ACCESS_KEY set — showing Wikimedia Commons results. "
            "Set TAVILY_API_KEY in .env to enable Pinterest & open-web combat photography discovery."
            if not any(os.environ.get(k) for k in ("TAVILY_API_KEY", "PEXELS_API_KEY", "UNSPLASH_ACCESS_KEY"))
            else ""
        ),
    }
