"""Offline tests for the outreach sender: fake Notion and a fake Instagram client only."""
import copy
import importlib.util
import json
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from outreach import account, history, journal
from outreach.campaigns import CAMPAIGNS
from outreach.instagram import Instagram
from outreach.notion import sync
from outreach.run import Runner, load_config

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)  # 12:00 London, inside the window


# --- fakes -----------------------------------------------------------------------------
def rt(value):
    return {"type": "rich_text", "rich_text": [{"plain_text": value}] if value else []}


def sel(value):
    return {"type": "select", "select": {"name": value} if value is not None else None}


def dt(value):
    return {"type": "date", "date": {"start": value} if value else None}


def athlete(pid, handle, stage="Ready to Send", **extra):
    props = {
        "Stage (AI Fills First)": sel(stage), "Date Contacted": dt(None),
        "Verified Profile URL": {"type": "url", "url": f"https://www.instagram.com/{handle}/"},
        "Instagram Handle": rt(handle), "Draft DM": rt(f"Hey {handle}, first DM"),
        "Priority Score": {"type": "number", "number": 5}, "Notes": rt(""),
        "Follow-Ups Sent": sel(None), "Synced Follow-Ups Sent": {"type": "number", "number": None},
        "Follow-Up 1 Sent At": dt(None), "Follow-Up 2 Sent At": dt(None), "Last Follow-Up Sent": dt(None),
        "Follow-Up Timing": rt(""), "Review Resolution": sel(None), "First Reply Confirmed At": dt(None),
        "Safe Next Due": dt(None), "Copy Follow-Up": rt(""),
        "Signup Nudges Sent": sel(None), "Synced Signup Nudges Sent": {"type": "number", "number": None},
        "Signup Nudge 1 At": dt(None), "Warm Last Nudge At": dt(None), "Onboarding Nudges Sent": sel(None),
        "Onboarding Nudge 1 At": dt(None), "Details Sent": {"type": "checkbox", "checkbox": False},
        "Details Sent At": dt(None), "Registered At": dt(None),
        "Onboarding Complete": {"type": "checkbox", "checkbox": False},
    }
    props.update(extra)
    return {"id": pid, "created_time": "2026-12-01T10:00:00.000Z", "properties": props}


def coach(pid, handle, status="To Contact", **extra):
    props = {"Status": sel(status), "Instagram": {"type": "url", "url": f"https://instagram.com/{handle}"},
             "Draft DM": rt(f"Coach {handle} DM"), "Last Contacted": dt(None), "Notes": rt(""),
             "Follow-Up Sent": {"type": "checkbox", "checkbox": False},
             "Follow-Up Due": {"type": "formula", "formula": {"type": "string", "string": ""}},
             "Copy Follow-Up": {"type": "formula", "formula": {"type": "string", "string": ""}}}
    props.update(extra)
    return {"id": pid, "created_time": "2026-12-01T10:00:00.000Z", "properties": props}


def followup_ready(pid, handle, **extra):
    return athlete(pid, handle, "Contacted", **{
        "Date Contacted": dt("2026-12-01"), "Follow-Ups Sent": sel("0"),
        "Synced Follow-Ups Sent": {"type": "number", "number": 0},
        "Follow-Up Timing": rt("Follow-up 1: ready"), "Safe Next Due": dt("2026-12-04T00:00:00+00:00"),
        "Copy Follow-Up": rt("Quick follow-up"), **extra})


class FakeNotion:
    def __init__(self, athletes=(), coaches=()):
        self.pages = {p["id"]: ("athletes", p) for p in athletes}
        self.pages.update({p["id"]: ("coaches", p) for p in coaches})
        self.patches, self.fail_after_patch = [], False

    def _match(self, props, f):
        if not f:
            return True
        if "or" in f:
            return any(self._match(props, x) for x in f["or"])
        if "and" in f:
            return all(self._match(props, x) for x in f["and"])
        prop = props.get(f["property"], {})
        if "select" in f:
            return ((prop.get("select") or {}).get("name")) == f["select"]["equals"]
        return prop.get("checkbox") == f["checkbox"]["equals"]

    def query(self, data_source, filter_=None):
        source = "athletes" if data_source.startswith("08d8") else "coaches"
        return [copy.deepcopy(p) for s, p in self.pages.values() if s == source and self._match(p["properties"], filter_)]

    def get(self, page_id):
        return copy.deepcopy(self.pages[page_id][1])

    def patch(self, page_id, properties):
        self.patches.append((page_id, copy.deepcopy(properties)))
        page = self.pages[page_id][1]
        for name, value in properties.items():
            page["properties"][name] = {"type": next(iter(value)), **copy.deepcopy(value)}
        if self.fail_after_patch:
            self.fail_after_patch = False
            raise TimeoutError("response lost")


class UserNotFound(Exception):
    pass


class ChallengeRequired(Exception):
    pass


class FeedbackRequired(Exception):
    pass


def msg(mid, user_id, text, at, ours):
    return SimpleNamespace(id=str(mid), user_id=str(user_id), thread_id=None, timestamp=at,
                           is_sent_by_viewer=ours, text=text, link=None)


class FakeClient:
    user_id = "1"

    def __init__(self, users):
        self.users, self.threads, self.pending, self.calls = dict(users), {}, [], []
        self.next_id, self.send_error, self.drop_from_thread = 900, None, False

    def _log(self, name):
        self.calls.append(name)

    def user_id_from_username(self, handle):
        self._log("resolve")
        if handle not in self.users:
            raise UserNotFound(handle)
        return self.users[handle]

    def thread_for(self, uid):
        uid = str(uid)
        if uid not in self.threads:
            self.threads[uid] = SimpleNamespace(id=str(1000 + int(uid)), users=[SimpleNamespace(pk=uid)], messages=[])
        return self.threads[uid]

    def direct_thread_by_participants(self, user_ids):
        self._log("thread")
        thread = self.threads.get(str(user_ids[0]))
        return {"thread": {"thread_id": thread.id}} if thread else {}

    def direct_thread(self, thread_id, amount=20):
        return next(t for t in self.threads.values() if t.id == str(thread_id))

    def direct_pending_inbox(self, amount=20):
        self._log("pending")
        return self.pending

    def user_medias(self, uid, amount):
        return [SimpleNamespace(id=f"m{uid}_{i}") for i in range(4)]

    def media_like(self, media_id):
        self._log("like")
        return True

    def direct_send(self, text, user_ids=()):
        self._log("send")
        if self.send_error:
            raise self.send_error
        self.next_id += 1
        thread = self.thread_for(user_ids[0])
        message = msg(self.next_id, self.user_id, text, NOW, True)
        message.thread_id = int(thread.id)
        if not self.drop_from_thread:
            thread.messages.append(message)
        return message


@pytest.fixture
def env(tmp_path):
    config = load_config()
    config["dry_run"] = False
    config["paths"] = {"data": str(tmp_path), "shared": str(tmp_path / "shared"),
                       "legacy_logs": str(tmp_path / "logs")}
    config["campaigns"]["coach_followup"] = False

    def make(athletes=(), coaches=(), users=None, live=True, clock=None):
        db = journal.connect(tmp_path / "journal.db")
        notion = FakeNotion(athletes, coaches)
        client = FakeClient(users or {})
        ig = Instagram(None, config["paths"]["shared"], client=client)
        runner = Runner(config, db, notion, ig, clock=clock or (lambda: NOW), log=lambda *_: None, live=live,
                        online=lambda: True)
        return SimpleNamespace(db=db, notion=notion, client=client, runner=runner, config=config, path=tmp_path)
    return make


def rows(db):
    return [dict(r) for r in db.execute("SELECT * FROM sends ORDER BY id")]


# --- sends, verification and Notion ----------------------------------------------------
def test_first_dm_verified_then_notion_updated_with_previous_values(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    assert e.runner.tick() == "sent"
    [row] = rows(e.db)
    assert row["status"] == "verified" and row["message_id"] == "901" and row["notion_applied_at"]
    props = e.notion.pages["a1"][1]["properties"]
    assert props["Stage (AI Fills First)"]["select"]["name"] == "Contacted"
    assert props["Date Contacted"]["date"]["start"] == "2026-12-09"
    previous = json.loads(row["crm_previous_values"])
    assert previous["Stage (AI Fills First)"]["select"]["name"] == "Ready to Send"
    assert e.client.calls.count("like") == 1 and e.client.calls.index("like") < e.client.calls.index("send")


def test_no_duplicate_first_dm_across_runs_and_campaigns(env):
    clock = [NOW]
    e = env(athletes=[athlete("a1", "amy")], coaches=[coach("c1", "amy")], users={"amy": "11"},
            clock=lambda: clock[0])
    assert e.runner.tick() == "sent"
    e.notion.pages["a1"][1]["properties"]["Stage (AI Fills First)"] = sel("Ready to Send")  # stale CRM
    e.notion.pages["a1"][1]["properties"]["Date Contacted"] = dt(None)
    clock[0] = NOW + timedelta(minutes=30)
    assert e.runner.tick() == "idle"
    assert e.client.calls.count("send") == 1


def test_same_handle_twice_in_queue_is_skipped(env):
    e = env(athletes=[athlete("a1", "amy"), athlete("a2", "amy")], users={"amy": "11"})
    assert e.runner.tick() == "idle"
    assert "send" not in e.client.calls


def test_send_error_is_uncertain_and_halts_every_job(env):
    e = env(athletes=[athlete("a1", "amy"), athlete("a2", "bob")], users={"amy": "11", "bob": "12"})
    e.client.send_error = ChallengeRequired("checkpoint")
    assert e.runner.tick() == "halt"
    [row] = rows(e.db)
    assert row["status"] == "uncertain" and not e.notion.patches
    assert account.read_halt(e.config["paths"]["shared"])["reason"].startswith("ChallengeRequired")
    calls = len(e.client.calls)
    assert e.runner.tick() == "halt" and len(e.client.calls) == calls
    with pytest.raises(account.Halted):
        e.runner.ig.resolve("bob")


def test_unavailable_profile_is_skipped_without_halt(env):
    e = env(athletes=[athlete("a1", "gone", **{"Priority Score": {"number": 9}}), athlete("a2", "bob")],
            users={"bob": "12"})
    assert e.runner.tick() == "sent"
    assert account.read_halt(e.config["paths"]["shared"]) is None
    assert [r["handle"] for r in rows(e.db)] == ["bob"]
    assert e.db.execute("SELECT reason FROM holds WHERE page_id='a1'").fetchone()[0].startswith("profile unavailable")
    assert e.notion.pages["a1"][1]["properties"]["Stage (AI Fills First)"]["select"]["name"] == "Ready to Send"


def test_accepted_but_missing_from_thread_stays_uncertain(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.client.drop_from_thread = True
    assert e.runner.tick() == "sent"
    [row] = rows(e.db)
    assert row["status"] == "uncertain" and row["message_id"] == "901" and not e.notion.patches


def test_message_in_wrong_thread_is_not_verified(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    ig = e.runner.ig
    e.client.thread_for("11").messages.append(msg(5, "1", "hello", NOW, True))
    assert ig.find_sent("11", "hello", NOW, message_id="5", thread_id="9999") is None
    assert ig.find_sent("11", "hello", NOW, message_id="6") is None
    assert ig.find_sent("11", "hello", NOW, message_id="5")[1].id == "5"


# --- crash recovery ----------------------------------------------------------------------
def test_crash_recovery_never_resends_and_reconcile_verifies(env):
    e = env(athletes=[athlete("a1", "amy"), athlete("a2", "bob")], users={"amy": "11", "bob": "12"})
    for pid, handle, uid in (("a1", "amy", "11"), ("a2", "bob", "12")):
        send_id = journal.reserve(e.db, "athlete_first", pid, 0, handle, uid, f"Hey {handle}, first DM", NOW)
        journal.update(e.db, send_id, NOW, status="attempted")
    # The crash happened after Instagram accepted amy's message only.
    e.client.thread_for("11").messages.append(msg(77, "1", "Hey amy, first DM", NOW + timedelta(seconds=5), True))
    assert journal.recover(e.db, NOW) == 2
    assert {r["status"] for r in rows(e.db)} == {"uncertain"}
    assert e.runner.tick() == "idle" and "send" not in e.client.calls
    assert e.runner.reconcile() == 1
    status = {r["handle"]: (r["status"], r["message_id"]) for r in rows(e.db)}
    assert status == {"amy": ("verified", "77"), "bob": ("uncertain", None)}
    assert [p for p, _ in e.notion.patches] == ["a1"]
    assert e.runner.reconcile() == 0  # idempotent; bob stays blocked until a person resolves it


def test_reconcile_does_not_reuse_a_claimed_message_id(env):
    e = env(users={"amy": "11"})
    text = "same copy"
    first = journal.reserve(e.db, "athlete_warm_3b", "a1", 1, "amy", "11", text, NOW)
    journal.update(e.db, first, NOW, status="verified", message_id="77", sent_at=journal.iso(NOW))
    second = journal.reserve(e.db, "athlete_warm_3b", "a1", 2, "amy", "11", text, NOW)
    journal.update(e.db, second, NOW, status="uncertain")
    e.client.thread_for("11").messages.append(msg(77, "1", text, NOW, True))
    e.runner.notion = FakeNotion([athlete("a1", "amy", "Replied")])
    assert e.runner.reconcile() == 0


# --- Notion reconciliation ---------------------------------------------------------------
def test_lost_notion_response_is_detected_without_a_second_patch(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.notion.fail_after_patch = True
    with pytest.raises(TimeoutError):
        e.runner.tick()
    assert rows(e.db)[0]["notion_applied_at"] is None
    e.runner.apply_pending()
    assert rows(e.db)[0]["notion_applied_at"] and len(e.notion.patches) == 1


def test_notion_changed_after_send_is_held_not_overwritten(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    send_id = journal.reserve(e.db, "athlete_first", "a1", 0, "amy", "11", "x", NOW)
    journal.update(e.db, send_id, NOW, status="verified", message_id="5", sent_at=journal.iso(NOW))
    e.notion.pages["a1"][1]["properties"]["Stage (AI Fills First)"] = sel("Rejected")
    assert e.runner.apply_notion(send_id) is False
    assert not e.notion.patches and "HOLD" in rows(e.db)[0]["note"]


def test_athlete_followup_writes_count_and_timestamps(env):
    e = env(athletes=[followup_ready("a1", "amy")], users={"amy": "11"})
    e.client.thread_for("11").messages.append(msg(1, "1", "first DM", NOW - timedelta(days=8), True))
    assert e.runner.tick() == "sent"
    props = e.notion.pages["a1"][1]["properties"]
    assert props["Follow-Ups Sent"]["select"]["name"] == "1"
    assert props["Follow-Up 1 Sent At"]["date"]["start"] == props["Last Follow-Up Sent"]["date"]["start"]
    assert "Synced Follow-Ups Sent" not in e.notion.patches[0][1]  # sync-owned field untouched


def test_followup_without_earlier_thread_is_held(env):
    e = env(athletes=[followup_ready("a1", "amy")], users={"amy": "11"})
    assert e.runner.tick() == "idle" and "send" not in e.client.calls


def test_followup_two_respects_manual_switch(env):
    page = followup_ready("a1", "amy", **{
        "Follow-Ups Sent": sel("1"), "Synced Follow-Ups Sent": {"number": 1},
        "Follow-Up 1 Sent At": dt("2026-12-03T10:00:00.000Z"), "Last Follow-Up Sent": dt("2026-12-03T10:00:00.000Z"),
        "Follow-Up Timing": rt("Follow-up 2: ready"), "Safe Next Due": dt("2026-12-09T00:00:00+00:00")})
    e = env(athletes=[page], users={"amy": "11"})
    e.config["athlete_followup_2_auto"] = False
    with pytest.raises(Exception, match="manual check"):
        CAMPAIGNS["athlete_cold_followup"].eligible(page, NOW, e.config)
    e.config["athlete_followup_2_auto"] = True
    assert CAMPAIGNS["athlete_cold_followup"].eligible(page, NOW, e.config)[0] == 2


def test_warm_nudge_uses_approved_copy(env):
    approved = sync.WARM_MESSAGES["Replied"][0]
    page = athlete("a1", "amy", "Replied", **{
        "Date Contacted": dt("2026-11-20"), "Details Sent": {"checkbox": True},
        "Details Sent At": dt("2026-12-01T10:00:00+00:00"), "Synced Signup Nudges Sent": {"number": 0},
        "Copy Follow-Up": rt(approved), "Follow-Up Timing": rt("Signup first follow-up: ready")})
    edited = copy.deepcopy(page)
    edited["properties"]["Copy Follow-Up"] = rt("edited copy")
    e = env(athletes=[page], users={"amy": "11"})
    with pytest.raises(Exception, match="approved"):
        CAMPAIGNS["athlete_warm_3b"].eligible(edited, NOW, e.config)
    e.client.thread_for("11").messages.append(msg(1, "1", "details", NOW - timedelta(days=8), True))
    assert e.runner.tick() == "sent"
    assert rows(e.db)[0]["text"] == approved
    assert e.notion.pages["a1"][1]["properties"]["Signup Nudges Sent"]["select"]["name"] == "1"


def coach_due(pid, handle, contacted="2026-12-06", due="2026-12-09", copy_text=None):
    from outreach.campaigns import COACH_FOLLOW_UP
    return coach(pid, handle, "Contacted", **{
        "Last Contacted": dt(contacted),
        "Follow-Up Due": {"type": "formula", "formula": {"type": "date", "date": {"start": due}}},
        "Copy Follow-Up": {"type": "formula", "formula": {"type": "string",
                                                          "string": COACH_FOLLOW_UP if copy_text is None else copy_text}}})


def test_coach_followup_matches_vitals_formulas_and_stays_switched_off(env):
    from outreach.campaigns import COACH_FOLLOW_UP
    rule = CAMPAIGNS["coach_followup"]
    e = env(coaches=[coach_due("c1", "cat")], users={"cat": "13"})
    assert load_config()["campaigns"]["coach_followup"] is False  # still off until Vital approves
    assert e.runner.tick() == "idle" and "send" not in e.client.calls
    assert rule.eligible(coach_due("c1", "cat"), NOW, {"coach_formulas_verified": True}) == (1, "cat", COACH_FOLLOW_UP)
    for page, reason in ((coach_due("c1", "cat", contacted="2026-12-07", due="2026-12-10"), "not due"),
                         (coach_due("c1", "cat", due="2026-12-12"), "disagrees"),
                         (coach_due("c1", "cat", copy_text="edited"), "approved")):
        with pytest.raises(Exception, match=reason):
            rule.eligible(page, NOW, {"coach_formulas_verified": True})
    with pytest.raises(Exception, match="not verified"):
        rule.eligible(coach_due("c1", "cat"), NOW, {})


def test_coach_followup_sends_and_ticks_follow_up_sent_when_enabled(env):
    e = env(coaches=[coach_due("c1", "cat")], users={"cat": "13"})
    e.config["campaigns"]["coach_followup"] = True
    e.client.thread_for("13").messages.append(msg(1, "1", "coach DM", NOW - timedelta(days=3), True))
    assert e.runner.tick() == "sent"
    assert e.notion.pages["c1"][1]["properties"]["Follow-Up Sent"]["checkbox"] is True
    assert e.notion.patches == [("c1", {"Follow-Up Sent": {"checkbox": True}})]


# --- reply detection and suppression ------------------------------------------------------
def test_reply_blocks_followup_and_notes_once_without_stage_change(env):
    clock = [NOW]
    e = env(athletes=[followup_ready("a1", "amy", **{"Notes": rt("existing note")})], users={"amy": "11"},
            clock=lambda: clock[0])
    thread = e.client.thread_for("11")
    thread.messages += [msg(1, "1", "first DM", NOW - timedelta(days=8), True),
                        msg(2, "11", "who is this?", NOW - timedelta(days=7), False)]
    assert e.runner.tick() == "idle" and "send" not in e.client.calls
    props = e.notion.pages["a1"][1]["properties"]
    notes = sync.plain(props, "Notes")
    assert notes.startswith("existing note\n[outreach] Instagram reply detected") and "msg 2" in notes
    assert props["Stage (AI Fills First)"]["select"]["name"] == "Contacted"
    assert [list(p) for _, p in e.notion.patches] == [["Notes"]]
    clock[0] = NOW + timedelta(hours=1)
    e.db.execute("UPDATE holds SET released_at='x'")  # even after a release, the reply still blocks cold DMs
    e.runner.tick()
    assert len(e.notion.patches) == 1 and "send" not in e.client.calls
    assert journal.live_block(e.db, "athlete_cold_followup", "a1", 2, "amy") == "recipient has replied"
    assert journal.live_block(e.db, "athlete_warm_3b", "a1", 1, "amy") is None


def test_first_dm_with_existing_conversation_is_held(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.client.thread_for("11").messages.append(msg(1, "1", "old manual DM", NOW - timedelta(days=60), True))
    assert e.runner.tick() == "idle" and "send" not in e.client.calls


def test_pending_message_request_counts_as_reply(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.client.pending = [SimpleNamespace(id="5", users=[SimpleNamespace(pk="11")],
                                        messages=[msg(3, "11", "hi!", NOW, False)])]
    assert e.runner.tick() == "idle" and "send" not in e.client.calls
    assert e.db.execute("SELECT COUNT(*) FROM replies").fetchone()[0] == 1


def test_suppression_from_declined_stage_and_manual_cli(env):
    e = env(athletes=[athlete("a1", "amy", "Rejected"), athlete("a2", "bob")],
            coaches=[coach("c1", "amy")], users={"amy": "11", "bob": "12"})
    journal.suppress(e.db, "handle:bob", "asked to stop", "manual", NOW)
    assert e.runner.tick() == "idle" and "send" not in e.client.calls
    assert journal.live_block(e.db, "coach_first", "c1", 0, "amy").startswith("suppressed")


# --- quotas -------------------------------------------------------------------------------
def test_window_hourly_cap_and_ramp(env):
    e = env()
    cfg, zone = e.config, e.runner.zone
    assert journal.quota_block(e.db, cfg, datetime(2026, 12, 9, 21, 30, tzinfo=timezone.utc), zone)
    for i in range(cfg["max_per_hour"]):
        journal.reserve(e.db, "athlete_first", f"p{i}", 0, f"h{i}", None, "x", NOW - timedelta(minutes=i))
    assert journal.quota_block(e.db, cfg, NOW, zone) == "hourly cap reached"
    journal.meta(e.db, "first_live_day", "2026-12-01")
    assert journal.daily_cap(e.db, cfg, NOW, zone) == 75
    journal.account_event(e.db, "halt", "FeedbackRequired", datetime(2026, 12, 8, 12, tzinfo=timezone.utc))
    assert journal.daily_cap(e.db, cfg, NOW, zone) == 55  # held at the last level with no warning


def test_dry_run_makes_no_instagram_or_notion_writes(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"}, live=False)
    assert e.runner.tick() == "idle"
    assert e.client.calls == [] and e.notion.patches == [] and rows(e.db) == []


# --- historical migration -------------------------------------------------------------------
def write_logs(folder):
    folder.mkdir()
    lines = {
        "unlxck_confirmed_sends.jsonl": [
            {"time": "2026-10-22T01:18:00.000000+00:00", "handle": "amy", "status": "send_attempted"},
            {"time": "2026-10-22T01:18:10.000000+00:00", "handle": "amy", "status": "verified_sent"},
            {"time": "2026-10-23T01:00:00.000000+00:00", "handle": "dan", "status": "send_attempted"}],
        "followup_attempts.jsonl": [{"handle": "amy", "step": 1, "status": "attempted", "at": "2026-10-25T10:00:00+00:00"}],
        "unlxck_followup_attempts.jsonl": [
            {"key": "https://www.instagram.com/eve/?a=1&b=2|1", "attempted_at": "2026-10-24T11:57:00.1234567+01:00"},
            {"key": "https://www.instagram.com/eve/?a=1&b=2|1", "attempted_at": "2026-10-24T11:58:00.1234567+01:00"}],
        "unlxck_3b_attempts.jsonl": [
            {"guard": "g", "key": "aaaaaaaa-0000-0000-0000-000000000001|1", "reserved_at": "2026-11-01T10:00:00.0000000Z", "status": "reserved"}],
    }
    for name, records in lines.items():
        body = "".join(json.dumps(r) + "\r\n" for r in records)
        (folder / name).write_bytes(body.replace("&", "\\u0026").encode())  # as PowerShell wrote '&'
    (folder / "coaches_attempted.txt").write_bytes(b"cccccccc-0000-0000-0000-000000000001\r\nnot-a-page\r\n")
    (folder / "coaches_followups_attempted.txt").write_bytes(b"")


def test_history_import_is_verbatim_idempotent_and_blocks(env, tmp_path):
    e = env()
    write_logs(tmp_path / "logs")
    report = history.import_logs(e.db, tmp_path / "logs", NOW)
    assert report["coaches_attempted.txt"] == (2, 1, 1)  # bad line kept, not dropped
    assert history.import_logs(e.db, tmp_path / "logs", NOW)["coaches_attempted.txt"] == "already imported"
    raw = e.db.execute("SELECT raw FROM legacy_line l JOIN legacy_file f USING(file_id) "
                       "WHERE f.name='unlxck_followup_attempts.jsonl' AND line_no=1").fetchone()[0]
    assert b"\\u0026" in raw and raw.endswith(b"\r\n")  # stored exactly as logged
    snap = FakeNotion(
        athletes=[athlete("aaaaaaaa000000000000000000000001", "fay", "Replied"),
                  athlete("a-amy", "amy", "Contacted", **{"Date Contacted": dt("2026-10-22")}),
                  athlete("a-dan", "dan", "Ready to Send")],
        coaches=[coach("cccccccc000000000000000000000001", "amy", "Contacted",
                       **{"Last Contacted": dt("2026-10-30")})])
    history.snapshot_notion(e.db, snap, e.config, NOW)
    classes = history.classify(e.db)
    assert classes == {"legacy_marked": 1, "notion_marked": 1, "uncertain": 3, "conflict": 1}
    status = {(r[0], r[1], r[2]): r[3] for r in e.db.execute("SELECT campaign, value, step, class FROM legacy_status")}
    assert status[("athlete_cold_followup", "eve", 1)] == "conflict"   # two attempts on one key
    assert status[("coach_first", "cccccccc000000000000000000000001", 0)] == "notion_marked"
    assert status[("athlete_first", "dan", 0)] == "uncertain"
    block = history.legacy_block
    assert block(e.db, "athlete_first", "a-dan", "dan", 0).startswith("legacy")       # attempt blocks the step
    assert block(e.db, "coach_first", "c-new", "fay", 0).startswith("legacy")         # 3B page mapped to fay
    assert block(e.db, "athlete_warm_3b", "aaaaaaaa000000000000000000000001", "fay", 2).endswith("uncertain")
    assert block(e.db, "athlete_cold_followup", "a-amy", "amy", 2) == "legacy: earlier step 1 is uncertain"
    history.resolve_sent(e.db, "athlete_cold_followup", "amy", 1, "2026-10-25", "seen in thread")
    history.classify(e.db)  # manual resolutions survive a re-run
    assert block(e.db, "athlete_cold_followup", "a-amy", "amy", 2) is None
    assert block(e.db, "athlete_first", "a-new", "zed", 0) is None


@pytest.mark.skipif(not os.getenv("OUTREACH_LEGACY_LOGS"), reason="real PAD logs are not in the repo")
def test_real_legacy_logs_round_trip(env):
    e = env()
    folder = Path(os.environ["OUTREACH_LEGACY_LOGS"])
    report = history.import_logs(e.db, folder, NOW)
    for name, (lines, events, errors) in report.items():
        stored = b"".join(r[0] for r in e.db.execute("SELECT raw FROM legacy_line JOIN legacy_file "
                                                      "USING(file_id) WHERE name=? ORDER BY line_no", (name,)))
        assert stored == (folder / name).read_bytes() and errors == 0  # byte-for-byte
    print(json.dumps(report), history.classify(e.db))


# --- shared halt patch for the VPS worker/discovery -------------------------------------------
def load_vps_halt(tmp_path):
    sys.modules.setdefault("filelock", types.SimpleNamespace(FileLock=lambda *a, **k: None))
    path = ROOT / "outreach" / "vps-patch" / "account_halt.py"
    spec = importlib.util.spec_from_file_location("account_halt_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.SHARED, module.HALT = tmp_path, tmp_path / "account.halt"
    return module


def test_vps_halt_matches_sender_and_ignores_prospect_errors(tmp_path):
    vps = load_vps_halt(tmp_path)
    assert vps.HALT_ERRORS == account.HALT_ERRORS
    assert vps.halt_on_account_error(UserNotFound("x"), "worker") is False and not vps.account_halted()
    assert vps.halt_on_account_error(FeedbackRequired("x"), "worker") is True and vps.account_halted()
    halt = account.read_halt(tmp_path)  # the sender reads the worker's halt file
    assert halt["reason"] == "FeedbackRequired during worker" and halt["source"] == "worker"
    with pytest.raises(account.Halted):
        account.check_halt(tmp_path)
    assert account.clear_halt(tmp_path) and not vps.account_halted()


def test_vps_patches_only_add_halt_calls():
    for name in ("worker.py.patch", "discovery.py.patch"):
        lines = (ROOT / "outreach" / "vps-patch" / name).read_text().splitlines()
        removed = [line for line in lines if line.startswith("-") and not line.startswith("---")]
        assert removed in ([], ["-                    live_run(db, now)"],
                           ["-            main()\r"], ["-            main()"])


def test_classification_of_target_and_account_errors():
    assert account.classify(UserNotFound()) == "target"
    assert account.classify(ChallengeRequired()) == "halt"
    assert account.classify(RuntimeError("unknown")) == "halt"  # unknown errors fail closed


def test_account_lock_excludes_a_second_holder(tmp_path):
    with account.account_lock(tmp_path):
        with pytest.raises(TimeoutError):
            with account.account_lock(tmp_path, timeout=0):
                pass


# --- review fixes (regression tests) ----------------------------------------------------------
def snapshot_for_logs():
    return FakeNotion(athletes=[athlete("a-amy", "amy", "Contacted", **{"Date Contacted": dt("2026-10-22")})])


def test_live_needs_all_six_logs_validated_not_just_a_snapshot(env, tmp_path):
    e = env()
    history.snapshot_notion(e.db, snapshot_for_logs(), e.config, NOW)
    history.classify(e.db)  # a snapshot alone used to unlock live mode
    assert history.ready(e.db) == "unlxck_confirmed_sends.jsonl has not been imported"
    write_logs(tmp_path / "logs")
    (tmp_path / "logs" / "coaches_attempted.txt").write_bytes(b"\xef\xbb\xbfcccccccc-0000-0000-0000-000000000001\r\n")
    history.import_logs(e.db, tmp_path / "logs", NOW)
    assert history.ready(e.db) == "run snapshot after the last import-history"
    history.classify(e.db)
    assert history.ready(e.db) is None
    e.db.execute("UPDATE legacy_line SET raw=CAST('x' AS BLOB) WHERE line_no=1 AND file_id=1")
    assert "byte-for-byte" in history.ready(e.db)


def test_live_blocked_when_a_log_line_does_not_parse(env, tmp_path):
    e = env()
    write_logs(tmp_path / "logs")  # coaches_attempted.txt has an invalid page id
    history.import_logs(e.db, tmp_path / "logs", NOW)
    history.snapshot_notion(e.db, snapshot_for_logs(), e.config, NOW)
    history.classify(e.db)
    assert history.ready(e.db) == "coaches_attempted.txt has lines that did not parse; review them first"


def test_bom_and_crlf_rebuild_byte_for_byte(env, tmp_path):
    e = env()
    write_logs(tmp_path / "logs")
    path = tmp_path / "logs" / "coaches_attempted.txt"
    path.write_bytes(b"\xef\xbb\xbfcccccccc-0000-0000-0000-000000000001\r\n")
    history.import_logs(e.db, tmp_path / "logs", NOW)
    stored = b"".join(r[0] for r in e.db.execute("SELECT raw FROM legacy_line JOIN legacy_file USING(file_id) "
                                                  "WHERE name='coaches_attempted.txt' ORDER BY line_no"))
    assert stored == path.read_bytes()
    assert e.db.execute("SELECT COUNT(*) FROM legacy_event WHERE campaign='coach_first'").fetchone()[0] == 1


def cli_config(tmp_path, dry_run):
    text = (ROOT / "outreach" / "config.toml").read_text()
    text = text.replace('"/data/legacy-logs"', f'"{tmp_path}/logs"').replace('"/data"', f'"{tmp_path}"')
    text = text.replace('"/shared"', f'"{tmp_path}/shared"').replace("dry_run = true", f"dry_run = {str(dry_run).lower()}")
    path = tmp_path / "c.toml"
    path.write_text(text)
    return str(path)


def test_cli_live_and_notion_writes_need_explicit_authorisation(tmp_path, capsys):
    from outreach.run import main
    dry = cli_config(tmp_path, dry_run=True)
    for argv in (["tick", "--live"], ["reconcile", "--write"], ["resolve-send", "1", "sent", "--message-id", "5", "--write"]):
        with pytest.raises(SystemExit):
            main(["--config", dry, *argv])
    armed = cli_config(tmp_path, dry_run=False)
    with pytest.raises(SystemExit):
        main(["--config", armed, "tick", "--live"])
    assert "live sending blocked" in capsys.readouterr().err


def test_dry_run_reconcile_and_resolve_never_write_notion(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"}, live=False)
    send_id = journal.reserve(e.db, "athlete_first", "a1", 0, "amy", "11", "Hey amy, first DM", NOW)
    journal.update(e.db, send_id, NOW, status="uncertain")
    e.client.thread_for("11").messages.append(msg(77, "1", "Hey amy, first DM", NOW, True))
    assert e.runner.reconcile() == 1
    assert rows(e.db)[0]["status"] == "verified" and rows(e.db)[0]["notion_applied_at"] is None
    assert e.runner.apply_notion(send_id) is False and e.notion.patches == []
    e.runner.live = True  # the next live tick applies it
    e.runner.apply_pending()
    assert [p for p, _ in e.notion.patches] == ["a1"]


class ClientConnectionError(Exception):
    pass


def test_network_errors_retry_then_escalate_but_never_hold_the_prospect(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    real = e.client.user_id_from_username

    def flaky(handle):
        raise ClientConnectionError("reset")
    e.client.user_id_from_username = flaky
    assert e.runner.tick() == "transient" and e.runner.tick() == "transient"
    assert account.read_halt(e.config["paths"]["shared"]) is None
    assert e.db.execute("SELECT COUNT(*) FROM holds").fetchone()[0] == 0
    e.client.user_id_from_username = real  # recovery resets the streak
    e.client.send_error = ClientConnectionError("timeout mid-send")
    assert e.runner.tick() == "transient"
    assert rows(e.db)[0]["status"] == "uncertain"  # unknown outcome: never resent
    e.client.user_id_from_username = flaky
    e.notion.pages["a2"] = ("athletes", athlete("a2", "bob"))
    journal.meta(e.db, "next_send_at", "")  # skip the random gap after the attempted send
    assert e.runner.tick() == "transient"  # 2 in a row (the mid-send failure was 1)
    assert e.runner.tick() == "halt"
    assert "network failures in a row" in account.read_halt(e.config["paths"]["shared"])["reason"]
    assert account.classify(RuntimeError("unknown")) == "halt"  # unknown errors stay fail-closed


class DropNotes(FakeNotion):
    def patch(self, page_id, properties):
        self.patches.append((page_id, properties))  # accepted but not persisted


def test_reply_note_is_confirmed_by_read_back(env):
    e = env(athletes=[followup_ready("a1", "amy")], users={"amy": "11"})
    e.runner.notion = DropNotes([followup_ready("a1", "amy")])
    e.client.thread_for("11").messages += [msg(1, "1", "first DM", NOW - timedelta(days=8), True),
                                           msg(2, "11", "who?", NOW - timedelta(days=7), False)]
    e.runner.tick()
    assert e.db.execute("SELECT notion_noted_at FROM replies").fetchone()[0] is None
    good = FakeNotion([followup_ready("a1", "amy")])
    e.runner.notion = good
    e.runner.apply_pending()
    e.runner.apply_pending()
    assert e.db.execute("SELECT notion_noted_at FROM replies").fetchone()[0]
    assert sync.plain(good.pages["a1"][1]["properties"], "Notes").count("msg 2") == 1
    assert json.loads(e.db.execute("SELECT crm_previous_values FROM replies").fetchone()[0])["Notes"]["rich_text"] == []


def test_discovery_patch_honours_halt_but_does_not_take_the_account_lock():
    worker = (ROOT / "outreach" / "vps-patch" / "worker.py.patch").read_text()
    discovery = (ROOT / "outreach" / "vps-patch" / "discovery.py.patch").read_text()
    assert "account_lock()" in worker and "account_halted()" in worker
    assert "account_lock" not in discovery and "account_halted()" in discovery


# --- browser client: response mapping only (no browser in tests) ---------------------
def test_browser_api_errors_map_to_halt_target_or_transient():
    from outreach.browser import api_error

    def kind(status, body):
        return account.classify(api_error(status, body))

    assert kind(400, {"message": "checkpoint_required", "status": "fail"}) == "halt"
    assert kind(400, {"message": "challenge_required"}) == "halt"
    assert kind(403, {"message": "login_required"}) == "halt"
    assert kind(400, {"message": "feedback_required", "spam": True}) == "halt"
    assert kind(429, None) == "halt"
    assert kind(404, None) == "target"  # profile gone: log, skip, continue
    assert kind(502, None) == "transient"
    assert kind(400, {"status": "fail", "message": "something new"}) == "halt"  # unknown: fail closed
    assert api_error(200, {"status": "ok"}) is None


def test_browser_thread_json_feeds_the_existing_verification():
    from outreach.browser import thread_of
    raw = {"thread_id": "340", "users": [{"pk": 11}], "items": [
        {"item_id": "m2", "user_id": 11, "timestamp": int(NOW.timestamp() * 1e6) + 5_000_000,
         "item_type": "text", "text": "thanks!", "is_sent_by_viewer": False},
        {"item_id": "m1", "user_id": 1, "timestamp": int(NOW.timestamp() * 1e6),
         "item_type": "link", "link": {"text": "Hey see https://x.y"}, "is_sent_by_viewer": True}]}
    thread = thread_of(raw)

    class Client:
        user_id = "1"

        def direct_thread_by_participants(self, ids):
            return {"thread": {"thread_id": "340"}}

        def direct_thread(self, thread_id, amount=20):
            return thread

    ig = Instagram(None, "/nonexistent-shared", client=Client())
    assert ig.reply_after_last_outbound(thread, "11").id == "m2"
    thread_found, message = ig.find_sent("11", "Hey see https://x.y", NOW, message_id="m1")
    assert message.id == "m1" and thread_found.id == "340"


def test_login_browser_crash_is_reported_not_a_timeout(tmp_path, monkeypatch):
    from outreach import browser

    class PW:
        chromium = SimpleNamespace(executable_path="/bin/false")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake = types.ModuleType("playwright.sync_api")
    fake.sync_playwright = PW
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)
    monkeypatch.setattr(browser.time, "sleep", lambda s: None)
    client = browser.BrowserClient(tmp_path / "profile", "unlxckperformance")
    with pytest.raises(RuntimeError, match="exited early"):
        client.login()


# --- network isolation and connection recovery (outreach/NETWORK.md) ---------------------
def test_offline_tick_makes_no_calls_and_never_halts(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.runner.online = lambda: False
    for _ in range(5):
        assert e.runner.tick() == "offline"
    assert e.client.calls == [] and not rows(e.db)
    assert account.read_halt(e.config["paths"]["shared"]) is None


def test_network_drop_while_offline_does_not_count_toward_the_halt(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    state = {"up": True}
    e.runner.online = lambda: state["up"]

    def drop(handle):
        state["up"] = False  # the connection dies during the request
        raise ClientConnectionError("reset")
    e.client.user_id_from_username = drop
    for _ in range(4):
        state["up"] = True
        assert e.runner.tick() == "offline"
    assert account.read_halt(e.config["paths"]["shared"]) is None
    assert journal.meta(e.db, "transient_streak") in (None, "", "0")
    assert e.db.execute("SELECT COUNT(*) FROM holds").fetchone()[0] == 0


def test_unknown_error_offline_waits_but_online_still_fails_closed(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})

    def weird(handle):
        raise RuntimeError("net::ERR_INTERNET_DISCONNECTED")
    e.client.user_id_from_username = weird
    e.runner.online = lambda: False
    assert e.runner.failure(RuntimeError("x"), "resolving") == "offline"
    e.runner.online = lambda: True
    assert e.runner.tick() == "halt"  # network fine, unexplained error: shared halt as before


def test_account_errors_halt_even_when_offline(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.runner.online = lambda: False
    assert e.runner.failure(ChallengeRequired("checkpoint"), "sending") == "halt"
    assert account.read_halt(e.config["paths"]["shared"])["reason"].startswith("ChallengeRequired")


def test_offline_send_failure_stays_uncertain_and_is_never_resent(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    state = {"up": True}
    e.runner.online = lambda: state["up"]

    class Dropped(ClientConnectionError):
        pass

    def send_then_drop(text, user_ids=()):
        e.client._log("send")
        state["up"] = False
        raise Dropped("connection lost mid-send")
    e.client.direct_send = send_then_drop
    assert e.runner.tick() == "offline"
    assert rows(e.db)[0]["status"] == "uncertain"
    state["up"] = True
    journal.meta(e.db, "next_send_at", "")
    e.runner.tick()
    assert e.client.calls.count("send") == 1  # the uncertain prospect is blocked, not retried


def test_backoff_and_heartbeat(tmp_path):
    from outreach import netcheck
    assert [netcheck.backoff_seconds(n) for n in (1, 2, 3, 4, 5, 9)] == [60, 120, 240, 480, 900, 900]
    assert journal.read_heartbeat(tmp_path) is None
    journal.heartbeat(tmp_path, NOW, "offline", 120, "203.0.113.7")
    assert journal.read_heartbeat(tmp_path) == {"at": NOW.isoformat(timespec="seconds"), "state": "offline",
                                                "next_check_in_s": 120, "egress_ip": "203.0.113.7"}


def test_netcheck_reports_offline_without_sending_http(monkeypatch):
    from outreach import netcheck
    opened = []

    def refuse(address, timeout):
        opened.append(address)
        raise OSError("unreachable")
    monkeypatch.setattr(netcheck.socket, "create_connection", refuse)
    assert netcheck.online() is False and [a[1] for a in opened] == [443, 443, 443]


def test_egress_check_follows_dynamic_ips_and_fails_closed_on_blocked(monkeypatch):
    from outreach import netcheck
    t, ips, logs = [0.0], ["203.0.113.7"], []
    net = netcheck.Network("https://echo.test", recheck=3600, probe=lambda: True,
                           fetch=lambda url: ips[0], clock=lambda: t[0], log=logs.append)
    assert net() and net.ip == "203.0.113.7"
    ips[0] = "198.51.100.9"  # home IP changed: not fatal, picked up at the next hourly check
    assert net() and net.ip == "203.0.113.7"
    t[0] = 3600
    assert net() and net.ip == "198.51.100.9" and any("-> 198.51.100.9" in m for m in logs)
    blocked = netcheck.Network("https://echo.test", blocked=["167.233.47.121"], probe=lambda: True,
                               fetch=lambda url: "167.233.47.121", log=logs.append)
    assert blocked() is False  # traffic would leave from the VPS IP: refuse
    def down(url):
        raise OSError("echo unreachable")
    unknown = netcheck.Network("https://echo.test", blocked=["167.233.47.121"], probe=lambda: True,
                               fetch=down, log=logs.append)
    assert unknown() is False  # cannot prove the route: fail closed
    lenient = netcheck.Network("https://echo.test", probe=lambda: True, fetch=down, log=logs.append)
    assert lenient() is True  # no blocked list: an echo outage alone never stops the sender
    offline = netcheck.Network("https://echo.test", probe=lambda: False, fetch=lambda url: 1 / 0, log=logs.append)
    assert offline() is False  # no echo call while the probe fails


# --- loop: reconcile order, graceful stop, single proxy route ------------------------------
def _loop_env(tmp_path, monkeypatch, ticks):
    """Run main()'s live loop with fakes; `ticks` is a list of callables, one per tick."""
    import signal as signal_module
    from outreach import run
    text = (Path(run.HERE) / "config.toml").read_text()
    text = text.replace("dry_run = true", "dry_run = false")
    text = text.replace('data = "/data"', f'data = "{tmp_path}"').replace('shared = "/shared"', f'shared = "{tmp_path}/shared"')
    text = text.replace("blocked_egress = []", 'blocked_egress = ["203.0.113.1"]')
    text = text.replace('instagram_session = "/session/session.json"', 'instagram_session = ""')
    (tmp_path / "config.toml").write_text(text)
    monkeypatch.setenv("OUTREACH_PROXY", "http://egress:8888")
    calls = []

    class FakeRunner:
        def __init__(self, config, db, notion, ig=None, live=False, online=None, **_):
            self.ig, self.online, self.config = None, online, config

        def reconcile(self):
            calls.append("reconcile")
            return 0

        def tick(self):
            calls.append("tick")
            return ticks.pop(0)()

    state = {"up": True}

    class FakeNetwork:
        ip = None

        def __init__(self, *a, **k):
            pass

        def __call__(self):
            return state["up"]

    monkeypatch.setattr(run, "Runner", FakeRunner)
    monkeypatch.setattr(run, "Notion", lambda: None)
    monkeypatch.setattr(run.netcheck, "Network", FakeNetwork)
    monkeypatch.setattr(run.history, "ready", lambda db: None)
    monkeypatch.setattr(run.time, "sleep", lambda s: None)
    previous = signal_module.getsignal(signal_module.SIGTERM)
    return run, calls, state, previous


def test_loop_reconciles_before_the_first_tick_after_an_outage(tmp_path, monkeypatch):
    import signal as signal_module

    def offline():
        return "offline"  # the network probe at the top of the next iteration says it is back

    def back_online_then_stop():
        os.kill(os.getpid(), signal_module.SIGTERM)
        return "idle"

    ticks = [offline, back_online_then_stop]
    run, calls, state, previous = _loop_env(tmp_path, monkeypatch, ticks)
    try:
        run.main(["--config", str(tmp_path / "config.toml"), "loop", "--live"])
    finally:
        signal_module.signal(signal_module.SIGTERM, previous)
    # start reconcile, offline tick, then (network back) reconcile BEFORE the next tick
    assert calls == ["reconcile", "tick", "reconcile", "tick"]


def test_sigterm_during_a_step_lets_it_finish_then_exits(tmp_path, monkeypatch, capsys):
    import signal as signal_module
    finished = []

    def step_interrupted():
        os.kill(os.getpid(), signal_module.SIGTERM)  # docker compose stop arrives mid-step
        finished.append("step completed")
        return "sent"

    run, calls, state, previous = _loop_env(tmp_path, monkeypatch, [step_interrupted])
    try:
        assert run.main(["--config", str(tmp_path / "config.toml"), "loop", "--live"]) == 0
    finally:
        signal_module.signal(signal_module.SIGTERM, previous)
    assert finished == ["step completed"] and calls == ["reconcile", "tick"]  # no further tick
    assert "stopped cleanly between ticks" in capsys.readouterr().out


def _fake_proxy(reply):
    import socket as socket_module
    import threading
    server = socket_module.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    seen = []

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                seen.append(conn.recv(256).decode())
                conn.sendall(reply)

    threading.Thread(target=serve, daemon=True).start()
    return server, seen


def test_probe_goes_through_the_proxy_and_a_down_proxy_is_offline(monkeypatch):
    from outreach import netcheck
    server, seen = _fake_proxy(b"HTTP/1.1 200 Connection established\r\n\r\n")
    port = server.getsockname()[1]
    monkeypatch.setenv("OUTREACH_PROXY", f"http://127.0.0.1:{port}")
    try:
        assert netcheck.online() is True
        assert seen[0].startswith("CONNECT www.instagram.com:443 HTTP/1.1")
    finally:
        server.close()
    import socket as socket_module
    free = socket_module.socket()
    free.bind(("127.0.0.1", 0))
    unused = free.getsockname()[1]
    free.close()
    monkeypatch.setenv("OUTREACH_PROXY", f"http://127.0.0.1:{unused}")  # proxy down: nothing listens
    assert netcheck.online(timeout=1) is False


def test_proxy_refusing_connect_is_offline(monkeypatch):
    from outreach import netcheck
    server, _ = _fake_proxy(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")  # e.g. exit node down
    monkeypatch.setenv("OUTREACH_PROXY", f"http://127.0.0.1:{server.getsockname()[1]}")
    try:
        assert netcheck.online(timeout=1) is False
    finally:
        server.close()


def test_blocked_egress_without_a_proxy_fails_closed(monkeypatch):
    from outreach import netcheck
    monkeypatch.delenv("OUTREACH_PROXY", raising=False)
    net = netcheck.Network("https://echo.invalid", blocked=["203.0.113.9"], probe=lambda: True,
                           fetch=lambda url: "198.51.100.7", log=lambda *_: None)
    assert net() is False  # never runs on the direct route once a home exit node is required


def test_browser_and_egress_check_use_the_same_proxy(monkeypatch):
    from outreach import browser, netcheck
    monkeypatch.setenv("OUTREACH_PROXY", "http://egress:8888")
    assert browser.proxy_options() == {"proxy": {"server": "http://egress:8888"}}
    opened = {}

    class Opener:
        def open(self, url, timeout):
            raise OSError("stop here")

    def build_opener(handler):
        opened["proxies"] = handler.proxies
        return Opener()

    monkeypatch.setattr("urllib.request.build_opener", build_opener)
    with pytest.raises(OSError):
        netcheck.egress_ip("https://api.ipify.org")
    assert opened["proxies"] == {"http": "http://egress:8888", "https": "http://egress:8888"}
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in browser.LAUNCH["args"]


def test_proxy_outage_never_counts_toward_the_shared_halt(env):
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.runner.online = lambda: False  # proxy or exit node down
    for _ in range(5):
        assert e.runner.failure(RuntimeError("net::ERR_PROXY_CONNECTION_FAILED"), "probe") == "offline"
    assert account.read_halt(e.config["paths"]["shared"]) is None


def test_live_refuses_without_the_home_route(tmp_path, monkeypatch):
    run, calls, state, previous = _loop_env(tmp_path, monkeypatch, [])
    monkeypatch.delenv("OUTREACH_PROXY")
    with pytest.raises(SystemExit):
        run.main(["--config", str(tmp_path / "config.toml"), "loop", "--live"])
    monkeypatch.setenv("OUTREACH_PROXY", "http://egress:8888")
    text = (tmp_path / "config.toml").read_text().replace('blocked_egress = ["203.0.113.1"]', "blocked_egress = []")
    (tmp_path / "config.toml").write_text(text)
    with pytest.raises(SystemExit):  # stand-in proxy without a blocklist: dry run only
        run.main(["--config", str(tmp_path / "config.toml"), "loop", "--live"])
    assert calls == []


def test_instagrapi_client_reads_the_shared_session_only(tmp_path, monkeypatch):
    """Outreach on the worker's session: read-only load, proxy, default timeout; never login or save."""
    calls, sent = [], []

    class FakeSession:
        def request(self, method, url, **kwargs):
            sent.append(kwargs)

    class FakeClient:
        def __init__(self):
            self.private, self.public = FakeSession(), FakeSession()

        def load_settings(self, path):
            calls.append(("load", str(path)))

        def set_proxy(self, url):
            calls.append(("proxy", url))

        def login(self, *a, **k):
            raise AssertionError("outreach must never log in")

        def dump_settings(self, *a, **k):
            raise AssertionError("outreach must never save the shared session")

    import sys
    import types
    monkeypatch.setitem(sys.modules, "instagrapi", types.SimpleNamespace(Client=FakeClient))
    monkeypatch.setenv("OUTREACH_PROXY", "http://egress:8888")
    from outreach.instagram import TIMEOUT, Instagram
    session = tmp_path / "session.json"
    session.write_text("{}")
    session.chmod(0o444)
    before = session.read_bytes()
    ig = Instagram(tmp_path / "browser-profile", str(tmp_path), session_path=str(session))
    assert calls == []  # loaded lazily, on the first Instagram call of a tick
    ig.client
    assert calls == [("load", str(session)), ("proxy", "http://egress:8888")]
    assert ig.client.delay_range == [1, 3]
    ig.client.private.request("GET", "https://example.invalid")
    ig.client.public.request("GET", "https://example.invalid", timeout=5)
    assert sent == [{"timeout": TIMEOUT}, {"timeout": 5}]  # default injected, explicit kept
    assert session.read_bytes() == before and not (tmp_path / "browser-profile").exists()


def test_login_command_never_uses_the_shared_session(tmp_path, monkeypatch):
    from outreach import instagram as ig_module, run
    seen = []

    class Stop(Exception):
        pass

    def fake_init(self, profile_dir, shared, client=None, username="", session_path=""):
        seen.append(session_path)
        raise Stop
    monkeypatch.setattr(ig_module.Instagram, "__init__", fake_init)
    text = (Path(run.HERE) / "config.toml").read_text()
    text = text.replace('data = "/data"', f'data = "{tmp_path}"').replace('shared = "/shared"', f'shared = "{tmp_path}/shared"')
    (tmp_path / "config.toml").write_text(text)
    with pytest.raises(Stop):
        run.main(["--config", str(tmp_path / "config.toml"), "login"])
    assert seen == [""]  # browser profile only; instagrapi is never asked to log in


def _fake_instagrapi(monkeypatch, loads):
    """instagrapi stand-in whose load_settings parses the file like the real one (json.load)."""
    import json as json_module
    import sys
    import types

    class FakeSession:
        def request(self, method, url, **kwargs):
            return kwargs

    class FakeClient:
        def __init__(self):
            self.private, self.public, self.user_id = FakeSession(), FakeSession(), None

        def load_settings(self, path):
            with open(path, encoding="utf-8") as handle:
                settings = json_module.load(handle)
            loads.append(settings)
            self.user_id = settings.get("uid")

        def set_proxy(self, url):
            pass

        def user_id_from_username(self, handle):
            return self.user_id
    monkeypatch.setitem(sys.modules, "instagrapi", types.SimpleNamespace(Client=FakeClient))


def test_session_json_is_reloaded_every_tick(tmp_path, monkeypatch):
    from outreach.instagram import Instagram
    loads = []
    _fake_instagrapi(monkeypatch, loads)
    session = tmp_path / "session.json"
    session.write_text('{"uid": "1"}')
    ig = Instagram(tmp_path / "profile", str(tmp_path), session_path=str(session))
    assert loads == []  # nothing read until a tick needs Instagram
    assert ig.resolve("amy") == "1" and ig.resolve("bob") == "1" and len(loads) == 1  # once per tick
    ig.close()  # end of tick
    session.write_text('{"uid": "2"}')  # the worker's session was renewed in place
    assert ig.resolve("amy") == "2" and len(loads) == 2
    assert session.read_text() == '{"uid": "2"}'  # read, never written


def test_unreadable_session_json_skips_the_tick_without_halt(env, tmp_path, monkeypatch):
    from outreach.instagram import Instagram
    loads = []
    _fake_instagrapi(monkeypatch, loads)
    session = tmp_path / "session.json"
    session.write_text('{"uid": "11", "cookies": {')  # caught mid-rewrite
    e = env(athletes=[athlete("a1", "amy")], users={"amy": "11"})
    e.runner.ig = Instagram(tmp_path / "profile", e.config["paths"]["shared"], session_path=str(session))
    for _ in range(5):  # never escalates, however many ticks in a row
        assert e.runner.tick() == "transient"
        e.runner.ig.close()
    assert account.read_halt(e.config["paths"]["shared"]) is None
    assert journal.meta(e.db, "transient_streak") in (None, "", "0")
    assert not rows(e.db) and e.db.execute("SELECT COUNT(*) FROM holds").fetchone()[0] == 0
    assert account.classify(__import__("outreach.instagram", fromlist=["x"]).SessionUnreadable("x")) == "transient"
    session.write_text('{"uid": "11"}')  # rewrite finished: next tick reads it and carries on
    journal.meta(e.db, "next_send_at", "")
    assert e.runner.tick() != "transient" and len(loads) == 1


def test_renamed_profile_hidden_behind_public_api_400_is_skipped_not_halted(env):
    """Seen on the VPS: usernameinfo 404 (ClientNotFoundError), then the public fallback 400."""
    class ClientNotFoundError(Exception):
        pass

    class ClientBadRequestError(Exception):
        pass

    e = env(athletes=[athlete("a1", "gone"), athlete("a2", "bob")], users={"bob": "12"})
    real = e.client.user_id_from_username

    def lookup(handle):
        if handle != "gone":
            return real(handle)
        try:
            raise ClientNotFoundError("We're sorry, we couldn't find that.")
        except ClientNotFoundError:
            try:
                raise OSError("400 Client Error: Bad Request")
            except OSError as http:
                raise ClientBadRequestError(http)
    e.client.user_id_from_username = lookup
    e.runner.tick()
    assert account.read_halt(e.config["paths"]["shared"]) is None
    assert any(r["handle"] == "gone" for r in e.db.execute("SELECT handle FROM holds"))
    assert account.classify(ClientBadRequestError("x")) == "halt"  # other bad requests stay fail-closed


def test_not_found_unwrap_never_downgrades_a_halt_error(env):
    """ChallengeRequired raised while handling a "not found" must still halt every job."""
    class ClientNotFoundError(Exception):
        pass

    e = env(athletes=[athlete("a1", "gone")], users={})

    def lookup(handle):
        try:
            raise ClientNotFoundError("We're sorry, we couldn't find that.")
        except ClientNotFoundError:
            raise ChallengeRequired("checkpoint")
    e.client.user_id_from_username = lookup
    assert e.runner.tick() == "halt"
    assert account.read_halt(e.config["paths"]["shared"])["reason"].startswith("ChallengeRequired")
    assert e.db.execute("SELECT COUNT(*) FROM holds").fetchone()[0] == 0
    with pytest.raises(ChallengeRequired):  # unwrap leaves it untouched at the source too
        Instagram = __import__("outreach.instagram", fromlist=["Instagram"]).Instagram
        Instagram(None, str(e.config["paths"]["shared"]) + "-clear", client=e.client).resolve("gone")


def test_only_pages_limits_sending_to_the_listed_page(env):
    e = env(athletes=[athlete("a1", "amy", **{"Priority Score": {"number": 9}}), athlete("a2", "bob")],
            users={"amy": "11", "bob": "12"})
    e.config["only_pages"] = ["A2"]
    assert e.runner.tick() == "sent"
    assert [r["handle"] for r in rows(e.db)] == ["bob"]  # amy ranks higher but is not listed
    assert e.client.calls.count("send") == 1


def _notion_truncates_to_the_minute(e):
    """Real Notion keeps date-times to the minute (seen on the VPS: 02:55:22 read back as 02:55:00)."""
    original = e.notion.patch

    def patch(page_id, properties):
        original(page_id, properties)
        for value in e.notion.pages[page_id][1]["properties"].values():
            start = ((value.get("date") or {}) if isinstance(value, dict) else {}).get("start") or ""
            if "T" in start:
                stamp = datetime.fromisoformat(start.replace("Z", "+00:00")).replace(second=0, microsecond=0)
                value["date"]["start"] = stamp.isoformat(timespec="milliseconds")
    e.notion.patch = patch
    send = e.client.direct_send

    def send_at_37s(text, user_ids=()):
        message = send(text, user_ids)
        message.timestamp = NOW + timedelta(seconds=37)  # a real send is never on the minute
        return message
    e.client.direct_send = send_at_37s


def test_followup_notion_read_back_matches_at_minute_precision(env):
    e = env(athletes=[followup_ready("a1", "amy")], users={"amy": "11"})
    e.client.thread_for("11").messages.append(msg(1, "1", "first DM", NOW - timedelta(days=8), True))
    _notion_truncates_to_the_minute(e)
    assert e.runner.tick() == "sent"
    assert rows(e.db)[0]["notion_applied_at"]  # read-back matched: no HOLD on the next tick
    assert len(e.notion.patches) == 1 and e.runner.apply_pending() is not False
    assert "HOLD" not in (rows(e.db)[0]["note"] or "")


def test_warm_nudge_notion_read_back_matches_at_minute_precision(env):
    approved = sync.WARM_MESSAGES["Replied"][0]
    page = athlete("a1", "amy", "Replied", **{
        "Date Contacted": dt("2026-11-20"), "Details Sent": {"checkbox": True},
        "Details Sent At": dt("2026-12-01T10:00:00+00:00"), "Synced Signup Nudges Sent": {"number": 0},
        "Copy Follow-Up": rt(approved), "Follow-Up Timing": rt("Signup first follow-up: ready")})
    e = env(athletes=[page], users={"amy": "11"})
    e.client.thread_for("11").messages.append(msg(1, "1", "details", NOW - timedelta(days=8), True))
    _notion_truncates_to_the_minute(e)
    assert e.runner.tick() == "sent"
    assert rows(e.db)[0]["notion_applied_at"]

