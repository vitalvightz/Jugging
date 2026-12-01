import json

import pytest

from fightcamp.fight_iq_library import FightIQBank, load_fight_iq_bank
from fightcamp.import_fight_iq import prepare_import, write_bank


@pytest.fixture
def import_files(tmp_path):
    original = load_fight_iq_bank().model_dump(mode="json")
    bank = tmp_path / "bank.json"
    bank.write_text(json.dumps(original), encoding="utf-8")
    question = {
        **original["questions"][0],
        "key": "boxing.brawler.999",
        "style": "brawler",
        "question": "Unique test question?",
    }
    batch = tmp_path / "batch.json"
    return bank, batch, question, original


def test_append_preserves_bank_and_validates_result(import_files):
    bank, batch, question, original = import_files
    batch.write_text(json.dumps({"questions": [question]}), encoding="utf-8")
    before = bank.read_bytes()
    content, added, total = prepare_import(bank, [batch])
    assert added == 1
    assert total == len(original["questions"]) + 1
    assert bank.read_bytes() == before
    assert json.loads(content)["questions"] == original["questions"] + [question]
    write_bank(bank, content)
    assert len(FightIQBank.model_validate_json(bank.read_bytes()).questions) == total


@pytest.mark.parametrize("change", [
    {"key": "boxing.distance_striker.001"},
    {"key": "mma.brawler.999"},
    {"correct_index": 3},
    {"options": ["Same", "Same", "Other"]},
    {"sport": "unknown"},
    {"source_ids": ["source"]},
])
def test_invalid_batch_leaves_bank_unchanged(import_files, change):
    bank, batch, question, _ = import_files
    batch.write_text(json.dumps({"questions": [{**question, **change}]}), encoding="utf-8")
    before = bank.read_bytes()
    with pytest.raises(ValueError):
        prepare_import(bank, [batch])
    assert bank.read_bytes() == before


def test_multiple_batches_and_duplicate_text(import_files, tmp_path):
    bank, batch, question, _ = import_files
    batch.write_text(json.dumps([question]), encoding="utf-8")
    second = tmp_path / "second.json"
    duplicate = {**question, "key": "boxing.brawler.998"}
    second.write_text(json.dumps([duplicate]), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate question text"):
        prepare_import(bank, [batch, second])
    second.write_text(json.dumps([{**duplicate, "question": "Another unique test question?"}]), encoding="utf-8")
    assert prepare_import(bank, [batch, second])[1] == 2


def test_empty_batch_rejected(import_files):
    bank, batch, _, _ = import_files
    batch.write_text('{"questions": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="No questions"):
        prepare_import(bank, [batch])
