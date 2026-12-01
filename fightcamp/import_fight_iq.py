"""Append validated Fight IQ batches without AI or runtime changes.

Run from the repository with its Python environment:
    python -m fightcamp.import_fight_iq batch.json --check
    python -m fightcamp.import_fight_iq batch.json --pr
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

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
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(content)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batches", nargs="+", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Validate only, without writing")
    mode.add_argument("--pr", action="store_true", help="Validate, test and open a content-only PR")
    args = parser.parse_args()
    root = DATA_DIR.parent
    bank = DATA_DIR / "fight_iq_bank.json"

    def run(*command: str, capture: bool = False) -> str:
        return subprocess.run(command, cwd=root, check=True, text=True, capture_output=capture).stdout or ""

    try:
        if args.pr:
            if run("git", "branch", "--show-current", capture=True).strip() != "Main":
                raise ValueError("Switch to Main before importing with --pr")
            if run("git", "status", "--porcelain", capture=True).strip():
                raise ValueError("Use a clean worktree; keep downloaded batches outside the repository")
            run("git", "fetch", "origin", "Main")
            if run("git", "rev-parse", "HEAD", capture=True).strip() != run("git", "rev-parse", "FETCH_HEAD", capture=True).strip():
                raise ValueError("Main is not up to date; run git pull --ff-only and retry")
            run("gh", "auth", "status")

        content, added, total = prepare_import(bank, args.batches)
        print(f"Validated {added} new questions; {total} total. Tactical answer correctness still requires human review.")
        if args.check:
            return

        if not args.pr:
            write_bank(bank, content)
            print(f"Updated {bank}")
            return

        branch = "content/fight-iq-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        run("git", "switch", "-c", branch)
        committed = pushed = False
        try:
            write_bank(bank, content)
            run(sys.executable, "-m", "pytest", "-q", "tests/test_fight_iq_library.py", "tests/test_fight_iq_importer.py")
            run("git", "add", "data/fight_iq_bank.json")
            title = f"Add {added} Fight IQ questions"
            run("git", "commit", "-m", title)
            committed = True
            run("git", "push", "-u", "origin", branch)
            pushed = True
            run("gh", "pr", "create", "--base", "Main", "--head", branch, "--title", title,
                "--body", f"Append {added} validated questions ({total} total). Existing content and runtime logic unchanged. Focused tests passed. Tactical content must be reviewed before merge.")
        except (OSError, ValueError, subprocess.CalledProcessError, KeyboardInterrupt):
            if committed:
                print(f"Saved import branch: {branch}", file=sys.stderr)
                if not pushed:
                    print(f"Retry push: git push -u origin {branch}", file=sys.stderr)
                print(f"Check PR: gh pr view {branch}", file=sys.stderr)
                print(f"If no PR exists: gh pr create --base Main --head {branch} --fill", file=sys.stderr)
            raise
        finally:
            # Only discard our generated bank change, never unrelated files.
            # Keep committed imports (including failed pushes) available for retry.
            if not committed:
                run("git", "restore", "--source=HEAD", "--staged", "--worktree", "--", "data/fight_iq_bank.json")
            run("git", "switch", "Main")
            if not committed:
                run("git", "branch", "-d", branch)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Import stopped: {exc}\n")


if __name__ == "__main__":
    main()
