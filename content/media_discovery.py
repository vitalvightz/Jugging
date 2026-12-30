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

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "UNLXCK-ContentOS/1.0 (+https://unlxck.com)"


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
    if "wikimedia.org" in host or "wikipedia.org" in host:
        return "wikimedia"
    return fallback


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

    # Deduplicate by image_url while skipping watermarked stock/crawler redirects
    blocked_hosts = (
        "istockphoto.",
        "shutterstock.",
        "gettyimages.",
        "alamy.",
        "dreamstime.",
        "123rf.",
        "ftcdn.",
        "lookaside.instagram.",
    )
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for item in results:
        u = item.get("image_url") or ""
        host = (urllib.parse.urlparse(u).hostname or "").lower()
        if any(b in host for b in blocked_hosts):
            continue
        if u and u not in seen:
            seen.add(u)
            deduped.append(item)
        if len(deduped) >= limit:
            break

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
