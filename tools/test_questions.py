#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""The ma-atlassian config questions are the five of FR300 (Story 40.4 AC1 and AC2; Decision P5-12.6).

Three files have to agree about the same five keys, and each of them is read here from the file as it ships:

  record     `skills/bmod-ma-atlassian/bmod.toml` declares exactly the five, as a SET -- a sixth question fails
             as surely as a missing one -- each with `default = ""` and `scope = "team"`.
  required   `jira_project_key` and `planning_space` are the required pair, and only they: `bind.py`'s REQUIRED
             is read from the shipped script, and exactly those two prompts say "(required)" so the user reads
             the same rule the script enforces.
  user scope the module declares no `scope = "user"` question, so setup has nothing of this module to write to
             a personal answer layer (AC2). This is the whole of AC2 that can be checked without a project;
             the setup run on a fixture is `tools/test_bind.py`, whose scratch project is answered through
             `setup.py --module-answers` and where no personal answer file is created at all, by setup, by
             bind or by unbind.
  agreement  `bind.py` ANSWER_KEYS and `migrate_binding.js` ANSWER_KEYS / REQUIRED hold the same five and the
             same two. The three drifting apart is the failure this test exists for: the record would ask a
             question bind never reads, or bind would resolve a key nothing answers.

Usage: uv run --no-cache tools/test_questions.py [--mutants]
Exit: 0 green, 1 a check (or a mutant) failed.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

RECORD = Path("skills/bmod-ma-atlassian/bmod.toml")
BIND = Path("skills/ma-atlassian-bind/scripts/bind.py")
MIGRATE = Path("skills/ma-atlassian-bind/scripts/migrate_binding.js")

# FR300 / Decision P5-12.6, as the table of that decision states it: key -> (default, scope, required).
EXPECTED = {
    "jira_project_key": ("", "team", True),
    "planning_space": ("", "team", True),
    "planning_root_page": ("", "team", False),
    "tickets_space": ("", "team", False),
    "tickets_root_page": ("", "team", False),
}


def questions(root: Path) -> list[dict]:
    data = tomllib.loads((root / RECORD).read_text(encoding="utf-8"))
    return list(data.get("bmod", {}).get("config_questions", []))


def tuple_literal(text: str, name: str) -> list[str]:
    """The string members of a Python tuple or a JS array literal assigned to `name`, in order."""
    match = re.search(rf"^(?:const\s+)?{re.escape(name)}\s*=\s*(?:new Set\()?[\(\[](.*?)[\)\]]\)?;?\s*$",
                      text, re.S | re.M)
    if match is None:
        raise AssertionError(f"no {name} assignment found")
    # Any quoted member, not only `[a-z_]+`: a key spelled `jiraSite` or `jira_site2` must be SEEN by the
    # comparison, not skipped by the pattern and so silently tolerated.
    return re.findall(r"""['"]([^'"]+)['"]""", match.group(1))


def check_record(root: Path) -> list[str]:
    found = questions(root)
    keys = [q.get("key") for q in found]
    problems = []
    if len(keys) != len(set(keys)):
        problems.append(f"record: a question key is declared twice: {keys}")
    if set(keys) != set(EXPECTED):
        extra = sorted(set(keys) - set(EXPECTED))
        gone = sorted(set(EXPECTED) - set(keys))
        problems.append(f"record: {RECORD.as_posix()} declares {sorted(k for k in keys if k)}, not the five of FR300"
                        + (f"; added {extra}" if extra else "") + (f"; missing {gone}" if gone else ""))
    for q in found:
        key = q.get("key")
        if key not in EXPECTED:
            continue
        default, scope, required = EXPECTED[key]
        if q.get("default") != default:
            problems.append(f"record: {key} has default {q.get('default')!r}, not {default!r}")
        if q.get("scope") != scope:
            problems.append(f"record: {key} is {q.get('scope')!r}-scoped, not {scope!r}")
        says = "(required)" in str(q.get("prompt", ""))
        if says != required:
            problems.append(f"record: {key}'s prompt {'says' if says else 'does not say'} (required), "
                            f"but FR300 marks it {'required' if required else 'optional'}")
    return problems


def check_user_scope(root: Path) -> list[str]:
    user = [q.get("key") for q in questions(root) if q.get("scope") == "user"]
    return [f"user scope: the module still declares a user-scoped question ({user}); setup would write "
            f"_bmad/custom/config.user.toml on its behalf (AC2)"] if user else []


def check_agreement(root: Path) -> list[str]:
    problems = []
    bind = (root / BIND).read_text(encoding="utf-8")
    migrate = (root / MIGRATE).read_text(encoding="utf-8")
    expected_keys = sorted(EXPECTED)
    expected_required = sorted(k for k, v in EXPECTED.items() if v[2])
    for what, text, name, want in (
        ("bind.py ANSWER_KEYS", bind, "ANSWER_KEYS", expected_keys),
        ("bind.py REQUIRED", bind, "REQUIRED", expected_required),
        ("migrate_binding.js ANSWER_KEYS", migrate, "ANSWER_KEYS", expected_keys),
        ("migrate_binding.js REQUIRED", migrate, "REQUIRED", expected_required),
    ):
        try:
            got = sorted(tuple_literal(text, name))
        except AssertionError as error:
            problems.append(f"agreement: {what}: {error}")
            continue
        if got != want:
            problems.append(f"agreement: {what} is {got}, not {want}")
    return problems


CHECKS = {
    "record": check_record,
    "user scope": check_user_scope,
    "agreement": check_agreement,
}


def run(root: Path) -> list[str]:
    return [problem for check in CHECKS.values() for problem in check(root)]


# ------------------------------------------------------------------------------------------ mutants

# A key that is not one of the five, and not one of the four FR300 deleted either: naming a deleted key here
# would put it back into a file the AC4 fence of `tools/test_atlassian_reduction.py` scans.
SIXTH = '\n[[bmod.config_questions]]\nkey = "jira_board"\nprompt = "Jira board"\ndefault = ""\nscope = "team"\n'

MUTANTS = {
    # name: (check that must go red, file, edit)
    "a sixth question": ("record", RECORD, lambda t: t + SIXTH),
    "a question removed": ("record", RECORD, lambda t: t.split("\n[[bmod.config_questions]]\nkey = \"tickets_root_page\"")[0] + "\n"),
    "a scope flipped to user": ("user scope", RECORD, lambda t: t.replace(
        'key = "tickets_space"\nprompt = "Confluence space key of the tickets destination (empty: the planning space)"\ndefault = ""\nscope = "team"',
        'key = "tickets_space"\nprompt = "Confluence space key of the tickets destination (empty: the planning space)"\ndefault = ""\nscope = "user"')),
    "a non-empty default": ("record", RECORD, lambda t: t.replace(
        'key = "planning_space"\nprompt = "Confluence space key of the planning destination (required)"\ndefault = ""',
        'key = "planning_space"\nprompt = "Confluence space key of the planning destination (required)"\ndefault = "PLAN"')),
    "requiredness dropped from a prompt": ("record", RECORD, lambda t: t.replace(
        'prompt = "Default Jira project key (required)"', 'prompt = "Default Jira project key"')),
    "requiredness claimed by an optional prompt": ("record", RECORD, lambda t: t.replace(
        'prompt = "Root page of the planning destination (empty: a page named for the project)"',
        'prompt = "Root page of the planning destination (required)"')),
    "bind.py reads a sixth answer": ("agreement", BIND, lambda t: t.replace(
        'ANSWER_KEYS = (\n    "jira_project_key",', 'ANSWER_KEYS = (\n    "jira_board", "jira_project_key",')),
    "bind.py requires three": ("agreement", BIND, lambda t: t.replace(
        'REQUIRED = ("jira_project_key", "planning_space")',
        'REQUIRED = ("jira_project_key", "planning_space", "tickets_space")')),
    "migrate_binding.js requires a different pair": ("agreement", MIGRATE, lambda t: t.replace(
        "const REQUIRED = new Set(['jira_project_key', 'planning_space']);",
        "const REQUIRED = new Set(['jira_project_key', 'tickets_space']);")),
}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}


def copy_repo(dest: Path) -> Path:
    for path in sorted(REPO.rglob("*")):
        rel = path.relative_to(REPO)
        if set(rel.parts) & SKIP_DIRS or not path.is_file():
            continue
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest / rel)
    return dest


def run_mutants(log) -> int:
    failed = 0
    for name, (check, rel, fn) in MUTANTS.items():
        with tempfile.TemporaryDirectory(prefix="ma-questions-") as tmp:
            root = copy_repo(Path(tmp))
            assert not CHECKS[check](root), f"the clean copy already fails {check}"
            path = root / rel
            before = path.read_text(encoding="utf-8")
            after = fn(before)
            assert after != before, f"mutant {name} changed nothing"
            path.write_text(after, encoding="utf-8", newline="\n")
            problems = CHECKS[check](root)
        if problems:
            log(f"  + mutant {name}: red ({problems[0]})")
        else:
            failed += 1
            log(f"  x mutant {name}: the {check} check stayed GREEN")
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mutants", action="store_true", help="also require every source mutant to turn its check red")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731

    problems = run(REPO)
    for problem in problems:
        log(f"  x {problem}")
    if not problems:
        log(f"  + {len(CHECKS)} checks green: {', '.join(CHECKS)} ({len(EXPECTED)} questions, "
            f"{sum(1 for v in EXPECTED.values() if v[2])} required, 0 user-scoped)")
    failed_mutants = run_mutants(log) if args.mutants and not problems else 0
    if problems or failed_mutants:
        return 1
    log(f"\n  OK{f' ({len(MUTANTS)} mutants red)' if args.mutants else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
