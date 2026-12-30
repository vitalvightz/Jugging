"""Read-only strategic sync from Notion into SQLite (`strategy_docs`).

Reuses the repository's existing Notion HTTP client (`outreach.notion.Notion` ->
`tools.sync_notion_followups.request`) so it shares the same NOTION_TOKEN /
NOTION_API_KEY / NOTION_INTEGRATION_TOKEN, retries, backoff and pacing.

Safety invariants:
- Strictly READ-ONLY against Notion (never mutates Notion pages).
- NEVER overwrites any row in `posts` (approved, published, draft or review).
- Stores strategic snapshots in `strategy_docs` inside the existing `content.db`.
"""

from __future__ import annotations

import os
from typing import Any

from content.db import ContentStore

DEFAULT_STRATEGY_PAGES: tuple[dict[str, str], ...] = (
    {
        "doc_key": "content_os",
        "title": "CONTENT OS",
        "env_var": "NOTION_CONTENT_OS_PAGE_ID",
        "default_id": "248d6e71-8d27-81ff-bebf-d8ff3480cb8d",
    },
    {
        "doc_key": "organic_growth",
        "title": "Organic Growth Engine",
        "env_var": "NOTION_ORGANIC_GROWTH_PAGE_ID",
        "default_id": "42ad6e71-8d27-8105-a223-c6c18f0ff5b7",
    },
    {
        "doc_key": "icp_research",
        "title": "ICP & Brand Strategy (Unlxck)",
        "env_var": "NOTION_ICP_PAGE_ID",
        "default_id": "248d6e71-8d27-80a2-b6c0-fb6a4bc25db4",
    },
    {
        "doc_key": "commercial_strategy",
        "title": "Commercial Strategy (MONETIZATION)",
        "env_var": "NOTION_COMMERCIAL_PAGE_ID",
        "default_id": "2e5d6e71-8d27-80db-8f3f-cc012da83d18",
    },
)


def _get_notion_client() -> Any:
    # Reuse the existing outreach/notion.py client and sync_notion_followups.py helper
    from outreach.notion import Notion, sync

    token = sync.notion_token()
    if not token:
        raise RuntimeError(
            "Notion token not configured. Set NOTION_TOKEN (or NOTION_API_KEY / NOTION_INTEGRATION_TOKEN)."
        )
    return Notion()


def _rich_text_plain(items: list[dict[str, Any]] | None) -> str:
    return "".join(
        str(part.get("plain_text") or part.get("text", {}).get("content") or "")
        for part in (items or [])
    )


def _blocks_to_markdown(blocks: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for block in blocks:
        btype = block.get("type") or ""
        data = block.get(btype) or {}
        txt = _rich_text_plain(data.get("rich_text"))
        if btype == "heading_1" and txt:
            lines.append(f"# {txt}")
        elif btype == "heading_2" and txt:
            lines.append(f"## {txt}")
        elif btype == "heading_3" and txt:
            lines.append(f"### {txt}")
        elif btype == "bulleted_list_item" and txt:
            lines.append(f"- {txt}")
        elif btype == "numbered_list_item" and txt:
            lines.append(f"1. {txt}")
        elif btype == "to_do" and txt:
            mark = "x" if data.get("checked") else " "
            lines.append(f"- [{mark}] {txt}")
        elif btype in ("quote", "callout") and txt:
            lines.append(f"> {txt}")
        elif btype == "code" and txt:
            lang = data.get("language") or ""
            lines.append(f"```{lang}\n{txt}\n```")
        elif btype == "paragraph" and txt:
            lines.append(txt)
        elif btype == "child_page":
            title = data.get("title") or ""
            if title:
                lines.append(f"- [Page] {title}")
    return "\n\n".join(lines).strip()


def _extract_page_title(page: dict[str, Any], fallback: str) -> str:
    props = page.get("properties") or {}
    for prop in props.values():
        if prop.get("type") == "title":
            t = _rich_text_plain(prop.get("title"))
            if t.strip():
                return t.strip()
    return fallback


def _fetch_all_blocks(notion: Any, page_id: str, max_blocks: int = 200) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    cursor: str | None = None
    while len(collected) < max_blocks:
        qs = f"/blocks/{page_id}/children?page_size=100"
        if cursor:
            qs += f"&start_cursor={cursor}"
        res = notion.request("GET", qs)
        results = res.get("results") or []
        collected.extend(results)
        if not res.get("has_more"):
            break
        cursor = res.get("next_cursor")
        if not cursor:
            break
    return collected[:max_blocks]


def sync_strategy_from_notion(
    store: ContentStore,
    notion: Any | None = None,
    pages: tuple[dict[str, str], ...] = DEFAULT_STRATEGY_PAGES,
) -> dict[str, Any]:
    """Fetch strategic Notion pages into `strategy_docs` without touching `posts`."""
    client = notion if notion is not None else _get_notion_client()
    synced: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for spec in pages:
        doc_key = spec["doc_key"]
        page_id = (os.getenv(spec["env_var"], "").strip() or spec["default_id"]).replace("-", "").lower()
        try:
            page = client.get(page_id)
            title = _extract_page_title(page, spec["title"])
            notion_url = str(page.get("url") or f"https://www.notion.so/{page_id}")
            notion_edited_at = page.get("last_edited_time")
            blocks = _fetch_all_blocks(client, page_id)
            content_md = _blocks_to_markdown(blocks)
            saved = store.upsert_strategy_doc(
                doc_key=doc_key,
                title=title,
                notion_page_id=page_id,
                notion_url=notion_url,
                content_md=content_md,
                notion_edited_at=notion_edited_at,
            )
            synced.append(
                {
                    "doc_key": doc_key,
                    "title": saved["title"],
                    "notion_edited_at": saved.get("notion_edited_at"),
                    "chars": len(content_md),
                }
            )
        except Exception as exc:
            errors.append({"doc_key": doc_key, "title": spec["title"], "error": str(exc)[-300:]})

    return {"synced": synced, "errors": errors, "count": len(synced)}
