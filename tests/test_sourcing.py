"""Offline tests for sourcing: fake web, fake OpenStreetMap, fake OpenAI and fake Notion."""
import copy
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from sourcing import research
from sourcing.llm import BudgetExceeded, Ledger, OpenAI
from sourcing.run import Sourcer, connect, load_config
from sourcing.web import InstagramGraph, Web, handle_from_url

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
COACHES, ATHLETES = "418d6e718d27816c98fb000b08e2fb0b", "08d8b476129a42b0b980102b08ce4bd8"

HOME = """<html><head><script>var x=1</script></head><body>
<h1>Iron Fist Boxing Club</h1><a href="/team">Our team</a><a href="/privacy">Privacy</a>
<a href="https://www.instagram.com/ironfistbc/">Instagram</a></body></html>"""
TEAM = """<html><body>
<p>Head coach Dave Smith <a href="https://instagram.com/coachdave_ifb">IG</a> runs our competition squad.</p>
<p>28 November 2026: Dave's fighters won three bouts at the North West Championships.</p>
<p>Jay Brown <a href="https://www.instagram.com/jaybrown.box/">IG</a> (senior elite, 24) won the ABA title on 15 November 2026.</p>
<p>Kid Jones <a href="https://instagram.com/kidjones">IG</a> trains in our junior class.</p>
</body></html>"""


class FakeHTTP:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, url, data=None, limit=0):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return self.pages.get(url, "User-agent: *\nDisallow: /private"), "text/plain"
        if data is not None:  # Overpass
            return json.dumps({"elements": [
                {"type": "node", "id": 1, "tags": {"name": "Iron Fist Boxing Club", "sport": "boxing",
                                                   "website": "ironfist.example.co.uk"}}]}), "application/json"
        if url not in self.pages:
            from urllib.error import HTTPError
            raise HTTPError(url, 404, "nf", {}, None)
        return self.pages[url], "text/html"


def evidence(doc, quote, supports, day=None):
    return {"doc": doc, "quote": quote, "date": day, "supports": supports}


def gpt_answer():
    return {"gym": {"name": "Iron Fist", "country_code": "GB", "city": "Leeds", "competitive_team": True},
            "prospects": [
                {"type": "coach", "name": "Dave Smith", "instagram_handle": "coachdave_ifb", "role": "head coach",
                 "sport": "Boxing", "level": "unknown", "verdict": "qualified", "missing": [], "disqualifier": None,
                 "hook": None, "evidence": [
                     evidence(2, "Head coach Dave Smith [instagram:@coachdave_ifb] runs our competition squad.",
                              ["identity", "role"]),
                     evidence(2, "28 November 2026: Dave's fighters won three bouts at the North West Championships.",
                              ["competitive", "activity"], "2026-11-28")]},
                {"type": "athlete", "name": "Jay Brown", "instagram_handle": "jaybrown.box", "role": "fighter",
                 "sport": "Boxing", "level": "amateur", "verdict": "qualified", "missing": [], "disqualifier": None,
                 "hook": "Won the ABA title", "evidence": [
                     evidence(2, "Jay Brown [instagram:@jaybrown.box] (senior elite, 24) won the ABA title on 15 November 2026.",
                              ["identity", "role", "competitive", "activity", "adult"], "2026-11-15")]},
                {"type": "athlete", "name": "Kid Jones", "instagram_handle": "kidjones", "role": "fighter",
                 "sport": "Boxing", "level": "amateur", "verdict": "disqualified", "missing": [],
                 "disqualifier": "under_18", "hook": None, "evidence": [
                     evidence(2, "Kid Jones [instagram:@kidjones] trains in our junior class.",
                              ["identity", "disqualifier"])]},
                {"type": "coach", "name": "Invented", "instagram_handle": "madeup_handle", "role": "coach",
                 "sport": "Boxing", "level": "unknown", "verdict": "qualified", "missing": [], "disqualifier": None,
                 "hook": None, "evidence": []},
            ]}


class FakeNotion:
    def __init__(self, coaches=(), athletes=()):
        self.data = {COACHES: list(coaches), ATHLETES: list(athletes)}

    def query(self, source, filter_=None):
        for page in self.data[source]:
            props = page["properties"]
            if filter_ and "url" in filter_:
                if filter_["url"]["contains"] not in (props.get(filter_["property"], {}).get("url") or ""):
                    continue
            yield copy.deepcopy(page)


def coach_page(handle, name="Someone"):
    return {"id": handle, "properties": {"Coach / Gym": {"type": "title", "title": [{"plain_text": name}]},
                                         "Instagram": {"type": "url", "url": f"https://instagram.com/{handle}/"},
                                         "Status": {"type": "select", "select": {"name": "Not Interested"}}}}


def athlete_page(handle):
    return {"id": handle, "properties": {"Candidate": {"type": "title", "title": [{"plain_text": handle}]},
                                         "Instagram Handle": {"type": "rich_text", "rich_text": []},
                                         "Verified Profile URL": {"type": "url", "url": f"https://instagram.com/{handle}"}}}


def response(payload, usage=None, searches=0):
    out = [{"type": "web_search_call", "action": {"sources": []}} for _ in range(searches)]
    out.append({"type": "message", "content": [{"type": "output_text", "text": json.dumps(payload)}]})
    return {"status": "completed", "output": out,
            "usage": usage or {"input_tokens": 10_000, "input_tokens_details": {"cached_tokens": 2_000},
                               "output_tokens": 1_000}}


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg["paths"] = {"data": str(tmp_path), "outreach_journal": str(tmp_path / "journal.db")}
    return cfg


def make(config, tmp_path, notion=None, answer=None, monkeypatch=None):
    pages = {"https://ironfist.example.co.uk": HOME, "https://ironfist.example.co.uk/team": TEAM}
    http = FakeHTTP(pages)
    web = Web(config, get=http)
    web.last = {}
    if monkeypatch:
        monkeypatch.setattr("sourcing.web.time.sleep", lambda s: None)
    db = connect(tmp_path / "sourcing.db")
    ledger = Ledger(db, config, clock=lambda: NOW)
    bodies = []

    def post(body):
        bodies.append(body)
        return response(answer or gpt_answer())
    llm = OpenAI(config, ledger, post=post, key="test")
    created, rows = [], []
    s = Sourcer(config, db, notion or FakeNotion(), llm, web, InstagramGraph(token="", user_id=""),
                clock=lambda: NOW, log=lambda *_: None,
                create=lambda source, props: created.append((source, props)) or {"id": f"page{len(created)}"})
    return s, db, created, rows, bodies, http


def test_handles_from_urls():
    assert handle_from_url("https://www.instagram.com/Coach.Dave/?hl=en") == "coach.dave"
    assert handle_from_url("https://instagram.com/p/abc123/") is None
    assert handle_from_url("https://facebook.com/coachdave") is None


def test_config_targets_budget_and_countries():
    cfg = load_config()
    assert cfg["targets"] == {"coach": 50, "athlete": 25}
    assert cfg["monthly_cap_gbp"] == 20 and cfg["model"] == "gpt-6-luna" and cfg["dry_run"] is True
    assert set(cfg["countries"]) == {"GB", "IE", "US", "CA", "AU", "NZ"}


def test_dry_run_researches_verifies_and_writes_nothing(config, tmp_path, monkeypatch):
    s, db, created, rows, bodies, http = make(config, tmp_path, monkeypatch=monkeypatch)
    summary = s.run(write=True, report=rows.append, max_gyms=1)  # dry_run = true in config wins over --write
    assert created == []
    verdicts = {r["handle"]: r["verdict"] for r in rows if "handle" in r}
    assert [r["outcome"] for r in rows if "outcome" in r] == ["analysed"]
    assert verdicts == {"coachdave_ifb": "qualified", "jaybrown.box": "qualified", "kidjones": "disqualified"}
    assert "madeup_handle" not in verdicts  # a handle no page showed is dropped, never written
    assert summary["qualified"] == {"coach": 1, "athlete": 1}
    # The privacy page is not opened (no link word); robots.txt was read first.
    assert "https://ironfist.example.co.uk/robots.txt" in http.calls
    assert "https://ironfist.example.co.uk/privacy" not in http.calls
    # GPT got only the fetched pages, with Instagram links marked in place.
    assert "[instagram:@coachdave_ifb]" in bodies[0]["input"]
    assert bodies[0]["model"] == "gpt-6-luna" and "tools" not in bodies[0]


def test_spend_is_recorded_from_real_usage(config, tmp_path, monkeypatch):
    s, db, *_ = make(config, tmp_path, monkeypatch=monkeypatch)
    summary = s.run(write=False, report=lambda r: None, max_gyms=1)
    # 8,000 fresh input x $0.10 + 2,000 cached x $0.01 + 1,000 output x $0.50 per million
    assert summary["spend_usd"] == pytest.approx(0.00132, abs=1e-6)
    assert db.execute("SELECT kind FROM spend").fetchone()[0] == "analysis"


def test_budget_cap_stops_research_instead_of_lowering_standards(config, tmp_path, monkeypatch):
    s, db, created, rows, bodies, _ = make(config, tmp_path, monkeypatch=monkeypatch)
    db.execute("INSERT INTO spend VALUES (?,?,?,?)", ("2026-12-05T00:00:00", "analysis", 24.999, "{}"))
    summary = s.run(write=False, report=rows.append, max_gyms=1)
    assert bodies == [] and rows == [] and "monthly cap" in summary["stopped_by_budget"]


def test_ledger_web_search_share(config, tmp_path):
    db = connect(tmp_path / "l.db")
    ledger = Ledger(db, config, clock=lambda: NOW)
    ledger.record("web_search", 4.99, {})
    ledger.check(0.001)  # analysis still allowed
    with pytest.raises(BudgetExceeded):
        ledger.check(0.02, web_search=True)  # 20% of $25 = $5 for web search


def test_quotes_dates_and_identity_are_checked_in_code(config):
    docs = [{"url": "https://g.example/team", "text": "Head coach Ann Lee [instagram:@annlee] runs the fight team.\n"
             "Our fighters boxed at the Yorkshire Open on 2 November 2026."}]
    base = {"type": "coach", "name": "Ann Lee", "instagram_handle": "annlee", "role": "head coach", "sport": "Boxing",
            "level": "unknown", "verdict": "qualified", "missing": [], "disqualifier": None, "hook": None}
    good = [evidence(1, "Head coach Ann Lee [instagram:@annlee] runs the fight team.", ["identity", "role"]),
            evidence(1, "Our fighters boxed at the Yorkshire Open on 2 November 2026.", ["competitive"], "2026-11-02")]
    today = NOW.date()
    assert research.decide({**base, "evidence": good}, docs, {"annlee"}, "GB", config, today)[0] == "qualified"
    # A paraphrased quote doesn't count.
    bad = [good[0], evidence(1, "Her fighters won the Yorkshire Open in November 2026", ["competitive"], "2026-11-02")]
    assert research.decide({**base, "evidence": bad}, docs, {"annlee"}, "GB", config, today)[:2] == \
        ("insufficient", ["competitive", "activity"])
    # A date whose year isn't on the page doesn't count.
    wrong_year = [good[0], {**good[1], "date": "2026-11-02".replace("2026", "2025")}]
    assert research.decide({**base, "evidence": wrong_year}, docs, {"annlee"}, "GB", config, today)[0] == "insufficient"
    # Outside the allowed countries is a confirmed disqualification; unknown country is insufficient.
    assert research.decide({**base, "evidence": good}, docs, {"annlee"}, "FR", config, today)[0] == "disqualified"
    assert research.decide({**base, "evidence": good}, docs, {"annlee"}, None, config, today)[:2] == \
        ("insufficient", ["location"])
    # A disqualifier needs a verified quote; without one it's only insufficient.
    claimed = {**base, "disqualifier": "deceased_or_memorial", "evidence": good[:1]}
    assert research.decide(claimed, docs, {"annlee"}, "GB", config, today)[0] == "insufficient"


def test_duplicates_skip_before_any_paid_call(config, tmp_path, monkeypatch):
    journal = sqlite3.connect(tmp_path / "journal.db")
    journal.executescript("CREATE TABLE sends(handle TEXT); CREATE TABLE suppression(key TEXT);"
                          "INSERT INTO sends VALUES ('jaybrown.box'); INSERT INTO suppression VALUES ('handle:kidjones');")
    journal.commit()
    notion = FakeNotion([coach_page("coachdave_ifb")], [athlete_page("ironfistbc")])
    s, db, created, rows, bodies, _ = make(config, tmp_path, notion=notion, monkeypatch=monkeypatch)
    s.run(write=False, report=rows.append, max_gyms=1)
    assert bodies == [] and [r["outcome"] for r in rows] == ["duplicates only"]  # all known: no GPT call
    assert s.stats["duplicates_skipped"] == 4


def test_dry_run_results_are_written_by_the_next_live_run_without_new_research(config, tmp_path, monkeypatch):
    s, db, created, rows, bodies, _ = make(config, tmp_path, monkeypatch=monkeypatch)
    s.run(write=False, report=rows.append, max_gyms=1)
    assert len(bodies) == 1 and created == []
    config["dry_run"] = False
    s2, _, created2, rows2, bodies2, _ = make(config, tmp_path, monkeypatch=monkeypatch)
    s2.run(write=True, report=rows2.append, max_gyms=5)
    assert bodies2 == []  # no second GPT call: the gym was analysed and the results reused
    kinds = sorted(source for source, _ in created2)
    assert kinds == ["athletes", "coaches"]
    coach = next(props for source, props in created2 if source == "coaches")
    athlete = next(props for source, props in created2 if source == "athletes")
    assert coach["Status"]["select"]["name"] == "Review"
    assert athlete["Stage (AI Fills First)"]["select"]["name"] == "Review Hold"
    assert athlete["Personalised DM Angle"]["rich_text"][0]["text"]["content"] == "Won the ABA title (2026-11-15)"
    assert "https://ironfist.example.co.uk/team" in coach["Notes"]["rich_text"][0]["text"]["content"]
    assert db.execute("SELECT COUNT(*) FROM prospects WHERE page_id IS NOT NULL").fetchone()[0] == 2


def test_live_write_rechecks_notion_first(config, tmp_path, monkeypatch):
    config["dry_run"] = False
    notion = FakeNotion()
    s, db, created, rows, bodies, _ = make(config, tmp_path, notion=notion, monkeypatch=monkeypatch)
    real_query = notion.query

    def query(source, filter_=None):  # a person adds the coach while the run is researching
        if filter_ and source == COACHES:
            return [coach_page("coachdave_ifb")]
        return real_query(source, filter_)
    notion.query = query
    s.run(write=True, report=rows.append, max_gyms=1)
    assert [src for src, _ in created] == ["athletes"]


def test_robots_disallow_is_respected(config, monkeypatch):
    monkeypatch.setattr("sourcing.web.time.sleep", lambda s: None)
    http = FakeHTTP({"https://x.example/robots.txt": "User-agent: *\nDisallow: /", "https://x.example": HOME})
    assert Web(config, get=http).page("https://x.example") is None


def test_instagram_graph_is_optional_and_parses_profiles():
    assert InstagramGraph(token="", user_id="").profile("a") is None
    data = {"business_discovery": {"username": "a", "name": "A", "biography": "Coach", "followers_count": 900,
                                   "media": {"data": [{"timestamp": "2026-12-01T10:00:00+0000", "caption": "Fight night"}]}}}
    prof = InstagramGraph(token="t", user_id="1", get=lambda url: data).profile("a")
    assert prof["last_post"] == "2026-12-01" and "Post 2026-12-01: Fight night" in prof["text"]


def test_lock_prevents_overlapping_runs(tmp_path):
    import fcntl
    path = tmp_path / "sourcing.lock"
    first = open(path, "w")
    fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with pytest.raises(BlockingIOError):
        fcntl.flock(open(path, "w"), fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_overpass_mirror_fallback_and_failed_location_does_not_end_run(config, tmp_path, monkeypatch):
    s, db, created, rows, bodies, http = make(config, tmp_path, monkeypatch=monkeypatch)
    first, real = config["osm"]["endpoints"][0], s.web.get

    def flaky(url, data=None, limit=0):
        if url == first:
            from urllib.error import HTTPError
            raise HTTPError(url, 502, "Bad Gateway", {}, None)
        return real(url, data, limit)
    s.web.get = flaky
    assert len(s.web.osm_gyms(51.5, -0.1)) == 1  # the next mirror answered

    def down(url, data=None, limit=0):
        if data is not None:
            raise TimeoutError("read timed out")
        return real(url, data, limit)
    s.web.get = down
    summary = s.run(write=False, report=rows.append, max_gyms=1)
    assert summary["osm_errors"] == len(config["osm"]["locations"]) and summary["error"] is None
    assert db.execute("SELECT count(*) FROM osm").fetchone()[0] == 0  # failures are not cached


def test_crashed_run_is_still_recorded(config, tmp_path, monkeypatch):
    s, db, created, rows, bodies, http = make(config, tmp_path, monkeypatch=monkeypatch)
    s.analyse_gym = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        s.run(write=False, report=rows.append, max_gyms=1)
    summary = json.loads(db.execute("SELECT summary FROM runs").fetchone()[0])
    assert "boom" in summary["error"]
