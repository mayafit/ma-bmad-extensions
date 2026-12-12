#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""The Confluence engine stays gone, and the four deleted answers stay deleted (Stories 40.2 and 40.4; FR290,
FR300; Decisions P5-12.1, P5-12.5, P5-12.6).

Five checks over the files as they ship, each with source mutants under `--mutants`:

  references   no file of the repository names one of the three deleted engine scripts (AC1, AC7). The scan
               reads raw text, comments included: a comment naming a deleted script is a stale reference too.
               The one exemption, by path, is this file, which has to name them to ban them.
  client       no file of the ma-atlassian module (`skills/bmod-ma-atlassian/`, `skills/ma-atlassian-*/`) holds a
               REST endpoint, a credential variable, a bearer header or a curl call (AC3, AC4). Raw text again: an
               absence check cannot be fooled by a comment, only made stricter by one.
  page rules   the page rules the deleted page tree held are stated as instructions, in the plan skill's workflow
               and in the `publish_engine` text bind writes (AC5).
  re-publish   the statement that a re-publish updates every document page is where a user reads it (AC6).
  answers      no file under `skills/` or `tools/` names `jira_site`, `jira_mcp_server`, `confluence_site` or
               `confluence_mcp_server`, the four answers Story 40.4 deleted (40.4 AC4; Decision P5-12.6). Raw
               text again, comments included: a comment that still tells a reader to answer `confluence_site`
               is the defect this check is for. The exemptions are five FILES, each named below with the
               reason it must say the word -- never a directory, because "skip the migration folder" would
               hide a real leak in the migration folder (40.4 D2). The other fences of this repository that
               govern these keys read `tools/retired_answers.py` instead of spelling them, which is what keeps
               the list at the migration, its script, its test, that declaration, and this file. The
               installer half of the fence lives in
               `ma-agents` (`test/atlassian-removed-answers.test.js`): the key names span two repositories
               and so does the fence.

The two presence checks read the instruction text itself, never a comment: `publish_engine` is read as a TOML
VALUE (bind-targets.toml's own header comment names it), and the workflow and verb record are Markdown with any
HTML comment blanked first. Twice in this project a fence matched its own explanatory comment and passed a file
it should have failed (Stories 39.2 and 39.3); the `comment-only` mutant below is the proof this one does not.

Usage: uv run --no-cache tools/test_atlassian_reduction.py [--mutants]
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
THIS = Path("tools") / Path(__file__).name

# Split so this file's own constants are not the only thing standing between the fence and a false pass:
# the exemption below is by path, and the mutants prove the scan still finds the names elsewhere.
DELETED = tuple(f"confluence_{name}.cjs" for name in ("publish", "page_tree", "collision_check"))

CLIENT_TOKENS = {
    "a REST endpoint": re.compile(r"rest/api/"),
    "a Confluence credential variable": re.compile(r"CONFLUENCE_PERSONAL_TOKEN"),
    "a Jira credential variable": re.compile(r"JIRA_PERSONAL_TOKEN"),
    "a bearer header": re.compile(r"Authorization:\s*Bearer", re.IGNORECASE),
    "a curl call": re.compile(r"\bcurl\s"),
}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retired_answers  # noqa: E402  (tools/retired_answers.py: what the product removed, declared once)

# ---- the answers check (Story 40.4 AC4) -------------------------------------------------------------------
# The four answers FR300 / Decision P5-12.6 deleted. A word boundary on each side, so a longer key that merely
# contains one (there is none today) would not be mistaken for it, and `jira_sites` would not pass either.
REMOVED_ANSWERS = retired_answers.RETIRED_ANSWERS
ANSWER_SCAN = (Path("skills"), Path("tools"))
# Exempt by PATH, with the reason. Each of these has to be able to say the key; nothing else does.
ANSWER_EXEMPT = {
    Path("skills/bmod-ma-atlassian/migration-2.toml"):
        "the migration that removes the four answers: it names each one it removes",
    Path("skills/ma-atlassian-bind/scripts/migrate_answers.py"):
        "that migration's script: it deletes the four by key",
    Path("tools/test_migrate_answers.py"):
        "that migration's test: its Epic 38 fixtures hold the four answers the migration must remove",
    Path("tools/retired_answers.py"):
        "the one declaration of what the product removed, which tools/sweep.py and tools/test_jira_starter.py "
        "import so that no other fence of this repository has to spell the keys",
    THIS:
        "this file, which names them to ban them",
}


def check_answers(root: Path) -> list[str]:
    found = []
    pattern = re.compile(r"\b(" + "|".join(re.escape(k) for k in REMOVED_ANSWERS) + r")\b")
    for top in ANSWER_SCAN:
        for path in files(root / top):
            rel = path.relative_to(root)
            if rel in ANSWER_EXEMPT:
                continue
            text = text_of(path)
            if text is None:
                continue
            for n in lines_with(text, pattern):
                found.append(f"answers: {rel.as_posix()}:{n} names an answer FR300 deleted")
    return found


PLAN = Path("skills/ma-atlassian-confluence-plan/workflow.md")
TARGETS = Path("skills/ma-atlassian-bind/references/bind-targets.toml")
VERBS = Path("skills/ma-atlassian-bind/references/confluence-verbs.md")

# Each page rule, as the phrase that states it. A phrase, not a sentence: rewording the prose around it is free,
# dropping the rule is not.
PLAN_RULES = {
    "hidden paths left out": "hidden path",
    "non-Markdown left out": "not Markdown",
    "unclassified left out": "neither a ticket nor a planning document",
    "ticket-tree folders": "`initiative-*`, `epic-*`, `tickets` and `backlog`",
    "one page per file": "One page per Markdown file",
    "folder pages have no body": "no body",
    "tickets/ is not a page": "`tickets/` folder is not a page",
    "file named after its folder": "named after its own folder",
    "planning-run titles": "ux-checkout - DESIGN",
    "parents first": "Parent pages come before their children",
    "same-page collision": "same page",
    "in-destination collision": "in destination",
    "cross-destination collision": "cross destination",
    "foreign collision": "foreign",
}
ENGINE_RULES = {
    "names the plan skill": "ma-atlassian-confluence-plan",
    "one page per file": "one page per Markdown file",
    "folder pages have no body": "no body",
    "file named after its folder": "named after its own folder",
    "tickets/ is not a page": "tickets/ folders are not pages",
    "planning-run titles": "ux-checkout - DESIGN",
    "left out": "left out",
    "parents first": "parent pages before their children",
    "collisions stop a publish": "publish nothing when one exists",
    "foreign check": "outside the destination's root page",
}
REPUBLISH = {
    "publish_engine": "updates every document page",
    PLAN.as_posix(): "rewrites every document page",
    VERBS.as_posix(): "updates every document page",
}


def files(root: Path):
    for path in sorted(root.rglob("*")):
        if path.is_file() and not (set(path.relative_to(root).parts) & SKIP_DIRS):
            yield path


def text_of(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def markdown_text(path: Path) -> str:
    """The Markdown an agent reads: HTML comments blanked, every other byte kept."""
    return re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)


def lines_with(text: str, pattern: re.Pattern) -> list[int]:
    return [n for n, line in enumerate(text.splitlines(), 1) if pattern.search(line)]


def check_references(root: Path) -> list[str]:
    found = []
    pattern = re.compile("|".join(re.escape(name) for name in DELETED))
    for path in files(root):
        rel = path.relative_to(root)
        if rel == THIS:
            continue
        text = text_of(path)
        if text is None:
            continue
        for n in lines_with(text, pattern):
            found.append(f"references: {rel.as_posix()}:{n} names a deleted engine script")
    return found


def module_files(root: Path):
    for path in files(root / "skills"):
        top = path.relative_to(root / "skills").parts[0]
        if top == "bmod-ma-atlassian" or top.startswith("ma-atlassian-"):
            yield path


def check_client(root: Path) -> list[str]:
    found = []
    for path in module_files(root):
        text = text_of(path)
        if text is None:
            continue
        rel = path.relative_to(root).as_posix()
        for what, pattern in CLIENT_TOKENS.items():
            for n in lines_with(text, pattern):
                found.append(f"client: {rel}:{n} holds {what}")
    return found


def publish_engine(root: Path) -> str:
    """The VALUE bind writes, read through TOML: a comment in the file can never satisfy a check on it."""
    data = tomllib.loads((root / TARGETS).read_text(encoding="utf-8"))
    return data.get("vars", {}).get("publish_engine", "")


def check_page_rules(root: Path) -> list[str]:
    found = []
    plan = markdown_text(root / PLAN)
    for rule, phrase in PLAN_RULES.items():
        if phrase not in plan:
            found.append(f"page rules: {PLAN.as_posix()} does not state the rule '{rule}' ({phrase!r})")
    engine = publish_engine(root)
    for rule, phrase in ENGINE_RULES.items():
        if phrase not in engine:
            found.append(f"page rules: [vars] publish_engine does not state the rule '{rule}' ({phrase!r})")
    data = tomllib.loads((root / TARGETS).read_text(encoding="utf-8"))
    if "publish_command" in data.get("vars", {}):
        found.append("page rules: [vars] still defines publish_command, the command of the deleted engine")
    return found


def check_republish(root: Path) -> list[str]:
    found = []
    for where, phrase in REPUBLISH.items():
        text = publish_engine(root) if where == "publish_engine" else markdown_text(root / where)
        if phrase not in text:
            found.append(f"re-publish: {where} does not say that a re-publish {phrase}")
    return found


CHECKS = {
    "references": check_references,
    "client": check_client,
    "page rules": check_page_rules,
    "re-publish": check_republish,
    "answers": check_answers,
}


def run(root: Path) -> list[str]:
    return [problem for check in CHECKS.values() for problem in check(root)]


# ------------------------------------------------------------------------------------------ mutants


def edit(root: Path, rel: Path, fn) -> None:
    path = root / rel
    path.write_text(fn(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")


def set_engine(text: str, fn) -> str:
    """Rewrite the publish_engine VALUE in place, leaving every other byte of the file alone."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("publish_engine = "):
            value = tomllib.loads(line)["publish_engine"]
            lines[i] = "publish_engine = " + _toml_string(fn(value)) + "\n"
            return "".join(lines)
    raise AssertionError("no publish_engine line")


def _toml_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _comment_only(text: str) -> str:
    """Move the re-publish sentence out of the value and into a comment: the check must go red."""
    sentence = "A re-publish updates every document page it finds"
    out = set_engine(text, lambda v: v.replace(sentence, "A re-publish writes pages again"))
    return out.replace("[vars]\n", f"[vars]\n# {sentence}, as the value used to say.\n", 1)


MUTANTS = {
    # name: (check that must go red, file, edit)
    "reference in bind-targets": ("references", TARGETS, lambda t: t + f"\n# run {DELETED[0]}\n"),
    "reference in a tool": ("references", Path("tools/install_test.py"), lambda t: t + f"\n# {DELETED[1]}\n"),
    "reference in README": ("references", Path("README.md"), lambda t: t + f"\n{DELETED[2]}\n"),
    "endpoint in verb record": ("client", VERBS, lambda t: t + "\nGET <site>/rest/api/content\n"),
    "confluence token": ("client", VERBS, lambda t: t + "\nexport CONFLUENCE_PERSONAL_TOKEN=x\n"),
    "jira token in a member": ("client", PLAN, lambda t: t + "\nset JIRA_PERSONAL_TOKEN first\n"),
    "bearer header": ("client", Path("skills/ma-atlassian-confluence-record-root-page/workflow.md"),
                      lambda t: t + "\nAuthorization: Bearer <PAT>\n"),
    "curl call": ("client", PLAN, lambda t: t + "\nRun curl -s https://wiki.example.com\n"),
    "plan drops tickets/ rule": ("page rules", PLAN,
                                 lambda t: t.replace("`tickets/` folder is not a page", "tickets folders are pages")),
    "engine drops folder-page rule": ("page rules", TARGETS,
                                      lambda t: set_engine(t, lambda v: v.replace("named after its own folder", "named oddly"))),
    "publish_command restored": ("page rules", TARGETS,
                                 lambda t: t.replace("[vars]\n", '[vars]\npublish_command = "x"\n', 1)),
    "engine drops re-publish": ("re-publish", TARGETS,
                                lambda t: set_engine(t, lambda v: v.replace("updates every document page", "may update pages"))),
    "comment-only": ("re-publish", TARGETS, _comment_only),
    "plan drops re-publish": ("re-publish", PLAN, lambda t: t.replace("rewrites every document page", "may rewrite pages")),
    "removed answer back in the record": ("answers", Path("skills/bmod-ma-atlassian/bmod.toml"),
                                          lambda t: t + '\n[[bmod.config_questions]]\nkey = "confluence_site"\n'),
    "removed answer back in bind.py": ("answers", Path("skills/ma-atlassian-bind/scripts/bind.py"),
                                       lambda t: t.replace('    "jira_project_key",', '    "jira_site", "jira_project_key",')),
    "removed answer in a comment of migration-1": ("answers", Path("skills/bmod-ma-atlassian/migration-1.toml"),
                                                   lambda t: t + "\n# ask the user for confluence_site\n"),
    "removed answer in a tool": ("answers", Path("tools/test_bind.py"), lambda t: t + '\n# jira_mcp_server\n'),
    "removed answer spelled in a fence instead of imported": ("answers", Path("tools/sweep.py"),
                                                              lambda t: t + '\nRETIRED = {"confluence_site"}\n'),
}


def copy_repo(dest: Path) -> Path:
    for path in files(REPO):
        rel = path.relative_to(REPO)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return dest


def run_mutants(log) -> int:
    failed = 0
    for name, (check, rel, fn) in MUTANTS.items():
        with tempfile.TemporaryDirectory(prefix="atlassian-reduction-") as tmp:
            root = copy_repo(Path(tmp))
            assert not CHECKS[check](root), f"the clean copy already fails {check}"
            edit(root, rel, fn)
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
        log(f"  + {len(CHECKS)} checks green: {', '.join(CHECKS)}")
    failed_mutants = run_mutants(log) if args.mutants and not problems else 0
    if problems or failed_mutants:
        return 1
    log(f"\n  OK{f' ({len(MUTANTS)} mutants red)' if args.mutants else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
