import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.models import PlanRequest
from api.services.effective_structured_plan import resolve_effective_structured_plan
from api.services.open_plan_timeline import project_open_structured_plan
from api.stage2_automation import OpenAIStage2Automator
from api.structured_plan_deterministic_fallback import _source_block
from api.structured_plan_faithfulness import _open_source_sessions, check_structured_faithfulness
from fightcamp.exercise_identity import normalize_exercise_key
from fightcamp.goal_preservation import validate_goal_preservation
from fightcamp.main import generate_plan_sync
from fightcamp.open_programming import AUTHORITY, authorize_open_programme
from fightcamp.programme_fidelity import programme_fidelity_findings
from fightcamp.structured_session_identity import identity_tokens
from fightcamp.weekly_schedule_view import normalize_weekday
from support import FakeOpenAIClient
from test_structured_plan_generation import _open_plan_candidate


@pytest.fixture(scope="module")
def stage1():
    fixture = Path(__file__).parent / "fixtures/stage2_coaching/luna_comparison_intake.json"
    intake = json.loads(fixture.read_text())
    intake.update(fight_date="", no_scheduled_fight=True)
    return generate_plan_sync(PlanRequest(**intake).to_payload())


def _proposal(brief):
    programming = brief["open_programming"]
    choices = programming["choices"]
    sessions = {key: [group[0] for group in groups]
                for key, groups in programming["appointments"].items()}
    return {
        "sessions": sessions,
        "coaching": {
            data["assignment"]["name"]: {
                "how": "Use a stable stance and move smoothly.",
                "cue": "Keep the trunk steady.",
                "purpose": "Develop repeatable output.",
                "easier": "Use less effort while keeping the same movement.",
                "stop": "Stop if pain appears or technique breaks down.",
            } for data in choices.values()
        },
        "summary": "Build repeatable output and protect coaching sessions.",
        "weeks": ["Review contact fatigue before changing the work."] * 4,
        "reassess": "Compare movement quality and recovery between sessions.",
    }


def _varied_proposal(brief):
    proposal = _proposal(brief)
    programming = brief["open_programming"]
    for key, groups in programming["appointments"].items():
        if not key.startswith("2."):
            continue
        for index, group in enumerate(groups):
            original = programming["choices"][group[0]]["assignment"]
            for option in group[1:]:
                alternative = programming["choices"][option]["assignment"]
                if alternative["name"] != original["name"]:
                    proposal["sessions"][key][index] = option
                    try:
                        authorize_open_programme(brief, json.dumps(proposal))
                    except ValueError:
                        proposal["sessions"][key][index] = group[0]
                    else:
                        return proposal
    pytest.fail("No eligible substitution retained the goal and workload contracts")


def _converter_card(brief, text):
    """Queue schema-shaped converter output at the API boundary."""
    spec = brief["open_plan_spec"]
    plan = _open_plan_candidate(weekday="Mon")
    week_template = plan["weeks"][0]
    day_template = week_template["days"][0]
    session_template = day_template["sessions"][0]
    plan["weeks"] = []
    source = _open_source_sessions(text)
    weekdays = sorted({normalize_weekday(day) for day in spec["weekly_template"]["training_days"]},
                      key=("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun").index)
    for window in spec["weekly_session_plan"]["weeks"]:
        number = window["week"]
        week = {**deepcopy(week_template), "week_index": number, "week_id": f"week-{number}", "days": []}
        plan["weeks"].append(week)
        for weekday in weekdays:
            day = {**deepcopy(day_template), "weekday": weekday, "day_id": f"day-{number}-{weekday}", "sessions": []}
            week["days"].append(day)
            for index, item in enumerate(window["sessions"]):
                if normalize_weekday(item["weekday"]) != weekday or not item.get("exercises"):
                    continue
                title = item["label"]
                session_type = "conditioning" if item["category"] == "conditioning" else "strength_power"
                session = {**deepcopy(session_template), "title": title, "session_id": f"session-{number}-{index}",
                           "session_type": session_type, "blocks": []}
                lines = source[(number, weekday, tuple(sorted(identity_tokens(title))))][0]
                for position, exercise in enumerate(item["exercises"]):
                    name = exercise["name"]
                    parsed = _source_block(lines, name)
                    assert parsed, (name, lines)
                    session["blocks"].append({
                        "block_id": f"block-{number}-{index}-{position}",
                        "block_type": "conditioning" if item["category"] == "conditioning" else "strength",
                        "display_name": name,
                        **parsed,
                    })
                # A faithful but differently ordered conversion must follow the approved sequence.
                session["blocks"].reverse()
                day["sessions"].append(session)
    return plan


def test_approved_choices_reach_structured_conversion_and_persistence(stage1, monkeypatch):
    monkeypatch.setenv("UNLXCK_STAGE2_STRUCTURED_PLAN", "1")
    monkeypatch.setenv("UNLXCK_STAGE2_STRUCTURED_REPAIR", "0")
    brief = stage1["planning_brief"]
    proposal = json.dumps(_varied_proposal(brief))
    approved, text = authorize_open_programme(brief, proposal)
    converter = _converter_card(approved, text)
    client = FakeOpenAIClient([
        SimpleNamespace(output_text=proposal, id="programming"),
        SimpleNamespace(output_text=json.dumps(converter), id="structured"),
    ])

    result = asyncio.run(OpenAIStage2Automator(client=client, model="test").finalize(stage1_result=stage1))

    saved = result["planning_brief"]["open_plan_spec"]["weekly_session_plan"]
    assert result["stage2_status"] == "stage2_pass"
    assert result["structured_plan"], result["stage2_validator_report"]["structured_plan"]
    assert saved["authority"] == AUTHORITY
    assert saved["weeks"][1]["sessions"] != brief["open_plan_spec"]["weekly_session_plan"]["weeks"][1]["sessions"]
    assert result["planning_brief"] == approved
    assert validate_goal_preservation(approved) == []
    actual = result["structured_plan"]["weeks"][1]
    for day in actual["days"]:
        for session in day["sessions"]:
            expected = next((item.get("exercises") for item in saved["weeks"][1]["sessions"]
                             if normalize_weekday(item["weekday"]) == day["weekday"] and item["label"] == session["title"]), None)
            if expected:
                assert [normalize_exercise_key(block["display_name"]) for block in session["blocks"]] == [
                    normalize_exercise_key(item["name"]) for item in expected
                ]
                assert all(block["execution_instructions"] and block["coaching_cues"] and block["purpose"]
                           and block["regression_options"] and block["stop_rules"] for block in session["blocks"])
    assert len(client.responses.calls) == 2

    stored = {**result, "id": "test-open-plan", "created_at": "2026-11-23T08:00:00Z"}
    athlete_card = resolve_effective_structured_plan(stored)
    projected, calendar = project_open_structured_plan(stored, athlete_card, current_training_day="2026-12-03")
    assert calendar["projection_status"] == "projected"
    assert projected["weeks"][1]["start_date"] == "2026-11-30"
    assert all(block.get("block_id") for day in projected["weeks"][1]["days"]
               for session in day["sessions"] for block in session["blocks"])


def test_ineligible_proposal_holds_without_conversion(stage1):
    proposal = _proposal(stage1["planning_brief"])
    next(iter(proposal["sessions"].values()))[0] = "unapproved"
    client = FakeOpenAIClient([SimpleNamespace(output_text=json.dumps(proposal), id="invalid")])
    result = asyncio.run(OpenAIStage2Automator(client=client, model="test").finalize(stage1_result=stage1))
    assert result["status"] == "review_required"
    assert result["plan_text"] == ""
    assert result["stage2_validator_report"]["errors"][0]["code"] == "open_programme_rejected"
    assert len(client.responses.calls) == 1


def test_render_and_conversion_drift_are_distinct_from_programming(stage1):
    brief = stage1["planning_brief"]
    approved, text = authorize_open_programme(brief, json.dumps(_varied_proposal(brief)))
    assert programme_fidelity_findings(approved, text) == []
    assert programme_fidelity_findings(approved, text.replace("## Session Cards", "## Training"))[0]["code"] == "open_programme_render_mismatch"

    converter = _converter_card(approved, text)
    block = next(block for day in converter["weeks"][1]["days"] for session in day["sessions"]
                 for block in session["blocks"] if block.get("sets"))
    block["sets"] += 3
    assert any("PRESCRIPTION_CHANGED" in finding for finding in check_structured_faithfulness(converter, text, approved))
    block["display_name"] = "Unapproved exercise"
    assert any("membership differs" in finding for finding in check_structured_faithfulness(converter, text, approved))
