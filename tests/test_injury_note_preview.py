import json
from pathlib import Path

import pytest

from fightcamp import injury_synonyms
from fightcamp.injury_location_registry import canonicalize_location_from_registry
from fightcamp.injury_note_preview import preview_injury_note


@pytest.fixture(scope="module", autouse=True, params=["0", "1"])
def parser_mode(request):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("UNLXCK_DISABLE_SPACY", request.param)
        monkeypatch.setattr(injury_synonyms, "_NLP_INITIALIZED", False)
        monkeypatch.setattr(injury_synonyms, "_NLP", None)
        monkeypatch.setattr(injury_synonyms, "_MATCHERS_INITIALIZED", False)
        monkeypatch.setattr(injury_synonyms, "INJURY_MATCHER", None)
        monkeypatch.setattr(injury_synonyms, "LOCATION_MATCHER", None)
        monkeypatch.setattr(injury_synonyms, "INJURY_MATCH_ID_TO_CANONICAL", {})
        monkeypatch.setattr(injury_synonyms, "LOC_MATCH_ID_TO_CANONICAL", {})
        yield


def test_note_preview_handles_typos_negation_and_multiple_areas():
    assert preview_injury_note("Left shoudler hurts on bench, no swelling. Right ankle hurts on landing.") == [
        {"location": "shoulder", "area": "shoulder", "side": "left", "detail": "left shoudler hurts on bench", "trigger": "bench", "injury_type": "pain"},
        {"location": "ankle", "area": "ankle", "side": "right", "detail": "right ankle hurts on landing", "trigger": "landing", "injury_type": "pain"},
    ]
    assert preview_injury_note("No left knee pain") == []


def test_note_preview_leaves_unknown_laterality_for_review():
    assert preview_injury_note("Shoulder hurts") == [
        {"location": "shoulder", "area": "shoulder", "side": "", "detail": "shoulder hurts", "trigger": None, "injury_type": "pain"},
    ]
    assert preview_injury_note("Feeling good today") == []
    assert preview_injury_note("Left knee hurts [red_flags:none]")[0]["detail"] == "left knee hurts"


def test_note_preview_normalizes_colloquial_body_area():
    assert preview_injury_note("my arse") == [
        {"location": "glutes", "area": "arse", "side": "", "detail": "my arse", "trigger": None, "injury_type": None},
    ]


@pytest.mark.parametrize("alias, location", injury_synonyms.LOCATION_MAP.items())
def test_every_registered_location_alias(alias, location):
    expected = canonicalize_location_from_registry(location)
    if location == "unspecified":
        assert preview_injury_note(alias) == []
    else:
        assert expected in [canonicalize_location_from_registry(item["location"]) for item in preview_injury_note(alias)]


@pytest.mark.parametrize("note, location, side, injury_type", [
    ("left ACL", "knee", "left", None),
    ("pulled hammy", "hamstring", "", "strain"),
    ("rolled ankle", "ankle", "", "sprain"),
    ("left internal obliques strain", "obliques", "left", "strain"),
    ("torn ACL", "knee", "", "acl_tear"),
    ("concussion", "head", "", "concussion"),
    ("tennis elbow", "elbow", "", "tendonitis"),
    ("right shoudler", "shoulder", "right", None),
])
def test_note_preview_recognizes_region_and_type(note, location, side, injury_type):
    result = preview_injury_note(note)
    assert [(item["location"], item["side"], item["injury_type"]) for item in result] == [(location, side, injury_type)]


def test_multiple_locations_are_not_a_single_match():
    assert {item["location"] for item in preview_injury_note("knee shoulder")} == {"knee", "shoulder"}


def test_exact_and_misspelled_locations_remain_ambiguous():
    assert {item["location"] for item in preview_injury_note("shoudler knee pain")} == {"knee", "shoulder"}


def test_untyped_follow_up_does_not_erase_type():
    assert preview_injury_note("rolled ankle. ankle")[0]["injury_type"] == "sprain"


def test_conflicting_types_stay_unset():
    assert preview_injury_note("rolled ankle. tight ankle. rolled ankle")[0]["injury_type"] is None


@pytest.mark.parametrize("note", ["without knee injury", "without left knee pain"])
def test_negated_location_is_not_selected(note):
    assert preview_injury_note(note) == []


def test_type_without_location_requests_area():
    assert preview_injury_note("sprain") == [
        {"location": "", "area": "", "side": "", "detail": "sprain", "trigger": None, "injury_type": "sprain"},
    ]


def test_multiple_types_without_locations_remain_selectable():
    suggestions = preview_injury_note("sprain. strain")
    assert {(item["location"], item["injury_type"]) for item in suggestions} == {
        ("", "sprain"), ("", "strain"),
    }


@pytest.mark.parametrize("anatomy", ["acl", "mcl", "lcl", "pcl", "meniscus"])
def test_precise_anatomy_retains_alias_and_parent_region(anatomy):
    result = preview_injury_note(f"left {anatomy}")
    assert [(item["location"], item["area"], item["side"]) for item in result] == [
        ("knee", anatomy, "left"),
    ]


def test_location_matching_runs_once_when_spelling_is_unchanged(monkeypatch):
    from fightcamp import injury_note_preview

    calls = []
    original = injury_note_preview.canonicalize_locations

    def track(text):
        calls.append(text)
        return original(text)

    monkeypatch.setattr(injury_note_preview, "canonicalize_locations", track)
    injury_note_preview.preview_injury_note("left lcl")
    assert calls == ["left lcl"]


@pytest.mark.parametrize("note", ["pain landing at an angle", "feels sore when running"])
def test_typo_recovery_does_not_invent_anatomy(note):
    assert all(not suggestion["location"] for suggestion in preview_injury_note(note))


def test_body_map_uses_current_location_vocabulary():
    artifact = Path(__file__).resolve().parents[1] / "web/lib/body-map-aliases.generated.json"
    groups = json.loads(artifact.read_text(encoding="utf-8"))
    assert {alias: location for location, aliases in groups.items() for alias in aliases} == {
        alias: location for alias, location in injury_synonyms.LOCATION_MAP.items() if location != "unspecified"
    }


@pytest.mark.parametrize("note,expected", [
    ("snapped", [("", "", "fracture")]),
    ("snapped left wrist", [("wrist", "left", "fracture")]),
    ("snapped my collarbone", [("chest", "", "fracture")]),
    ("right ankle snapped", [("ankle", "right", "fracture")]),
    ("snapped achilles", [("achilles", "", "tendon_rupture")]),
    ("tendon snapped", [("", "", "tendon_rupture")]),
    ("torn left ACL", [("knee", "left", "acl_tear")]),
    ("pulled hammy", [("hamstring", "", "strain")]),
    ("rolled right ankle", [("ankle", "right", "sprain")]),
    ("tennis elbow", [("elbow", "", "tendonitis")]),
    ("left thumb mat burn", [("fingers", "left", "abrasion")]),
    ("no fracture", []),
    ("shoulder snaps sometimes", [("shoulder", "", None)]),
])
def test_shared_synonyms_resolve_location_and_type(note, expected):
    assert [(m["location"], m["side"], m["injury_type"]) for m in preview_injury_note(note)] == expected


def test_snap_note_uses_selected_area_for_structural_type():
    wrist = preview_injury_note("snapped", context_area="Left wrist")
    achilles = preview_injury_note("snapped", context_area="Right Achilles")
    assert (wrist[0]["location"], wrist[0]["side"], wrist[0]["injury_type"]) == ("wrist", "left", "fracture")
    assert (achilles[0]["location"], achilles[0]["side"], achilles[0]["injury_type"]) == (
        "achilles", "right", "tendon_rupture",
    )
