"""A recent rise in an injury's training impact is flagged, never acted on."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from api.contracts.rehab_stage import resolve_rehab_stages
from api.services.injury_episode_service import apply_episode_observations, impact_rise
from tests.test_coach_fighter_access import AS_COACH, BASE, FIGHTER, camp  # noqa: F401

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


def _injury(severity="moderate", **changes):
    return {"id": "injury", "athlete_id": "athlete", "episode_id": "episode", "body_area": "Left hamstring",
            "description": "Hamstring strain", "severity": severity, "status": "open", **changes}


def _event(severity, days_ago, injury=None):
    injury = injury or _injury()
    return {"id": str(uuid4()), "athlete_id": injury["athlete_id"], "injury_id": injury["id"],
            "injury_episode_id": injury["episode_id"], "event_type": "injury_checkin",
            "created_at": (NOW - timedelta(days=days_ago)).isoformat(), "payload": {"severity": severity}}


def test_a_recent_rise_names_both_levels_and_when_it_started():
    events = [_event("mild", 10), _event("mild", 6), _event("moderate", 3), _event("moderate", 1)]
    assert impact_rise(_injury(), events, as_of=NOW) == {
        "from_impact": "not_limiting", "to_impact": "limiting", "changed_at": (NOW - timedelta(days=3)).isoformat()}


@pytest.mark.parametrize("events,severity", [
    ([_event("severe", 5), _event("moderate", 2)], "moderate"),      # went down
    ([_event("moderate", 5), _event("moderate", 2)], "moderate"),    # never changed
    ([_event("mild", 30), _event("moderate", 20)], "moderate"),      # rose too long ago
    ([], "moderate"),                                                # no history
])
def test_no_flag_without_a_recent_rise(events, severity):
    assert impact_rise(_injury(severity), events, as_of=NOW) is None


def test_skin_severity_set_by_the_system_is_not_the_athletes_impact():
    events = [_event("mild", 5), _event("severe", 2)]
    assert impact_rise(_injury("severe", severity_source="surface_system"), events, as_of=NOW) is None


def test_system_floor_is_excluded_from_prior_athlete_impact():
    events = [_event("mild", 5), _event("moderate", 3), _event("severe", 1)]
    events[1]["payload"]["severity_source"] = "surface_system"
    events[2]["payload"]["severity_source"] = "manual"
    assert impact_rise(_injury("severe", severity_source="manual"), events, as_of=NOW) == {
        "from_impact": "not_limiting", "to_impact": "cant_train",
        "changed_at": (NOW - timedelta(days=1)).isoformat(),
    }


def test_unattributed_legacy_skin_events_cannot_supply_the_previous_impact():
    injury = _injury("severe", severity_source="manual", injury_type="abrasion")
    injury["description"] = "Mat burn"
    legacy = _event("moderate", 3, injury)
    manual = _event("severe", 1, injury)
    manual["payload"]["severity_source"] = "manual"
    assert impact_rise(injury, [legacy, manual], as_of=NOW) is None
    legacy["payload"]["severity_source"] = None
    assert impact_rise(injury, [legacy, manual], as_of=NOW)["from_impact"] == "limiting"


@pytest.mark.parametrize("medical_gate", [False, True])
def test_the_flag_changes_no_stage_or_gate(medical_gate):
    events = [_event("mild", 5), _event("moderate", 2)]
    flat = apply_episode_observations(_injury(), [_event("moderate", 5), _event("moderate", 2)], as_of=NOW)
    risen = apply_episode_observations(_injury(), events, as_of=NOW)
    assert risen["impact_rise"]["to_impact"] == "limiting" and flat["impact_rise"] is None
    checkin = {"sharp_pain": True} if medical_gate else None
    first = resolve_rehab_stages([flat], current_checkin=checkin)["injury"]
    second = resolve_rehab_stages([risen], current_checkin=checkin)["injury"]
    assert first.stage is not None
    assert first.medical_gate is medical_gate
    assert second == first


def test_coach_sees_a_recent_rise_only_while_injuries_are_shared(camp):  # noqa: F811
    client, store, connection = camp
    injury = store.create_injury_flag(FIGHTER, dict(body_area="Left hamstring", description="Hamstring strain",
                                                    severity="moderate", status="open", side="left"))
    now = datetime.now(timezone.utc)
    for severity, days_ago in (("mild", 4), ("moderate", 1)):
        event = {**_event(severity, 0, {**injury, "athlete_id": FIGHTER}), "athlete_id": FIGHTER,
                 "created_at": (now - timedelta(days=days_ago)).isoformat()}
        store.injury_episode_events[event["id"]] = event
    row = client.get(BASE + "/injuries/rehab", headers=AS_COACH).json()["injuries"][0]
    assert row["injury_id"] == injury["id"]
    assert row["impact_rise"]["from_impact"] == "not_limiting" and row["impact_rise"]["to_impact"] == "limiting"
    connection["share_injuries"] = False
    assert client.get(BASE + "/injuries/rehab", headers=AS_COACH).json() == {"shared": False, "injuries": []}


def _report(status, days_ago, severity="mild"):
    return {**_event(severity, days_ago), "payload": {"severity": severity, "latest_reported_status": status,
                                                      "explicit_report": True}}


def test_a_minor_injury_reported_better_three_times_suggests_resolving():
    from api.services.injury_episode_service import resolve_suggested
    better = [_report("ongoing", 9), _report("improving", 6), _report("improving", 4), _report("improving", 1)]
    mild = _injury("mild", latest_reported_status="improving")
    assert resolve_suggested(mild, better, as_of=NOW) is True
    # Not after a Same in the last three, not while limiting, not for system-set skin severity.
    assert resolve_suggested(mild, better[:-1] + [_report("ongoing", 1)], as_of=NOW) is False
    assert resolve_suggested(_injury("moderate", latest_reported_status="improving"), better, as_of=NOW) is False
    assert resolve_suggested({**mild, "severity_source": "surface_system"}, better, as_of=NOW) is False
    assert resolve_suggested(mild, better[-2:], as_of=NOW) is False
    assert apply_episode_observations(mild, better, as_of=NOW)["resolve_suggested"] is True


@pytest.mark.parametrize("days_ago,expected", [(7, True), (4, False), (0, False), (-1, True)])
def test_delayed_worsening_breaks_the_resolve_streak(days_ago, expected):
    reports = [_report("improving", ago) for ago in (6, 3, 1)]
    delayed = {**_event("mild", days_ago), "event_type": "delayed_rehab_response", "payload": {"response": "worse"}}
    row = apply_episode_observations(_injury("mild", latest_reported_status="improving"), [*reports, delayed], as_of=NOW)
    assert row["resolve_suggested"] is expected
