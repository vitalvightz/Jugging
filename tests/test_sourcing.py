"""Offline tests for sourcing: a fake discovery database, fake OpenAI, fake Meta Graph and fake Notion."""
import copy
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from sourcing import research
from sourcing.instagram import Graph, candidates, handle_from_url
from sourcing.llm import Ledger, OpenAI
from sourcing.run import Known, Sourcer, connect, load_config

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
COACHES, ATHLETES = "418d6e718d27816c98fb000b08e2fb0b", "08d8b476129a42b0b980102b08ce4bd8"

# Discovery's athletes.db, as the live service creates it (columns the sourcing service reads).
DISCOVERY = """
CREATE TABLE athletes(user_id TEXT PRIMARY KEY, username TEXT, bio TEXT, source TEXT, matches TEXT, status TEXT,
  checked_at TEXT, is_private INTEGER, follower_count INTEGER, following_count INTEGER, follows_me INTEGER,
  i_follow INTEGER);
CREATE TABLE scan_targets(target_id TEXT, username TEXT, cursor TEXT, completed INTEGER, last_error TEXT,
  updated_at TEXT);
CREATE TABLE athlete_sources(user_id TEXT, target_id TEXT);
"""
PROFILES = [  # username, bio, status, private, followers, following, follows_me
    ("coachdave_ifb", "Head coach @ Iron Fist ABC 🥊 Our fighters won 3 golds at the 2026 NW Championships. Manchester | Online coaching packages for 15 adult fighters | weekly check-ins",
     "irrelevant", 0, 2400, 900, 0),
    ("jaybrown.box", "Amateur boxer 🥊 12-2 | ABA champ 2026 | Iron Fist ABC | Manchester", "qualified", 0, 800, 500, 1),
    ("kidjones", "Boxing 🥊 account managed by parents", "qualified", 0, 300, 400, 0),
    ("privatebox", "Pro boxer 🥊", "qualified", 1, 500, 400, 0),
    ("bakerybob", "Best sourdough in town", "irrelevant", 0, 100, 100, 0),
    ("blockedguy", "boxing fan", "blacklisted", 0, 100, 100, 0),
]


def discovery_db(path):
    db = sqlite3.connect(path)
    db.executescript(DISCOVERY)
    db.execute("INSERT INTO scan_targets VALUES ('t1', 'boxingtunes', NULL, 0, NULL, NULL)")
    for i, (u, bio, status, private, fol, fing, me) in enumerate(PROFILES):
        db.execute("INSERT INTO athletes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (str(i), u, bio, "boxingtunes", "", status, f"2026-12-0{i + 1}", private, fol, fing, me, 0))
        db.execute("INSERT INTO athlete_sources VALUES (?, 't1')", (str(i),))
    db.commit()
    db.close()
    return path


def ev(quote, supports, source=0):
    return {"source": source, "quote": quote, "supports": supports}


def answer(handle, kind, role, sport="Boxing", evidence=(), hook=None, disq=None, country="GB", name=None):
    return {"handle": handle, "type": kind, "name": name, "role": role, "sport": sport, "level": "amateur",
            "country_code": country, "city": None, "disqualifier": disq, "hook": hook, "evidence": list(evidence)}


def luna_answers():
    return {"profiles": [
        answer("coachdave_ifb", "coach", "head coach", name="Dave", evidence=[
            ev("Head coach @ Iron Fist ABC", "role"), ev("Head coach @ Iron Fist ABC", "authority"),
            *[ev("Online coaching packages for 15 adult fighters", k)
              for k in ("remote", "paid", "roster", "combat", "adult_team")], ev("weekly check-ins", "tracking"),
            ev("Our fighters won 3 golds at the 2026 NW Championships", "competitive"), ev("Manchester", "location")]),
        answer("jaybrown.box", "athlete", "fighter", hook="ABA champion 2026, trains at Iron Fist ABC", evidence=[
            ev("Amateur boxer 🥊 12-2", "role"), ev("ABA champ 2026", "competitive"), ev("Iron Fist ABC", "hook")]),
        answer("kidjones", "athlete", "fighter", disq="under_18", evidence=[ev("account managed by parents",
                                                                               "disqualifier")]),
        answer("madeup_handle", "athlete", "fighter", hook="Invented", evidence=[ev("Invented quote", "hook")]),
    ]}


def response(payload, usage=None):
    return {"status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(payload)}]}],
            "usage": usage or {"input_tokens": 10_000, "input_tokens_details": {"cached_tokens": 2_000},
                               "output_tokens": 1_000}}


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


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg["paths"] = {"data": str(tmp_path), "outreach_journal": str(tmp_path / "journal.db"),
                    "discovery_db": str(discovery_db(tmp_path / "athletes.db"))}
    return cfg


def make(config, tmp_path, notion=None, payload=None, graph=None):
    db = connect(tmp_path / "sourcing.db")
    ledger = Ledger(db, config, clock=lambda: NOW)
    bodies = []

    def post(body):
        bodies.append(body)
        return response(payload or luna_answers())
    created, rows = [], []
    s = Sourcer(config, db, notion or FakeNotion(), OpenAI(config, ledger, post=post, key="test"),
                graph or Graph(token="", user_id=""), clock=lambda: NOW, log=lambda *_: None,
                create=lambda source, props: created.append((source, props)) or {"id": f"page{len(created)}"})
    return s, db, created, rows, bodies


def test_handles_and_sop_config():
    assert handle_from_url("https://www.instagram.com/Coach.Dave/?hl=en") == "coach.dave"
    assert handle_from_url("https://instagram.com/p/abc123/") is None
    cfg = load_config()
    assert cfg["targets"] == {"coach": 50, "athlete": 25} and cfg["monthly_cap_gbp"] == 20.0
    assert "MMA" in cfg["athlete"]["sports"] and "S&C" not in cfg["athlete"]["sports"] and "max_followers" not in cfg["athlete"]
    assert cfg["dry_run"] is True


def test_candidates_come_from_discovery_read_only(config):
    path = config["paths"]["discovery_db"]
    before = open(path, "rb").read()
    rows = list(candidates(path, config["bio_keywords"]))
    assert [r["handle"] for r in rows][0] == "jaybrown.box"  # follows UNLXCK: first
    assert [r["handle"] for r in rows] == ["jaybrown.box", "kidjones", "coachdave_ifb"]
    coach_first = [r["handle"] for r in candidates(path, config["bio_keywords"], config["coach_bio_words"])]
    assert coach_first == ["coachdave_ifb", "kidjones", "jaybrown.box"]  # coach-like ("coach", "ABC") and other bios alternate
    handles = {r["handle"] for r in rows}
    assert handles == {"jaybrown.box", "coachdave_ifb", "kidjones"}  # no private, blacklisted or off-topic bios
    assert rows[0]["seed_detail"] == "follows UNLXCK"
    assert next(r for r in rows if r["handle"] == "kidjones")["seed_detail"] == "follower of @boxingtunes"
    assert open(path, "rb").read() == before
    db = sqlite3.connect(path)  # follower ranking: under 20k, then unknown (never guessed), then bigger accounts
    for i, (u, bio, fol) in enumerate([("bigclub_abc", "Boxing club ABC", 50_000), ("nocount_abc", "Boxing club ABC", None),
                                       ("smallclub_abc", "Boxing club ABC", 900),
                                       ("campfighter", "Pro boxer 🥊 fight camp for 20 Dec", 700)], 10):
        db.execute("INSERT INTO athletes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (str(i), u, bio, "boxingtunes", "", "qualified", "2026-12-09", 0, fol, 10, 0, 0))
    db.commit()
    db.close()
    ranked = [r["handle"] for r in candidates(path, config["bio_keywords"], config["coach_bio_words"], 20_000,
                                              config["athlete_fight_words"])]
    # coach-like bios by size (under 20k, unknown, bigger) alternate with others, upcoming fights and camps first
    assert ranked == ["coachdave_ifb", "campfighter", "jaybrown.box", "kidjones", "smallclub_abc", "nocount_abc",
                      "bigclub_abc"]
    assert next(r for r in candidates(path, config["bio_keywords"]) if r["handle"] == "nocount_abc")["followers"] is None


def test_dry_run_qualifies_from_quotes_and_writes_nothing(config, tmp_path):
    s, db, created, rows, bodies = make(config, tmp_path)
    summary = s.run(write=True, report=rows.append)  # dry_run = true in config wins over --write
    assert created == [] and len(bodies) == 1  # one batched Luna call
    verdicts = {r["handle"]: r["verdict"] for r in rows}
    assert verdicts == {"coachdave_ifb": "qualified", "jaybrown.box": "qualified", "kidjones": "disqualified"}
    assert summary["qualified"] == {"coach": 1, "athlete": 1}
    assert "@jaybrown.box" in bodies[0]["input"] and bodies[0]["model"] == "gpt-6-luna"
    assert summary["cost_per_qualified_usd"] == pytest.approx(0.00132 / 2)


def test_quotes_must_be_in_the_bio_and_sop_limits_apply(config):
    profile = {"handle": "x", "bio": "Amateur boxer at Star ABC, London", "followers": 900, "private": False}
    good = answer("x", "athlete", "fighter", hook="Trains at Star ABC", evidence=[
        ev("Amateur boxer", "role"), ev("Amateur boxer at Star ABC", "competitive"), ev("Star ABC", "hook")])
    assert research.decide(good, profile, config, NOW.date())[0] == "qualified"
    fake = answer("x", "athlete", "fighter", hook="Won a title", evidence=[
        ev("Amateur boxer", "role"), ev("Won the ABA title", "competitive"), ev("Won the ABA title", "hook")])
    assert research.decide(fake, profile, config, NOW.date())[:2] == ("insufficient", ["competitive", "hook"])
    assert research.decide(good, {**profile, "followers": 25_000}, config, NOW.date())[0] == "qualified"  # ranked, not cut
    mma = {**good, "sport": "MMA"}
    assert research.decide(mma, profile, config, NOW.date())[0] == "qualified"  # all combat sports
    other = answer("x", "athlete", "fighter", sport="Other", evidence=[ev("Amateur boxer", "role")])
    assert research.decide(other, profile, config, NOW.date())[0] == "disqualified"
    for bio in ("Parent Managed account 🥊 36kg", "Boxer, 15 yrs old", "U15 champ", "account run by my dad"):
        child = research.decide(good, {**profile, "bio": bio + " Amateur boxer at Star ABC, London"}, config, NOW.date())
        assert child[:2] == ("disqualified", ["under_18"]), bio
    # Match the running VPS rule: a standalone youth-group marker blocks athlete candidates.
    for bio in ("Amateur boxer at Star ABC, London | U16 squad", "Amateur boxer at Star ABC, London | U14 coach"):
        assert research.decide(good, {**profile, "bio": bio}, config, NOW.date())[:2] == (
            "disqualified", ["under_18"],
        ), bio
    abroad = {**good, "country_code": "DE", "evidence": good["evidence"] + [ev("London", "location")]}
    assert research.decide(abroad, profile, config, NOW.date())[0] == "disqualified"
    novice = answer("x", "athlete", "fighter", hook="Trains at Star ABC", evidence=[
        ev("Amateur boxer", "role"), ev("0-0", "competitive"), ev("Star ABC", "hook")])
    assert research.decide(novice, {**profile, "bio": "Amateur boxer 0-0 Star ABC"}, config,
                           NOW.date())[:2] == ("insufficient", ["competitive"])
    coach = answer("c", "coach", "coach", evidence=[ev("Boxing coach", "role")])
    for bio in ("Boxing coach, London", "Boxing coach, London | U16 squad"):
        assert research.decide(coach, {**profile, "bio": bio}, config, NOW.date())[0] == "qualified", bio
    # Disqualifiers win over missing evidence, so they aren't rechecked every 30 days.
    junior = {**fake, "disqualifier": "under_18"}
    assert research.decide(junior, profile, config, NOW.date())[:2] == ("disqualified", ["under_18"])


def test_meta_posts_prove_activity_and_date_the_hook(config, tmp_path):
    posts = {"business_discovery": {"name": "Jay Brown", "followers_count": 820, "media": {"data": [
        {"timestamp": "2026-11-29T18:00:00+0000", "caption": "Won on points at York Hall tonight 🥊",
         "permalink": "https://www.instagram.com/p/abc/"}]}}}
    graph = Graph(get=lambda url: posts, token="t", user_id="1")
    payload = {"profiles": [answer("jaybrown.box", "athlete", "fighter", hook="Won on points at York Hall",
                                   evidence=[ev("Amateur boxer 🥊 12-2", "role"), ev("ABA champ 2026", "competitive"),
                                             ev("Won on points at York Hall", "hook", source=1)])]}
    s, db, created, rows, bodies = make(config, tmp_path, payload=payload, graph=graph)
    s.run(write=False, report=rows.append, max_profiles=3)
    row = rows[0]
    assert row["verdict"] == "qualified" and row["posts_checked"] == 1 and row["name"] == "Jay Brown"
    assert row["evidence"][2]["date"] == "2026-11-29" and "post 1 (2026-11-29)" in bodies[0]["input"]
    # Posts available but none in the last 90 days: activity is missing.
    posts["business_discovery"]["media"]["data"][0]["timestamp"] = "2026-06-01T18:00:00+0000"
    (tmp_path / "x").mkdir()
    s2, *_ = make(config, tmp_path / "x", payload=payload, graph=graph)
    rows2 = []
    s2.run(write=False, report=rows2.append, max_profiles=3)
    assert rows2[0]["verdict"] == "insufficient" and rows2[0]["missing"] == ["activity"]


def test_duplicates_skip_before_any_paid_call(config, tmp_path):
    notion = FakeNotion(coaches=[coach_page("coachdave_ifb")], athletes=[athlete_page("kidjones")])
    journal = sqlite3.connect(tmp_path / "journal.db")
    journal.executescript("CREATE TABLE sends(handle TEXT); CREATE TABLE suppression(key TEXT);"
                          "INSERT INTO sends VALUES ('jaybrown.box');")
    journal.commit()
    s, db, created, rows, bodies = make(config, tmp_path, notion=notion)
    summary = s.run(write=False, report=rows.append)
    assert bodies == [] and rows == [] and summary["duplicates_skipped"] == 3


def test_dry_run_results_are_written_by_the_next_live_run_without_new_research(config, tmp_path):
    s, db, created, rows, bodies = make(config, tmp_path)
    s.run(write=False, report=rows.append)
    config["dry_run"] = False
    s2, _, created2, rows2, bodies2 = make(config, tmp_path)
    s2.run(write=True, report=rows2.append)
    assert bodies2 == []  # reused, not paid for again
    coach = next(props for source, props in created2 if source == "coaches")
    athlete = next(props for source, props in created2 if source == "athletes")
    assert coach["Status"]["select"]["name"] == "To Contact" and coach["Coach / Gym"]["title"][0]["text"]["content"] == "Dave"
    assert "customer | 80/100 priority | DM online" in coach["Notes"]["rich_text"][0]["text"]["content"]
    assert "remote athletes" in coach["Draft DM"]["rich_text"][0]["text"]["content"]
    assert athlete["Stage (AI Fills First)"]["select"]["name"] == "Review Hold"
    assert athlete["Source"]["select"]["name"] == "Existing follower"
    assert athlete["Personalised DM Angle"]["rich_text"][0]["text"]["content"] == \
        "ABA champion 2026, trains at Iron Fist ABC"
    note = athlete["Notes"]["rich_text"][0]["text"]["content"]
    assert "Activity unverified" in note and "ABA champ 2026" in note


def test_live_write_rechecks_notion_first(config, tmp_path):
    config["dry_run"] = False
    notion = FakeNotion()
    s, db, created, rows, bodies = make(config, tmp_path, notion=notion)
    notion.data[COACHES].append(coach_page("coachdave_ifb", "Other name"))  # added after the run's index was built
    s.run(write=True, report=rows.append)
    assert [source for source, _ in created] == ["athletes"]


def test_spend_and_budget_cap(config, tmp_path):
    s, db, created, rows, bodies = make(config, tmp_path)
    s.run(write=False, report=rows.append)
    assert db.execute("SELECT usd FROM spend").fetchone()[0] == pytest.approx((8_000 * 0.10 + 2_000 * 0.01
                                                                              + 1_000 * 0.50) / 1e6)
    db.execute("DELETE FROM prospects")
    db.execute("INSERT INTO spend VALUES ('2026-12-05T00:00:00', 'analysis', 24.999, '{}')")
    s2, _, _, rows2, bodies2 = make(config, tmp_path)
    summary = s2.run(write=False, report=rows2.append)
    assert bodies2 == [] and "monthly cap" in summary["stopped_by_budget"]


def test_batch_that_runs_out_of_tokens_is_split_not_fatal(config, tmp_path):
    s, db, created, rows, bodies = make(config, tmp_path)
    real = s.llm.post

    def post(body):
        if body["input"].count("bio (0)") > 1:  # too long for one answer
            bodies.append(body)
            return {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [],
                    "usage": {"input_tokens": 100, "output_tokens": 12_000}}
        return real(body)
    s.llm.post = post
    summary = s.run(write=False, report=rows.append)
    assert summary["error"] is None and summary["batches_split"] >= 1
    assert {r["handle"]: r["verdict"] for r in rows} == {
        "coachdave_ifb": "qualified", "jaybrown.box": "qualified", "kidjones": "disqualified"}
    assert db.execute("SELECT COUNT(*) FROM spend").fetchone()[0] == len(bodies)  # failed calls are still counted


def test_crashed_run_is_still_recorded(config, tmp_path):
    s, db, created, rows, bodies = make(config, tmp_path)
    s.analyse = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        s.run(write=False, report=rows.append)
    assert "boom" in json.loads(db.execute("SELECT summary FROM runs").fetchone()[0])["error"]


def test_lock_prevents_overlapping_runs(tmp_path):
    import fcntl
    path = tmp_path / "sourcing.lock"
    first = open(path, "w")
    fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with pytest.raises(BlockingIOError):
        fcntl.flock(open(path, "w"), fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_coach_target_met_spends_the_rest_on_athletes(config, tmp_path):
    config = {**config, "targets": {"coach": 0, "athlete": 25}}
    s, db, created, rows, bodies = make(config, tmp_path)
    s.run(write=False, report=rows.append)
    assert {r["handle"] for r in rows} == {"kidjones"}  # coach-like bios are skipped once coaches are done


def test_partner_outside_customer_markets_needs_evidence(config):
    bio = "Pakistan Boxing Federation | Performance Director | coach development across 32 clubs | national team"
    a = answer("director", "coach", "federation", country="PK", evidence=[
        ev("Pakistan Boxing Federation | Performance Director", "role"), ev("Performance Director", "pilot"),
        ev("coach development", "development"), ev("32 clubs", "network"), ev("national team", "circuit")])
    profile = {"bio": bio, "private": False}
    verdict, _, evidence = research.decide(a, profile, config, NOW.date())
    fit = research.assess(a, evidence)
    assert verdict == "qualified" and fit["score"] == 85 and fit["route"] == "federation"
    assert research.decide(a, dict(profile, bio=bio.replace("32 clubs", "one club").replace(
        "Performance Director", "volunteer")), config, NOW.date())[0] == "insufficient"
    assert research.decide(dict(a, role="coach"), profile, config, NOW.date())[0] == "disqualified"


@pytest.mark.parametrize("text,count", [("25 adult fighters", 25), ("5 fighters", 5), ("100 members", None),
                                       ("coached 200 fighters over the years", None), ("10 junior fighters", None)])
def test_roster_and_routing(text, count):
    a = luna_answers()["profiles"][0]
    evidence = [e for e in a["evidence"] if e["supports"] != "roster"] + [ev(text, "roster")]
    fit = research.assess(a, evidence)
    assert fit["roster"] == count and fit["route"] == ("large" if count == 25 else "online")
    assert research.assess(a, evidence + [ev("Using CoachLogik", "software")])["route"] == "software"


def test_exclusions_and_unverified_intent(config):
    a = luna_answers()["profiles"][0]
    profile = {"bio": PROFILES[0][1], "private": False, "posts": [
        {"date": "2026-01-01", "caption": "limited spaces"}, {"date": "2026-12-01", "caption": "boxing"}]}
    a["evidence"].extend([ev("limited spaces", "limited", 1), ev("CoachLogik", "software")])
    verdict, _, evidence = research.decide(a, profile, config, NOW.date())
    assert verdict == "qualified" and research.assess(a, evidence)["route"] == "online"
    assert research.decide(dict(a, disqualifier="kids_only_program"), profile, config, NOW.date())[0] == "disqualified"
    assert research.decide(a, dict(profile, bio="Head coach @ Iron Fist ABC"), config, NOW.date())[0] == "insufficient"


def test_cached_role_only_lead_cannot_bypass_new_rules(config, tmp_path):
    s, db, created, rows, _ = make(config, tmp_path)
    s.run(write=False, report=rows.append)
    data = json.loads(db.execute("SELECT data FROM prospects WHERE type='coach'").fetchone()[0])
    data["prospect"]["evidence"] = [ev("Head coach @ Iron Fist ABC", "role")]
    db.execute("UPDATE prospects SET data=? WHERE type='coach'", (json.dumps(data),))
    s.promote({"coach": 0, "athlete": 0}, rows.append, Known(s.notion, config, db, NOW.date()))
    assert not any(source == "coaches" for source, _ in created)
    assert db.execute("SELECT verdict FROM prospects WHERE type='coach'").fetchone()[0] == "insufficient"


def test_cta_split_is_stable_and_only_changes_the_close():
    from sourcing.distribution import CTA, MESSAGES, PARTNER_ROLES, draft
    a = luna_answers()["profiles"][0]
    variants = {}
    for i in range(20):
        fit = research.assess(dict(a, handle=f"coach{i}"), a["evidence"])
        assert fit == research.assess(dict(a, handle=f"@COACH{i}"), a["evidence"])
        variants[fit["cta"]] = draft(fit)
    assert set(variants) == {"A", "B"}
    assert len({msg.split("\n\n")[0] for msg in variants.values()}) == 1
    for route in MESSAGES.keys() - PARTNER_ROLES.keys():
        for key, close in CTA.items():
            msg = draft(dict(fit, route=route, cta=key))
            assert msg.count("?") == 1 and msg.endswith(close)
    partner = research.assess(dict(a, role="national"), [ev("limited spaces", "limited")])
    assert partner["cta"] is None and "spaces fill up" in draft(partner)


def test_pathway_report_routing(config):
    bio = "GB boxing coach\nEngland boxing pathway coach\nABT performance program manager\nEngland Boxing level 3"
    a = answer("example", "coach", "coach", evidence=[ev("GB boxing coach", "role")])
    profile = {"bio": bio, "private": False}
    routed = research.route_coach(a, profile)
    verdict, _, evidence = research.decide(routed, profile, config, NOW.date())
    fit = research.assess(routed, evidence)
    assert (verdict, fit["lane"], fit["tier"], fit["score"]) == ("qualified", "partner", "priority", 20)
    assert research.route_coach(a, {"bio": "England Boxing Affiliated 🥊\nAmateur boxing pathway"}) == a
    assert research.route_coach(a, {"bio": "Former GB boxing coach"}) == a


def test_web_sources_dedup_and_isolation(config, tmp_path):
    import io
    from sourcing.web import discover
    from sourcing.run import Known
    s, db, created, _, _ = make(config, tmp_path)
    known = Known(FakeNotion(), config, db, NOW.date())
    report = tmp_path / "input.jsonl"
    report.write_text(json.dumps(dict(type="coach", handle="example", verdict="insufficient",
                                      sport="Boxing", bio="GB boxing coach")))
    def fake(body):
        assert body["model"] == "gpt-6-luna"
        assert body["max_tool_calls"] == 1
        return {"status": "completed", "usage": {"input_tokens": 100, "output_tokens": 100}, "output": [
            {"type": "web_search_call", "action": {"sources": [{"url": "https://example.org/staff"}]}},
            {"type": "message", "content": [{"text": "ABC | partner | director | clubs | https://example.org/staff\n"
              "Fake | customer | owner | pricing | https://invented.org"}]}]}
    s.llm.post = fake
    out = io.StringIO()
    discover(s.llm, known, out, report, 7, "boxing", "UK")
    row = json.loads(out.getvalue())
    assert row["lookup_handle"] == "example" and row["verdict"] == "research" and row["name"] == "ABC"
    assert db.execute("SELECT COUNT(*) FROM spend WHERE kind='web'").fetchone()[0] == 7
    assert db.execute("SELECT SUM(usd) FROM spend WHERE kind='web'").fetchone()[0] == pytest.approx(7 * 0.01006)
    assert not created and not db.execute("SELECT * FROM prospects").fetchall()


def test_coach_only_skips_athlete_queue(config, tmp_path):
    config["targets"]["athlete"] = 0
    s, _, _, rows, bodies = make(config, tmp_path)
    s.run(write=False, report=rows.append)
    assert "@kidjones" not in bodies[0]["input"]
    assert s.stats["graph_enabled"] is False


def test_web_roles_and_evidence():
    from sourcing.web import clean_lead
    row = dict(role="Director; oversees three clubs", evidence="https://example.org", lane="customer")
    for source in ("management", "federation"):
        lead = clean_lead(dict(row, source=source))
        assert lead["lane"] == "partner"
    lead = clean_lead(dict(row, source="linkedin"))
    assert lead["role"] == "Director" and lead["evidence"] == "oversees three clubs"
    lead = clean_lead(dict(row, source="online", evidence="Paid programmes https://example.org"))
    assert lead["lane"] == "customer" and lead["evidence"] == "Paid programmes"


def test_campaign_mix_and_rotation():
    from collections import Counter
    from datetime import timedelta
    from sourcing.campaign import plan, SOFTWARE, PARTNERS, SPORTS, COMMERCIAL
    day = NOW.date()
    counts = Counter()
    for segment, amount, *_ in plan(day, 100):
        counts[segment] += amount
    assert counts == dict(strength=25, online=20, federation=25, team=15, education=10, management=5)
    month = [row for d in range(30) for row in plan(day + timedelta(days=d), 25)]
    assert {row[2] for row in month} == set(PARTNERS + COMMERCIAL)
    assert {row[3] for row in month} == set(SPORTS)
    assert all(any(tool in row[4] for row in month) for tool in SOFTWARE)
    assert sum(r[1] for r in plan(day, 25)) == 25


def test_campaign_contact_proof_review_and_dedup(config, tmp_path, monkeypatch):
    import io
    from sourcing import campaign
    from sourcing.run import Known
    from outreach.notion import text
    person = dict(luna_answers()["profiles"][0], name="Dave Smith", business_email="coach@example.org",
                  instagram="https://instagram.com/nonexistent", linkedin=None, organisation="Iron Fist ABC")
    person["evidence"].extend([ev("coach@example.org", "contact"), ev("Using CoachLogik", "software")])
    s, db, created, _, _ = make(config, tmp_path, payload={"profiles": [person]})
    lead = dict(name="Dave Smith", url="https://example.org/staff", role="head coach", lane="customer")
    page = "Dave Smith " + PROFILES[0][1]
    row = campaign.qualify(s.llm, lead, page + " othercoach@example.org")
    assert not row["contacts"] and not row["draft"] and "professional contact" in row["missing"]
    assert row["fit"]["intent"] is None
    monkeypatch.setattr(campaign.web, "search", lambda *_: iter([lead]))
    monkeypatch.setattr(campaign, "read_page", lambda url: page + " coach@example.org Using CoachLogik")
    def run(write):
        report = io.StringIO()
        stats = campaign.run_campaign(s, Known(s.notion, config, db, NOW.date()), report, 25, write)
        return stats, [json.loads(line) for line in report.getvalue().splitlines()]
    stats, rows = run(True)
    assert not stats["live"] and not created and len(rows) == 1
    assert rows[0]["fit"]["scores"] == dict(customer=80, partner=5)
    assert rows[0]["fit"]["route"] == "software"
    config["dry_run"] = False
    assert run(False)[0]["written"] == 0
    assert run(True)[0]["written"] == 1
    props = created[0][1]
    assert "Instagram" not in props and text(props, "Status") == "To Contact"
    assert "coach@example.org" in text(props, "Notes") and lead["url"] in text(props, "Notes")
    assert text(props, "Draft DM") == rows[0]["draft"]
    assert run(True)[0]["written"] == 0 and len(created) == 1
    assert s.write("coach", person, [], {}) is None


def test_campaign_rejects_duplicate_contact_and_stops_at_cap(config, tmp_path, monkeypatch):
    import io
    from sourcing import campaign
    from sourcing.run import Known, rich
    page = coach_page("already")
    page["properties"]["Notes"] = rich("Contact: coach@example.org")
    person = dict(luna_answers()["profiles"][0], name="Dave Smith", business_email="coach@example.org",
                  instagram=None, linkedin=None, organisation=None)
    s, db, created, _, _ = make(config, tmp_path, notion=FakeNotion([page]), payload={"profiles": [person]})
    known = Known(s.notion, config, db, NOW.date())
    s.llm.ledger.cap = 0.001
    assert campaign.run_campaign(s, known, io.StringIO(), 1, False)["stopped_by_budget"]
    s.llm.ledger.cap = 25
    monkeypatch.setattr(campaign.web, "search", lambda *_: iter([dict(name="Dave Smith", url="https://example.org")]))
    monkeypatch.setattr(campaign, "read_page", lambda _: "Dave Smith coach@example.org " + PROFILES[0][1])
    assert campaign.run_campaign(s, known, io.StringIO(), 1, False)["duplicates"] == 1
    assert not created


def test_public_page_excludes_social_private_and_scripts(monkeypatch):
    from sourcing import pages
    monkeypatch.setattr(pages.socket, "gethostbyname", lambda _: "127.0.0.1")
    for url in ("https://example.org/", "http://example.org/", "https://uk.linkedin.com/in/example",
                "https://user@example.org", "https://example.org:8080/"):
        assert not pages.read_page(url)
    parser = pages.PublicText()
    parser.feed('<script>secret</script><a href="mailto:coach@example.org">coach</a>')
    assert parser.parts == ["coach@example.org", "coach"]


def test_unavailable_page_dedupe_does_not_block_live_research(config, tmp_path, monkeypatch):
    import io
    from sourcing import campaign
    from sourcing.run import Known
    s, db, created, _, _ = make(config, tmp_path)
    known = Known(s.notion, config, db, NOW.date())
    monkeypatch.setattr(campaign.web, "search", lambda *_: iter([dict(name="Dave Smith", url="https://example.org")]))
    monkeypatch.setattr(campaign, "read_page", lambda _: "")
    config["dry_run"] = False
    first = campaign.run_campaign(s, known, io.StringIO(), 1, False)
    assert first["qualified"] == 0 and sum(first["found"].values()) == 1
    assert campaign.run_campaign(s, known, io.StringIO(), 1, False)["duplicates"] == 1
    assert campaign.run_campaign(s, known, io.StringIO(), 1, True)["written"] == 1
    props = created[0][1]
    assert props["Status"]["select"]["name"] == "Review"
    assert props["Commercial Score"]["number"] is None
    assert "Draft DM" not in props and "Instagram" not in props
    assert "page unavailable" in props["Notes"]["rich_text"][0]["text"]["content"]
    assert campaign.run_campaign(s, known, io.StringIO(), 1, True)["written"] == 0


def test_partner_intent_outranks_institution_with_both_scores():
    from sourcing.distribution import draft
    a = answer("director", "coach", "national")
    evidence = [ev("National team head coach for boxing", "role"), ev("national team", "circuit"),
                ev("head coach", "authority"), ev("Using CoachLogik", "software"), ev("10 clubs", "network")]
    fit = research.assess(a, evidence)
    assert fit["scores"] == dict(customer=25, partner=40)
    assert fit["route"] == "software" and "current software" in draft(fit)


def test_sport_focus_including_old_config_and_mixed_teams(config, tmp_path):
    from sourcing.campaign import SPORTS
    from sourcing.web import searches
    assert set(SPORTS) == {"Boxing", "MMA", "Muay Thai", "Kickboxing"}
    path = discovery_db(tmp_path / "focus.db")
    with sqlite3.connect(path) as db:
        for i, bio in enumerate(("BJJ coach", "Wrestling coach", "MMA and wrestling coach", "Boxing and BJJ coach")):
            db.execute("INSERT INTO athletes(user_id, username, bio, status) VALUES (?,?,?,?)",
                       (str(50+i), f"club{i}", bio, "qualified"))
    found = {p["handle"] for p in candidates(path, config["bio_keywords"])}
    assert {"club2", "club3"} <= found and not {"club0", "club1"} & found
    for sport in ("BJJ", "Wrestling"):
        with pytest.raises(ValueError):
            list(searches(None, sport, "UK"))
        for kind in ("coach", "athlete"):
            config[kind]["sports"].append(sport)
            a = dict(luna_answers()["profiles"][int(kind == "athlete")], sport=sport)
            assert research.decide(a, {"bio": PROFILES[0][1], "private": False}, config, NOW.date())[0] == "disqualified"


def test_paid_unknown_roster_and_mixed_sports(config):
    facts = [ev("Owner of Example S&C", "role"), ev("Combat sports, Jiu Jitsu, Wrestling", "combat"),
             ev("Coached MMA and Muay Thai champs", "elite"), ev("$29 / mo", "paid"),
             ev("Virtual gym", "remote"), ev("Delivered through TrainHeroic", "software")]
    a = answer("example", "coach", "S&C coach", sport="S&C", evidence=facts)
    profile = {"private": False, "bio": " | ".join(e["quote"] for e in facts)}
    verdict, _, evidence = research.decide(a, profile, config, NOW.date())
    fit = research.assess(a, evidence)
    assert verdict == "qualified" and fit["tier"] == "priority" and fit["score"] == 70
    assert fit["roster"] is None and fit["adult_team"] == "unknown"
    for flag in ("kids_only_program", "recreational_only", "under_18"):
        assert research.decide(dict(a, disqualifier=flag), profile, config, NOW.date())[0] == "disqualified"
    assert research.decide(a, dict(profile, bio="Kids only | " + profile["bio"]), config, NOW.date())[0] == "disqualified"
    assert research.decide(a, dict(profile, bio=profile["bio"].replace("MMA and Muay Thai", "BJJ")), config,
                           NOW.date())[0] == "disqualified"


def test_qualification_boundaries_and_negative_signals():
    a = answer("example", "coach", "coach")
    base = [ev("Boxing coach", "role"), ev("$60 per week", "paid")]
    remote = base + [ev("Online coaching", "remote")]
    assert research.assess(a, remote)["tier"] == "qualified"
    fit = research.assess(a, remote + [ev("We track key performance metrics", "tracking")])
    assert fit["tier"] == "qualified" and fit["score"] == 45
    software = base + [ev("Delivered through TrainHeroic", "software")]
    assert research.assess(a, software)["tier"] == "qualified"
    assert research.assess(a, software + [ev("3 fighters", "roster")])["gaps"] == []
    assert "software" not in research.assess(a, base + [ev("No longer using TrainHeroic", "software")])["signals"]
    assert research.assess(a, [ev("Boxing coach", "role")])["tier"] == "qualified"


def test_national_context_kept_for_research_only(config):
    evidence = [ev("Coaches at camp", "role"), ev("National boxing squad", "combat")]
    a = answer("example", "coach", "coach", country="PK", evidence=evidence)
    profile = {"private": False, "bio": "Coaches at camp | National boxing squad"}
    verdict, missing, _ = research.decide(a, profile, config, NOW.date())
    assert verdict == "insufficient" and "verify national programme role" in missing
    assert research.decide(a, dict(profile, bio="Coaches at camp"), config, NOW.date())[0] == "disqualified"


def test_campaign_retries_shortfall_and_bounds_spending(config, tmp_path, monkeypatch):
    import io
    from sourcing import campaign
    from sourcing.run import Known
    s, db, _, _, _ = make(config, tmp_path)
    known = Known(s.notion, config, db, NOW.date())
    cap = s.llm.ledger.cap
    calls = []
    def search(client, query, extra):
        client.ledger.check(0.12)
        calls.append(query)
        if len(calls) == 2:
            yield {"name": "Example Coach", "url": "https://example.org/staff"}
    monkeypatch.setattr(campaign.web, "search", search)
    monkeypatch.setattr(campaign, "read_page", lambda url: "")
    stats = campaign.run_campaign(s, known, io.StringIO(), 1, False)
    assert stats["refill_searches"] == 1 and sum(stats["found"].values()) == 1
    assert calls[0] != calls[1] and s.llm.ledger.cap == cap
    config["campaign_cap_usd"] = 0.05
    assert campaign.run_campaign(s, known, io.StringIO(), 1, False)["stopped_by_budget"]
    assert s.llm.ledger.cap == cap


@pytest.mark.parametrize("offer,expected", [
    ("$27 / mo Start My 7-Day Free Trial", True),
    ("Free trial then £120/month", True),
    ("Free 14-day trial, €19 per month", True),
    ("Free trial", False), ("Free package worth $120", False),
    ("$0/month", False), ("Was $50 now free", False),
    ("$40/month", True), ("Apply to join", False),
])
def test_paid_trials(offer, expected):
    a = answer("example", "coach", "coach")
    fit = research.assess(a, [ev("Boxing coach", "role"), ev(offer, "paid"),
                              ev("Delivered through TrainHeroic", "software")])
    assert ("paid" in fit["signals"]) is expected
    assert fit["tier"] == "qualified"


def test_history_requires_matching_handle_and_name_and_fresh_evidence():
    from collections import defaultdict
    from datetime import timedelta
    from sourcing.history import remember, rescore, queue
    day = NOW.date()
    memory = defaultdict(list)
    row = dict(name="Test Jones", handle="coachj", sport="S&C", role="S&C coach", url="https://example.org/a",
               contacts={"instagram": "https://instagram.com/coachj"}, verdict="insufficient",
               missing=[], fit={}, evidence=[ev("$68/mo", "paid"), ev("TrainHeroic", "software"),
                                             ev("25 adult fighters", "roster")])
    remember(memory, row, day)
    current = dict(row, name="Coach Jones", url="https://example.org/b",
                   evidence=[ev("Online boxing coach", "role"), ev("Apply today", "paid")])
    merged = rescore(current, memory, day)
    assert queue(merged) == "qualified" and merged["fit"]["roster"] is None
    assert merged["evidence"][-1]["url"] == row["url"]
    for change in (dict(name="Other Jones"), dict(handle="different"), dict(contacts={})):
        assert "paid" not in rescore(dict(current, **change), memory, day)["fit"]["signals"]
    free = dict(current, evidence=[ev("Boxing coach", "role"), ev("Now free", "paid")])
    assert "paid" not in rescore(free, memory, day)["fit"]["signals"]
    assert rescore(dict(current, contacts={}), memory, day)["verdict"] != "qualified"
    assert rescore(dict(current, verdict="disqualified"), memory, day)["verdict"] == "disqualified"
    assert "paid" not in rescore(current, memory, day + timedelta(days=31))["fit"]["signals"]


def test_first_pass_searches_every_segment_before_followups(config, tmp_path, monkeypatch):
    import io
    from sourcing import campaign
    from sourcing.run import Known
    s, db, _, _, _ = make(config, tmp_path)
    queries = []
    def search(client, query, extra):
        queries.append(query)
        yield dict(name=f"Test Person {len(queries)}", role="Federation director",
                   url=f"https://example.org/{len(queries)}", evidence="unconfirmed")
    monkeypatch.setattr(campaign.web, "search", search)
    monkeypatch.setattr(campaign, "read_page", lambda url: "")
    out = io.StringIO()
    result = campaign.run_campaign(s, Known(s.notion, config, db, NOW.date()), out, 100, False)
    first = [json.loads(line)["segment"] for line in out.getvalue().splitlines()[:6]]
    assert set(first) == set(campaign.QUERIES)
    assert all("official coach staff contact" not in q for q in queries[:20])
    assert result["contact_searches"] == 2 and result["refill_searches"] == 6
    assert result["promising"] == 26 and result["qualified"] == 0


def test_replay_dry_and_live_history_isolated(tmp_path):
    from sourcing.history import reports
    path = tmp_path / "campaign-20261210-080000.jsonl"
    path.write_text('{"name":"old"}\n{"name":"live","live":true}\n')
    assert [row["name"] for _, row in reports(tmp_path, NOW.date())] == ["old"]
    assert [row["name"] for _, row in reports(tmp_path, NOW.date(), True)] == ["live"]


def test_worldwide_and_institutional_priority(config):
    a = answer("example", "coach", "coach", country="ID",
               evidence=[ev("Muay Thai coach", "role"), ev("$400 per month", "paid"),
                         ev("Online coaching worldwide", "remote")])
    a["sport"] = "Muay Thai"
    profile = {"private": False, "bio": "Muay Thai coach | $400 per month | Online coaching worldwide"}
    assert research.decide(a, profile, config, NOW.date())[0] == "qualified"
    assert research.decide(a, dict(profile, bio="Muay Thai coach | $400 per month"), config, NOW.date())[0] == "disqualified"
    from sourcing.campaign import source_key
    assert source_key("https://example.org/staff?utm_source=openai&coach=2#bio") == "https://example.org/staff?coach=2"


def test_import_saved_repeat_is_safe(config, tmp_path):
    from sourcing.campaign import import_review
    from sourcing.run import Known
    s, db, created, _, bodies = make(config, tmp_path)
    folder = tmp_path / "reports"
    folder.mkdir()
    row = dict(name="Test Person", role="federation", sport="Boxing", verdict="insufficient",
               market_query="Pakistan", sport_query="Boxing", segment="federation",
               url="https://example.org/staff", fit={}, missing=[],
               contacts={"business_email": "office@example.org"},
               evidence=[ev("Boxing Federation Secretary General", "role")])
    for suffix in ("070000", "080000"):
        (folder / f"campaign-20261210-{suffix}.jsonl").write_text(json.dumps(row))
    def run(write):
        return list(import_review(s, Known(s.notion, config, db, NOW.date()), folder, write))
    assert len(run(False)) == len(run(True)) == 1
    assert not created and not bodies
    config["dry_run"] = False
    assert len(run(True)) == 1 and len(created) == 1 and not run(True)
    assert created[0][1]["Status"]["select"]["name"] == "Review"


def test_coach_status_boundary():
    from sourcing.distribution import coach_status
    assert coach_status({"score": 29}) == "Review"
    assert coach_status({"score": 30}) == "To Contact"


def test_specialist_bio_in_coaches_only(config):
    path = config["paths"]["discovery_db"]
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO athletes(user_id, username, bio, status) VALUES (?,?,?,?)",
                   ("99", "specialist", "Technical director | national selector", "irrelevant"))
    rows = candidates(path, config["bio_keywords"], config["coach_bio_words"])
    assert next(r for r in rows if r["handle"] == "specialist")["coach_like"]


def test_web_contact_without_instagram_matches_ig_full_name(config, tmp_path):
    page = coach_page("", "Dave Smith")
    page["properties"]["Business Email"] = {"email": "Dave@example.org"}
    payload = luna_answers()
    payload["profiles"][0]["name"] = "Dave Smith"
    s, db, created, rows, _ = make(config, tmp_path, FakeNotion([page]), payload)
    assert "dave@example.org" in Known(s.notion, config, db, NOW.date()).contacts
    config["dry_run"] = False
    result = s.run(True, rows.append)
    assert result["qualified"]["coach"] == 0
    assert all(source != "coaches" for source, _ in created)


def test_import_promising_and_research(config, tmp_path):
    from sourcing.campaign import import_review

    s, db, created, _, bodies = make(config, tmp_path)
    row = dict(verdict="research", url="https://example.org/staff", fit={},
               contacts={}, missing=["professional contact"], evidence="Public search snippet")
    rows = [dict(row, name="Test Coach", role="Boxing coach"),
            dict(row, name="Test Director", role="Federation director"),
            dict(row, name="Disqualified Lead", verdict="disqualified")]
    report = tmp_path / "campaign-20261210-080000.jsonl"
    report.write_text("\n".join(map(json.dumps, rows)))

    def run(write):
        return list(import_review(s, Known(s.notion, config, db, NOW.date()), tmp_path, write))

    assert {r["queue"] for r in run(True)} == {"promising", "research"}
    assert not created
    config["dry_run"] = False
    assert len(run(True)) == 2 and not run(True)
    assert all(p["Status"]["select"]["name"] == "Review" for _, p in created)
    assert not bodies


def test_review_research_updates_existing_page_after_verification(config, tmp_path, monkeypatch):
    from sourcing import campaign
    from outreach.notion import text

    page = coach_page("coachdave_ifb", "Dave Smith")
    page["properties"]["Instagram"]["url"] = None
    page["properties"]["Status"]["select"]["name"] = "Review"
    page["properties"]["Notes"] = {"rich_text": [{"plain_text": "Original notes"}]}
    notion = FakeNotion([page])
    patches = []
    monkeypatch.setattr(notion, "get", lambda page_id: page, raising=False)
    monkeypatch.setattr(notion, "patch", lambda page_id, fields: patches.append((page_id, fields)), raising=False)
    person = dict(luna_answers()["profiles"][0], name="Dave Smith", business_email="coach@example.org",
                  instagram=None, linkedin=None, organisation=None)
    s, db, created, rows, _ = make(config, tmp_path, notion, {"profiles": [person]})
    db.execute("INSERT INTO campaign_written VALUES (?,?)", ("name:dave smith", page["id"]))
    monkeypatch.setattr(campaign.web, "search", lambda *_: iter([
        dict(name="Other Person", url="https://example.org/other"),
        dict(name="Dave Smith", url="https://example.org/dave"),
    ]))
    monkeypatch.setattr(campaign, "read_page", lambda _: "Dave Smith coach@example.org " + PROFILES[0][1])
    assert s.review(6, True, rows.append)["promoted"] == 0  # dry-run config wins
    assert rows[-1]["coach_status"] == "To Contact" and not patches
    config["dry_run"] = False
    assert s.review(6, True, rows.append)["promoted"] == 1
    page_id, fields = patches[0]
    assert page_id == page["id"] and not created
    assert text(fields, "Status") == "To Contact" and text(fields, "Draft DM")
    assert fields["Business Email"]["email"] == "coach@example.org"
    assert "Original notes" in text(fields, "Notes")
    assert s.review(6, True, rows.append)["reviewed"] == 0


def test_review_research_keeps_unverified_coach_in_review(config, tmp_path, monkeypatch):
    from sourcing import campaign

    page = coach_page("example_ig", "example_ig")
    page["properties"]["Status"]["select"]["name"] = "Review"
    s, db, created, rows, _ = make(config, tmp_path, FakeNotion([page]))
    monkeypatch.setattr(campaign.web, "search", lambda *_: iter([
        dict(name="Dave Smith", url="https://example.org/dave"),
    ]))
    monkeypatch.setattr(campaign, "read_page", lambda _: "Dave Smith coach@example.org " + PROFILES[0][1])
    config["dry_run"] = False
    assert s.review(6, True, rows.append)["updated"] == 0
    assert rows[-1]["coach_status"] == "Review"
    assert s.review(6, True, rows.append)["reviewed"] == 0


def test_review_can_preview_a_saved_report_without_notion(config, tmp_path, monkeypatch):
    s, db, created, rows, _ = make(config, tmp_path)
    report = tmp_path / "campaign-test.jsonl"
    report.write_text(json.dumps({"name": "Dave Smith", "verdict": "research"}) + "\n")
    config["dry_run"] = False

    def no_notion(*args):
        pytest.fail("A saved-report preview should not call Notion")

    monkeypatch.setattr(s.notion, "query", no_notion)
    monkeypatch.setattr("sourcing.run.research_coach", lambda *args: None)
    stats = s.review(6, False, rows.append, [report])
    assert not stats["live"] and stats["reviewed"] == 1
    assert rows[-1]["coach_status"] == "Review" and not created
