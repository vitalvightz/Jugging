"""Append validated Fight IQ batches without AI or runtime changes.

Run from the repository with its Python environment:
    python -m fightcamp.import_fight_iq batch.json --check
    python -m fightcamp.import_fight_iq batch.json --pr

PR mode needs push access to origin and an authenticated GitHub CLI.
It uses the latest origin/Main in a temporary checkout and opens a PR for review.
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from stat import S_IMODE
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .config import DATA_DIR
from .fight_iq_library import FightIQBank


def read_bank(path: Path) -> FightIQBank:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(raw, list):
        raw = {"questions": raw}
    return FightIQBank.model_validate_json(json.dumps(raw))


def prepare_import(bank_path: Path, batches: list[Path]) -> tuple[str, int, int]:
    existing = read_bank(bank_path)
    additions = tuple(question for path in batches for question in read_bank(path).questions)
    if not additions:
        raise ValueError("No questions to import")
    combined = FightIQBank(questions=existing.questions + additions)
    # Pydantic validates new question fields; its bank validator rejects duplicate keys.
    seen = set()
    for question in combined.questions:
        if not re.fullmatch(
            rf"{re.escape(question.sport)}\.{re.escape(question.style)}\.\d{{3,}}",
            question.key,
        ):
            raise ValueError(f"Key does not match sport/style: {question.key}")
        text = " ".join(question.question.split()).casefold()
        if text in seen:
            raise ValueError(f"Duplicate question text: {question.key}")
        seen.add(text)
    content = json.dumps(combined.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    return content, len(additions), len(combined.questions)


def write_bank(path: Path, content: str) -> None:
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(content)
        temp.chmod(S_IMODE(path.stat().st_mode))
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def run(root: Path, *command: str) -> None:
    subprocess.run(command, cwd=root, check=True)


def report_validation(added: int, total: int) -> None:
    print(f"Validated {added} new questions ({total} total). Tactical answer correctness still requires human review.",
          flush=True)


def publish_import(root: Path, batches: list[Path], bank_path: Path) -> None:
    run(root, "git", "fetch", "--no-tags", "origin", "refs/heads/Main:refs/remotes/origin/Main")
    with TemporaryDirectory(prefix="fight-iq-import-") as directory:
        checkout = Path(directory) / "checkout"
        run(root, "git", "worktree", "add", "--detach", str(checkout), "refs/remotes/origin/Main")
        try:
            bank = checkout / bank_path
            content, added, total = prepare_import(bank, batches)
            report_validation(added, total)
            run(checkout, "gh", "auth", "status")
            write_bank(bank, content)
            tests = ["tests/test_fight_iq_library.py"]
            importer_test = "tests/test_fight_iq_importer.py"
            # The target branch may predate the importer and its own tests.
            if (checkout / importer_test).is_file():
                tests.append(importer_test)
            run(checkout, sys.executable, "-m", "pytest", "-q", *tests)
            title = f"Add {added} Fight IQ " + ("question" if added == 1 else "questions")
            run(checkout, "git", "commit", "-m", title, "--", str(bank_path))
            branch = "content/fight-iq-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
            run(checkout, "git", "branch", branch, "HEAD")
            print(f"Saved import branch: {branch}", flush=True)
            pushed = False
            try:
                run(checkout, "git", "push", "-u", "origin", branch)
                pushed = True
                run(checkout, "gh", "pr", "create", "--base", "Main", "--head", branch, "--title", title,
                    "--body", f"Append {added} validated questions ({total} total). Focused tests passed. Review the tactical answers before merging.")
            except (OSError, subprocess.CalledProcessError, KeyboardInterrupt):
                if not pushed:
                    print(f"Retry push: git push -u origin {branch}", file=sys.stderr)
                print(f"Check PR: gh pr view {branch}", file=sys.stderr)
                print(f"If no PR exists: gh pr create --base Main --head {branch} --fill", file=sys.stderr)
                raise
        finally:
            run(root, "git", "worktree", "remove", "--force", str(checkout))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batches", nargs="+", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Validate only, without writing")
    mode.add_argument("--pr", action="store_true", help="Validate, test and open a content-only PR")
    args = parser.parse_args()
    bank_path = Path("data/fight_iq_bank.json")
    root = DATA_DIR.parent
    bank = root / bank_path

    try:
        if args.pr:
            publish_import(root, args.batches, bank_path)
        else:
            content, added, total = prepare_import(bank, args.batches)
            report_validation(added, total)
            if not args.check:
                write_bank(bank, content)
                print(f"Updated {bank}")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Import stopped: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Import interrupted.\n")


if __name__ == "__main__":
    main()
