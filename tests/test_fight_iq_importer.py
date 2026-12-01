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


@pytest.mark.parametrize(("failure", "has_importer_tests"), [
    (None, True),
    (None, False),
    ("pytest", True),
    ("commit", True),
    ("push", True),
    ("pr", True),
])
def test_pr_uses_current_main_without_touching_callers_checkout(
    import_files, tmp_path, monkeypatch, capsys, failure, has_importer_tests
):
    bank, _, question, original = import_files
    root = tmp_path / "repo"
    data = root / "data"
    data.mkdir(parents=True)
    target = data / "fight_iq_bank.json"
    target.write_bytes(bank.read_bytes())
    remote = tmp_path / "remote.git"
    real_run = subprocess.run

    def git(*args):
        return real_run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-b", "Main")
    git("config", "user.name", "Importer Test")
    git("config", "user.email", "importer@example.invalid")
    library_test = "tests/test_fight_iq_library.py"
    importer_test = "tests/test_fight_iq_importer.py"
    expected_tests = [library_test]
    if has_importer_tests:
        expected_tests.append(importer_test)
    (root / "tests").mkdir()
    for path in expected_tests:
        (root / path).touch()
    git("add", "data/fight_iq_bank.json", "tests")
    git("commit", "-m", "Original bank")
    git("branch", "operator")
    git("init", "--bare", str(remote))
    git("remote", "add", "origin", str(remote))
    upstream_question = {**question, "key": "boxing.brawler.998", "question": "New question already on Main?"}
    upstream_bank = {"questions": original["questions"] + [upstream_question]}
    target.write_text(json.dumps(upstream_bank), encoding="utf-8")
    git("commit", "-am", "Advance the bank on Main")
    git("push", "-u", "origin", "Main")
    git("switch", "operator")
    caller_head = git("rev-parse", "HEAD")
    local_edit = target.read_bytes() + b"\n"
    target.write_bytes(local_edit)
    git("add", "data/fight_iq_bank.json")
    batch = root / "batch.json"
    batch.write_text(json.dumps([question]), encoding="utf-8")
    caller_status = git("status", "--porcelain")
    caller_index = git("rev-parse", ":data/fight_iq_bank.json")

    def simulated_run(command, **kwargs):
        if command[0] == "gh":
            step = "pr" if command[1:3] == ("pr", "create") else "auth"
        elif command[0] == sys.executable:
            step = "pytest"
            assert list(command[4:]) == expected_tests
            assert all((kwargs["cwd"] / path).is_file() for path in expected_tests)
            (kwargs["cwd"] / "test-generated.txt").touch()
        else:
            step = command[1]
        if step == failure:
            raise subprocess.CalledProcessError(1, command)
        if step in {"pytest", "auth", "pr"}:
            return subprocess.CompletedProcess(command, 0)
        return real_run(command, **kwargs)

    monkeypatch.setattr(importer, "DATA_DIR", data)
    monkeypatch.chdir(root)
    monkeypatch.setattr(sys, "argv", ["import_fight_iq", batch.name, "--pr"])
    monkeypatch.setattr(importer.subprocess, "run", simulated_run)
    if failure:
        with pytest.raises(SystemExit) as exc:
            importer.main()
        assert exc.value.code == 1
    else:
        importer.main()

    assert git("branch", "--show-current") == "operator"
    assert git("rev-parse", "HEAD") == caller_head
    assert git("status", "--porcelain") == caller_status
    assert git("rev-parse", ":data/fight_iq_bank.json") == caller_index
    assert target.read_bytes() == local_edit
    assert git("worktree", "list", "--porcelain").count("worktree ") == 1
    branches = git("branch", "--list", "content/fight-iq-*", "--format=%(refname:short)")
    if failure in {"pytest", "commit"}:
        assert not branches
        return

    assert branches
    committed = json.loads(git("show", f"{branches}:data/fight_iq_bank.json"))
    assert committed["questions"] == upstream_bank["questions"] + [question]
    assert git("diff", "--name-only", "origin/Main", branches) == "data/fight_iq_bank.json"
    if failure:
        message = capsys.readouterr().err
        assert f"gh pr view {branches}" in message
        assert (f"git push -u origin {branches}" in message) == (failure == "push")
    remote_branch = git("ls-remote", "--heads", "origin", branches)
    assert bool(remote_branch) == (failure != "push")
