"""BR-2 explicit CI atomicity check (issue-8-BR-2/Acceptance-2).

This check is deliberately OUTSIDE the portable pytest suite: it requires a
Git checkout and runs only in CI, where the PR event supplies the base SHA.

# claim: issue-8-BR-2/Acceptance-2/migration_atomicity_ci
# claim text: Contract, affected fixtures/goldens, and validators land together.
# scenario: Scenario: Migration lands contract corpus and validators together
#   Given a reviewed migration changes published contract behavior
#   When the change set is presented for review in CI
#   Then the contract, affected fixtures and goldens, and validators are included together
#   And the changed set is computed from the PR event base SHA via git merge-base,
#       never from a developer-local branch name

Usage: python tests/migration_atomicity_ci.py <base-ref>
Exits 0 when every required path is in the merge-base diff; 1 otherwise.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
REPO_ROOT = TESTS.parent

REQUIRED: set[str] = {
    "design/cli-json-contract.md",
    "tests/manifest_validation.py",
    "tests/synthetic/migration/migration-v2-good.json",
    "tests/synthetic/migration/v2-target.json",
}
REQUIRED.update(
    path.relative_to(REPO_ROOT).as_posix()
    for path in sorted((TESTS / "synthetic" / "v2").glob("*.json"))
)


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def changed_paths(base_ref: str) -> set[str]:
    merge_base = _git("merge-base", base_ref, "HEAD").strip()
    return set(_git("diff", "--name-only", merge_base, "HEAD").splitlines())


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python tests/migration_atomicity_ci.py <base-ref>", file=sys.stderr)
        return 2
    changed = changed_paths(argv[1])
    missing = sorted(REQUIRED - changed)
    if missing:
        print("BR-2 atomicity violated; required paths missing from the change set:")
        for path in missing:
            print(f"  {path}")
        return 1
    print(f"BR-2 atomicity satisfied: all {len(REQUIRED)} required paths changed together.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
