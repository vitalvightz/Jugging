import json
import subprocess
import sys

import pytest

from fightcamp import import_fight_iq as importer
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


def test_duplicate_text_against_existing_bank(import_files):
    bank, batch, question, original = import_files
    question["question"] = original["questions"][0]["question"]
    batch.write_text(json.dumps([question]), encoding="utf-8")
    before = bank.read_bytes()
    with pytest.raises(ValueError, match="Duplicate question text"):
        prepare_import(bank, [batch])
    assert bank.read_bytes() == before


@pytest.mark.parametrize("failure", [None, "pytest", "commit", "push", "pr"])
def test_pr_restores_main_and_preserves_committed_imports(
    import_files, tmp_path, monkeypatch, capsys, failure
):
    bank, batch, question, _ = import_files
    batch.write_text(json.dumps([question]), encoding="utf-8")
    root = tmp_path / "repo"
    data = root / "data"
    data.mkdir(parents=True)
    target = data / "fight_iq_bank.json"
    target.write_bytes(bank.read_bytes())
    original = target.read_bytes()
    remote = tmp_path / "remote.git"
    real_run = subprocess.run

    def git(*args):
        return real_run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-b", "Main")
    git("config", "user.name", "Importer Test")
    git("config", "user.email", "importer@example.invalid")
    git("add", "data/fight_iq_bank.json")
    git("commit", "-m", "Original bank")
    git("init", "--bare", str(remote))
    git("remote", "add", "origin", str(remote))
    git("push", "-u", "origin", "Main")

    def simulated_run(command, **kwargs):
        if command[0] == "gh":
            step = "pr" if command[1:3] == ["pr", "create"] else "auth"
        elif command[0] == sys.executable:
            step = "pytest"
        else:
            step = command[1]
        if step == failure:
            raise subprocess.CalledProcessError(1, command)
        if step in {"pytest", "auth", "pr"}:
            return subprocess.CompletedProcess(command, 0, stdout="")
        return real_run(command, **kwargs)

    monkeypatch.setattr(importer, "DATA_DIR", data)
    monkeypatch.setattr(sys, "argv", ["import_fight_iq", str(batch), "--pr"])
    monkeypatch.setattr(importer.subprocess, "run", simulated_run)
    if failure:
        with pytest.raises(SystemExit) as exc:
            importer.main()
        assert exc.value.code == 1
    else:
        importer.main()

    assert git("branch", "--show-current") == "Main"
    assert git("status", "--porcelain") == ""
    assert target.read_bytes() == original
    branches = git("branch", "--list", "content/fight-iq-*", "--format=%(refname:short)")
    if failure in {"pytest", "commit"}:
        assert not branches
        return

    assert branches
    committed = json.loads(git("show", f"{branches}:data/fight_iq_bank.json"))
    assert committed["questions"][-1] == question
    assert git("diff", "--name-only", "Main", branches) == "data/fight_iq_bank.json"
    if failure:
        assert branches in capsys.readouterr().err
    remote_branch = git("ls-remote", "--heads", "origin", branches)
    assert bool(remote_branch) == (failure != "push")
