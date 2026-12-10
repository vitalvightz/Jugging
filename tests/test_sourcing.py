"""Offline tests for coach sourcing: fake Notion and a fake OpenAI Responses endpoint."""
import copy
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from sourcing import research
from sourcing.llm import OpenAI, parse
from sourcing.run import Sourcer, connect, create_payload, load_config, next_queries

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
COACHES, ATHLETES = "418d6e718d27816c98fb000b08e2fb0b", "08d8b476129a42b0b980102b08ce4bd8"


def coach_page(pid, handle, status="To Contact", name=None, notes=""):
    return {"id": pid, "properties": {
        "Coach / Gym": {"type": "title", "title": [{"plain_text": name or handle}]},
        "Instagram": {"type": "url", "url": f"https://www.instagram.com/{handle}/#"},
        "Status": {"type": "select", "select": {"name": status}},
        "Sport": {"type": "select", "select": {"name": "Boxing"}},
        "Notes": {"type": "rich_text", "rich_text": [{"plain_text": notes}] if notes else []}}}


def athlete_page(pid, handle):
    return {"id": pid, "properties": {
        "Instagram Handle": {"type": "rich_text", "rich_text": [{"plain_text": handle}]},
        "Verified Profile URL": {"type": "url", "url": f"https://instagram.com/{handle}"}}}


class FakeNotion:
    def __init__(self, coaches=(), athletes=()):
        self.data = {COACHES: list(coaches), ATHLETES: list(athletes)}
        self.patches = []

    def query(self, source, filter_=None):
        for page in self.data[source]:
            props = page["properties"]
            if filter_ and "select" in filter_ and props[filter_["property"]]["select"]["name"] != filter_["select"]["equals"]:
                continue
            if filter_ and "url" in filter_ and filter_["url"]["contains"] not in (props["Instagram"]["url"] or ""):
                continue
            yield copy.deepcopy(page)

    def patch(self, pid, props):
        self.patches.append((pid, props))


def response(payload, urls=()):
    return {"status": "completed", "output": [
        {"type": "web_search_call", "action": {"type": "search", "sources": [{"type": "url", "url": u} for u in urls]}},
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps(payload), "annotations": []}]}]}


def good(handle, **over):
    result = {"instagram_handle": handle, "full_name": f"Coach {handle}", "gym": "Iron Gym", "sport": "Boxing",
              "role": "head coach", "city": "Leeds", "country_code": "GB",
              "handle_verified_url": "https://irongym.co.uk/team",
              "competitive_fighters": True, "competitive_evidence_url": "https://events.example.com/card-12",
              "competitive_evidence_date": "2026-11-20", "last_activity_date": "2026-12-05",
              "activity_evidence_url": "https://irongym.co.uk/news", "decision_maker": True,
              "red_flags": [], "confidence": 0.9, "summary": "Head coach of an active amateur boxing team."}
    result.update(over)
    return result


SOURCES = ["https://irongym.co.uk/team", "https://events.example.com/card-12"]


class FakeAPI:
    """Discovery calls return `candidates`; qualification calls look up the handle in `checks`."""

    def __init__(self, candidates, checks):
        self.candidates, self.checks, self.bodies = candidates, checks, []

    def __call__(self, body):
        self.bodies.append(body)
        if body["text"]["format"]["name"] == "coach_candidates":
            batch, self.candidates = self.candidates[:3], self.candidates[3:]
            return response({"candidates": batch}, ["https://events.example.com/card-12"])
        handle = body["input"].split("Instagram: @")[1].split(" ")[0]
        return response(*self.checks[handle])


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg["paths"] = {"data": str(tmp_path), "outreach_journal": str(tmp_path / "journal.db")}
    cfg["dry_run"] = False
    cfg["daily_target"] = 2
    return cfg


def cand(handle, name=None):
    return {"name": name or f"Coach {handle}", "instagram_handle": handle, "sport": "Boxing", "city": "Leeds",
            "country": "UK", "source_url": "https://events.example.com/card-12"}


def make(config, tmp_path, notion, api):
    created = []
    db = connect(tmp_path / "sourcing.db")
    llm = OpenAI(config["model"], config["max_openai_calls"], post=api, key="test")
    sourcer = Sourcer(config, db, notion, llm, clock=lambda: NOW, log=lambda *_: None,
                      create=lambda props: created.append(props) or {"id": f"new{len(created)}"})
    return sourcer, db, created


def test_config_allows_uk_and_english_speaking_countries():
    cfg = load_config()
    assert {"GB", "IE", "US", "CA", "AU", "NZ"} <= set(cfg["countries"])
    assert cfg["dry_run"] is True and cfg["new_status"] == "Review"


def test_parse_collects_search_sources_and_citations():
    raw = response({"a": 1}, ["https://x.com/1"])
    raw["output"][1]["content"][0]["annotations"] = [{"type": "url_citation", "url": "https://y.com/2"}]
    data, urls = parse(raw)
    assert data == {"a": 1} and urls == {"https://x.com/1", "https://y.com/2"}


def test_request_uses_web_search_and_strict_schema(config, tmp_path):
    api = FakeAPI([cand("newcoach")], {"newcoach": (good("newcoach"), SOURCES)})
    sourcer, _, _ = make(config, tmp_path, FakeNotion(), api)
    sourcer.run(write=True, report=lambda row: None)
    body = api.bodies[0]
    assert body["tools"][0]["type"] == "web_search"
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"] is True


def test_decide_rules():
    cfg, today = load_config(), NOW.date()
    assert research.decide(good("a"), SOURCES, cfg, today) == []
    assert research.decide(good("a", country_code="TH"), SOURCES, cfg, today)
    assert research.decide(good("a", country_code="US"), SOURCES, cfg, today) == []
    assert research.decide(good("a", red_flags=["deceased_or_memorial"]), SOURCES, cfg, today)
    # Evidence the search never returned counts as invented.
    assert research.decide(good("a"), ["https://other.com"], cfg, today)
    assert research.decide(good("a", competitive_evidence_date="2024-01-01"), SOURCES, cfg, today)
    assert research.decide(good("a", last_activity_date=None), SOURCES, cfg, today)
    assert research.decide(good("a", confidence=0.4), SOURCES, cfg, today)
    assert research.decide(good("a", decision_maker=False), SOURCES, cfg, today)


def test_duplicates_are_skipped_across_crms_journal_and_names(config, tmp_path):
    journal = sqlite3.connect(tmp_path / "journal.db")
    journal.executescript("CREATE TABLE sends(handle TEXT); CREATE TABLE suppression(key TEXT);"
                          "INSERT INTO sends VALUES ('sentcoach'); INSERT INTO suppression VALUES ('handle:optedout');")
    journal.commit()
    notion = FakeNotion([coach_page("c1", "incrm", status="Not Interested"), coach_page("c2", "x1", name="Same Name")],
                        [athlete_page("a1", "isathlete")])
    cands = [cand("InCRM"), cand("isathlete"), cand("sentcoach"), cand("optedout"), cand("other", name="same name"),
             cand("fresh")]
    api = FakeAPI(cands, {"fresh": (good("fresh"), SOURCES)})
    sourcer, _, created = make(config, tmp_path, notion, api)
    rows = []
    assert sourcer.run(write=True, report=rows.append) == 1
    skipped = {r["handle"]: r["reasons"][0] for r in rows if r["outcome"] == "skipped"}
    assert set(skipped) == {"incrm", "isathlete", "sentcoach", "optedout", "other"}
    assert [p["Instagram"]["url"] for p in created] == ["https://www.instagram.com/fresh/"]
    # Only one qualification call: nothing was researched for the duplicates.
    assert sum(b["text"]["format"]["name"] == "coach_check" for b in api.bodies) == 1


def test_rejected_handles_are_not_researched_again(config, tmp_path):
    api = FakeAPI([cand("weak")], {"weak": (good("weak", competitive_fighters=False), SOURCES)})
    sourcer, db, created = make(config, tmp_path, FakeNotion(), api)
    sourcer.run(write=True, report=lambda r: None)
    assert created == [] and db.execute("SELECT outcome FROM candidates").fetchone()[0] == "rejected"
    api2 = FakeAPI([cand("weak")], {})
    sourcer2, _, _ = make(config, tmp_path, FakeNotion(), api2)
    rows = []
    sourcer2.run(write=True, report=rows.append)
    assert rows[0]["outcome"] == "skipped" and "researched" in rows[0]["reasons"][0]


def test_handle_mismatch_is_rejected(config, tmp_path):
    api = FakeAPI([cand("realcoach")], {"realcoach": (good("someoneelse"), SOURCES)})
    sourcer, _, created = make(config, tmp_path, FakeNotion(), api)
    sourcer.run(write=True, report=lambda r: None)
    assert created == []


def test_dry_run_and_missing_write_flag_create_nothing(config, tmp_path):
    for dry, write in ((True, True), (False, False)):
        config["dry_run"] = dry
        api = FakeAPI([cand(f"c{dry}{write}".lower())], {f"c{dry}{write}".lower(): (good(f"c{dry}{write}".lower()), SOURCES)})
        sourcer, db, created = make(config, tmp_path, FakeNotion(), api)
        assert sourcer.run(write=write, report=lambda r: None) == 1
        assert created == []
        assert db.execute("SELECT outcome FROM candidates ORDER BY checked_at DESC").fetchone()[0] == "qualified"


def test_new_coach_goes_to_review_not_to_contact(config):
    props = create_payload(config, good("fresh"), "https://events.example.com/card-12")
    assert props["Status"]["select"]["name"] == "Review"
    assert props["Draft DM"]["rich_text"][0]["text"]["content"].startswith("Hey coach")
    assert "https://events.example.com/card-12" in props["Notes"]["rich_text"][0]["text"]["content"]


def test_budget_stops_the_run(config, tmp_path):
    config["max_openai_calls"] = 1
    api = FakeAPI([cand("a1"), cand("a2")], {"a1": (good("a1"), SOURCES)})
    sourcer, _, created = make(config, tmp_path, FakeNotion(), api)
    assert sourcer.run(write=True, report=lambda r: None) == 0 and len(api.bodies) == 1


def test_queries_rotate_least_recent_first(config, tmp_path):
    db = connect(tmp_path / "q.db")
    first = next_queries(db, config)[0]
    db.execute("INSERT INTO queries VALUES (?,?,?)", (first, "2026-12-10T00:00:00+00:00", 3))
    assert next_queries(db, config)[0] != first and next_queries(db, config)[-1] == first


def test_audit_reports_and_applies_only_when_live(config, tmp_path):
    notion = FakeNotion([coach_page("p1", "goodcoach"), coach_page("p2", "badcoach", notes="old note"),
                         coach_page("p3", "contacted", status="Contacted")])
    checks = {"goodcoach": (good("goodcoach"), SOURCES),
              "badcoach": (good("badcoach", red_flags=["deceased_or_memorial"]), SOURCES)}
    config["dry_run"] = True
    sourcer, _, _ = make(config, tmp_path, notion, FakeAPI([], checks))
    rows = []
    assert sourcer.audit("To Contact", 10, True, rows.append) == (2, 1)
    assert notion.patches == []
    config["dry_run"] = False
    sourcer, _, _ = make(config, tmp_path, notion, FakeAPI([], checks))
    sourcer.audit("To Contact", 10, True, lambda r: None)
    (pid, props), = notion.patches
    assert pid == "p2" and props["Status"]["select"]["name"] == "Not Interested"
    assert props["Notes"]["rich_text"][0]["text"]["content"].endswith("old note")
