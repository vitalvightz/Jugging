"""Notion access through the existing sync worker's request helper (same token, retries, pacing)."""
import importlib.util
import sys
from pathlib import Path


def _load_sync():
    """Reuse tools/sync_notion_followups.py by path, without putting tools/ on sys.path
    (tools/ holds modules such as exercise_media.py that would shadow real packages)."""
    if "sync_notion_followups" in sys.modules:
        return sys.modules["sync_notion_followups"]
    path = Path(__file__).resolve().parents[1] / "tools" / "sync_notion_followups.py"
    spec = importlib.util.spec_from_file_location("sync_notion_followups", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules["sync_notion_followups"] = module
    return module


sync = _load_sync()  # reused, not modified


class Notion:
    """query/get/patch over the Notion API. Tests replace this with an in-memory fake."""

    def __init__(self, request=None):
        self.request = request or sync.request

    def query(self, data_source, filter_=None):
        cursor = None
        while True:
            body = {"page_size": 100}
            if filter_:
                body["filter"] = filter_
            if cursor:
                body["start_cursor"] = cursor
            result = self.request("POST", f"/data_sources/{data_source}/query", body)
            yield from result["results"]
            cursor = result.get("next_cursor")
            if not result.get("has_more"):
                break

    def get(self, page_id):
        return self.request("GET", f"/pages/{page_id}")

    def patch(self, page_id, properties):
        return self.request("PATCH", f"/pages/{page_id}", {"properties": properties})


def text(properties, name):
    """Plain text of a title, rich_text, url, select, status or string formula property."""
    prop = properties.get(name) or {}
    kind = prop.get("type") or next((k for k in ("title", "rich_text", "url", "select", "status",
                                                 "formula", "checkbox", "number", "date")
                                     if k in prop), None)
    value = prop.get(kind)
    if kind in ("title", "rich_text"):
        return "".join(v.get("plain_text", v.get("text", {}).get("content", "")) for v in value or [])
    if kind in ("select", "status"):
        return (value or {}).get("name") or ""
    if kind == "formula":
        value = value or {}
        if value.get("type") == "date":
            return (value.get("date") or {}).get("start") or ""
        return str(value.get(value.get("type"), "") or "")
    if kind == "url":
        return value or ""
    return value


def page_id(value):
    return value.replace("-", "").lower()
