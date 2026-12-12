#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""The re-pin to BMAD v7.2.0 holds (Story 40.6; Decision P5-13; FR280, FR281, FR290, FR303).

Checks, each a function of the repository root so a mutant can run it on a scratch copy:

  pin         `BMAD_CORE` in `.github/workflows/ci.yml` is the full v7.2.0 commit, written once.
  old-pin     No file (binaries skipped) under `.github/`, `tools/`, `skills/` or `references/` names the pre-GA pin, by any
              prefix of seven or more hex digits of its SHA. One exemption, by path: `OLD_PIN_EXEMPT` (a dated
              audit report: history, which records the pin it ran against).
  flat-paths  No workflow or tool reads the upstream tree by its pre-GA flat layout: `<tree>/skills/<skill>`
              for the skills and records this repository reads by name. The tree is grouped,
              `skills/<module>/<skill>/`, read through `tools/bmad_tree.py`. Installed skills stay flat
              (`.claude/skills/<skill>/`) and are not matched.
  slot-set    `bind-targets.toml` declares exactly the nine slots of Decision P5-13.2, as a set by skill, table
              and key: an added slot fails as surely as a removed one, a duplicate fails, the count is nine, no
              slot names a skill upstream removed, and no slot names `on_complete` on `bmad-facilitate`.
  texts       The `[vars]` and `[text]` sections of `bind-targets.toml` are byte-identical to `TEXT_SHA256`, the
              conditional texts Story 40.3 wrote. A rewrite of a bound text re-pins these two hashes in the same
              commit; drift fails here. (Before 40.3 the hashes pinned the pre-40.6 bytes, so that the re-pin
              could prove it moved only the slot blocks. What each slot's text must *say* is `tools/test_bind.py`
              `--case conditional`, which reads the texts as bind resolves them.)

`--mutants` applies each mutant to a scratch copy of the repository and requires the check named for it to
fail; the unmutated copy must pass first.

Usage: uv run --no-cache tools/test_pin.py [--repo DIR] [--mutants]
Exit: 0 every check passed (and every mutant red), 1 otherwise.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bmad_tree  # noqa: E402  (the names this repository reads the upstream tree by)

PIN = "c978bf8542c3f13f734dc70356266d40514c3a94"  # BMAD v7.2.0 (36.7 AC1)
# The pre-GA pin, assembled so this file does not name it in one piece.
OLD_PIN = "e734" + "d3ac3c0f4ea31cc2c2bbbe79e86e54f2cae6"
FENCED = (".github", "tools", "skills", "references")
OLD_PIN_EXEMPT = frozenset({"tools/reports/sweep-audit-2026-11-15.md"})
BINARY_SUFFIXES = frozenset({".pptx", ".docx", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".gz", ".whl"})

# Upstream skills and records a workflow or tool here reads by name (bmad_tree.HOME, never a second list), and the
# module folders of the grouped layout at v7.2.0.
NAMED = tuple(bmad_tree.HOME)
MODULES = ("core-tools", "method", "creative", "founder", "toolsmith")
_NAMES = "|".join(re.escape(n) for n in sorted(NAMED, key=len, reverse=True))
# A bare `skills/<name>/` also names this repository's own folders, and a record name is a legitimate owned
# folder in test_gate_checks.py: the bare pattern matches the upstream skills only.
_SKILLS = "|".join(re.escape(n) for n in sorted(NAMED, key=len, reverse=True) if not n.startswith("bmod-"))
FLAT = (
    ("a tree path in text", re.compile(r"(?:\$\{?BMAD_TREE\}?|\$\{?BMAD_V7_TREE\}?|\$\{\{\s*env\.BMAD_TREE\s*\}\}|<tree>|\{tree\}|/tree)/skills/(?:" + _NAMES + r")(?![\w-])")),
    ("a flat skills/<skill>/ path", re.compile(r"(?<![\w./$}>-])skills/(?:" + _SKILLS + r")/")),
    # any tree joined to "skills" outside bmad_tree.py: a one-step flat path, or the first half of a two-step one
    ("a tree joined to skills/", re.compile(r"\btree\w*\)?\s*/\s*[\"']skills[\"'](?!\s*/\s*[\"'](?:" + "|".join(MODULES) + r")[\"'])")),
    ("a tree joined to skills/ (os.path / joinpath)", re.compile(r"(?:join\(\s*[\w.]*tree\w*\s*,|tree\w*\)?\.joinpath\()\s*[\"']skills[\"']")),
    ("Path(\"skills\") / <skill>", re.compile(r"Path\(\s*[\"']skills[\"']\s*\)\s*/\s*[\"'](?:" + _NAMES + r")[\"']")),
)
FLAT_SCOPE = (".github", "tools")
FLAT_EXEMPT_DIRS = ("tools/reports/",)  # dated audit reports: history
# test_pin.py names the patterns it fences; bmad_tree.py is the one place that writes the grouped layout down.
SELF = frozenset({"tools/test_pin.py", "tools/bmad_tree.py"})

TARGETS = Path("skills") / "ma-atlassian-bind" / "references" / "bind-targets.toml"
SLOTS = frozenset({
    ("bmad-facilitate", "workflow", "external_handoffs"),
    ("bmad-facilitate", "workflow", "external_sources"),
    ("bmad-build", "workflow", "activation_steps_prepend"),
    ("bmad-build-auto", "workflow", "activation_steps_prepend"),
    ("bmad-code-review", "workflow", "activation_steps_prepend"),
    ("bmad-retrospective", "workflow", "activation_steps_prepend"),
    ("bmad-agent-po", "agent", "persistent_facts"),
    ("bmad-agent-po", "workflow", "board_after"),
    ("bmad-agent-po", "workflow", "store_after"),
})
REMOVED = frozenset({"bmad-prd", "bmad-architecture", "bmad-ux", "bmad-product-brief", "bmad-prfaq"})
# SHA-256 of the [vars] and [text] sections as Story 40.3 rewrote them: every text a conditional with two
# complete branches (Decisions P5-12.2, P5-12.3, P5-13.3). Before 40.3 these pinned the pre-40.6 bytes, so that
# the re-pin could prove it moved only the slot blocks; 40.3 is the story that was to move them, and did. What
# the pin is for is unchanged: a change to a bound text is a deliberate act with a story behind it, not a drift.
# Whoever rewrites a text re-pins these two hashes in the same commit (tools/test_pin.py prints the mismatch).
TEXT_SHA256 = {
    "vars": "3fc5224964aae79718c4acc49920b93c874d87eb814a5d31d4be28e9afcfc7f0",
    "text": "82eb9ee14b6adee9664f808f63a6e52c8e003eb0c3e86eb8fd7e7c1443542458",
}


def files(repo: Path, tops: tuple[str, ...]):
    for top in tops:
        base = repo / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file() and path.suffix.lower() not in BINARY_SUFFIXES and "__pycache__" not in path.parts:
                yield path, path.relative_to(repo).as_posix()


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


# ----------------------------------------------------------------------------- checks


def check_pin(repo: Path) -> list[str]:
    ci = read(repo / ".github" / "workflows" / "ci.yml")
    found = re.findall(r"^\s*BMAD_CORE:\s*(\S+)\s*$", ci, re.M)
    if found != [PIN]:
        return [f".github/workflows/ci.yml: BMAD_CORE is {found}, expected exactly [{PIN}] (BMAD v7.2.0)"]
    return []


def check_old_pin(repo: Path) -> list[str]:
    pattern = re.compile(r"(?<![0-9a-f])" + OLD_PIN[:7] + r"[0-9a-f]{0,33}(?![0-9a-f])", re.I)
    problems = []
    for path, rel in files(repo, FENCED):
        if rel in OLD_PIN_EXEMPT:
            continue
        for number, line in enumerate(read(path).splitlines(), 1):
            for match in pattern.finditer(line):
                if OLD_PIN.startswith(match.group(0).lower()):
                    problems.append(f"{rel}:{number}: names the pre-GA pin {match.group(0)}")
    return problems


def check_flat_paths(repo: Path) -> list[str]:
    problems = []
    for path, rel in files(repo, FLAT_SCOPE):
        if rel in SELF or rel.startswith(FLAT_EXEMPT_DIRS):
            continue
        for number, line in enumerate(read(path).splitlines(), 1):
            for what, pattern in FLAT:
                match = pattern.search(line)
                if match:
                    problems.append(f"{rel}:{number}: {what} (flat layout; read skills/<module>/<skill>/ through tools/bmad_tree.py): {line.strip()[:160]}")
    return problems


def check_slot_set(repo: Path) -> list[str]:
    try:
        data = tomllib.loads(read(repo / TARGETS))
    except (OSError, tomllib.TOMLDecodeError) as error:
        return [f"{TARGETS.as_posix()}: cannot be read as TOML ({error})"]
    entries = data.get("slot", [])
    if not isinstance(entries, list) or not all(isinstance(s, dict) for s in entries):
        return [f"{TARGETS.as_posix()}: `slot` is not an array of [[slot]] tables"]
    slots = [(s.get("skill"), s.get("table"), s.get("key")) for s in entries]
    problems = []
    if len(slots) != 9:
        problems.append(f"{TARGETS.as_posix()}: {len(slots)} slot(s), expected nine (Decision P5-13.2)")
    dupes = sorted({s for s in slots if slots.count(s) > 1})
    if dupes:
        problems.append(f"{TARGETS.as_posix()}: duplicated slot(s) {dupes}")
    got = set(slots)
    for extra in sorted(got - SLOTS):
        problems.append(f"{TARGETS.as_posix()}: slot {extra} is not one of the nine")
    for lost in sorted(SLOTS - got):
        problems.append(f"{TARGETS.as_posix()}: slot {lost} is missing")
    for skill, table, key in sorted(got):
        if skill in REMOVED:
            problems.append(f"{TARGETS.as_posix()}: slot on {skill}, which BMAD v7.2.0 removed")
        if skill == "bmad-facilitate" and key == "on_complete":
            problems.append(f"{TARGETS.as_posix()}: bmad-facilitate [{table}] on_complete is bound; it must stay unbound (P5-13.2)")
    if len({s[0] for s in slots}) != 6 and not problems:
        problems.append(f"{TARGETS.as_posix()}: {len({s[0] for s in slots})} skills, expected six")
    return problems


def sections(text: str) -> dict[str, str | None]:
    """The raw bytes of `[vars]` and `[text]`: the header line to the next table header or comment block."""
    out: dict[str, str | None] = {}
    for name in TEXT_SHA256:
        match = re.search(r"(?ms)^\[" + name + r"\]\n.*?(?=^\[|^# |\Z)", text)
        out[name] = match.group(0) if match else None
    return out


def check_texts(repo: Path) -> list[str]:
    problems = []
    for name, body in sections(read(repo / TARGETS)).items():
        if body is None:
            problems.append(f"{TARGETS.as_posix()}: no [{name}] section")
        elif hashlib.sha256(body.encode("utf-8")).hexdigest() != TEXT_SHA256[name]:
            problems.append(f"{TARGETS.as_posix()}: [{name}] differs from TEXT_SHA256, the conditional texts of Story 40.3; "
                            "re-pin the hash in the same commit that rewrites the text, and say so in the message")
    return problems


UPSTREAM_REPO = "github:bmad-code-org/BMAD-METHOD/skills"


def check_sources(repo: Path) -> list[str]:
    """Every `required_skills` source names the GROUP FOLDER the pinned tree keeps that skill in.

    Before v7.2.0 every upstream skill sat directly under `skills/`, so one repository-level source served
    all of them. At the pin they are grouped: `bmad` is in `core-tools`, `bmad-agent-po` and `bmad-build` are
    in `method` (Story 36.7 finding L2, 40.4 D7). A record that still says `.../skills` points the Skills CLI
    at a folder that holds the groups, not the skill, so the installer would fetch nothing. The folder is read
    from `bmad_tree.HOME`, never spelled here, so this check and the resolver cannot drift apart.
    """
    problems = []
    for record in sorted(repo.glob("skills/bmod-*/bmod.toml")):
        rel = record.relative_to(repo).as_posix()
        try:
            data = tomllib.loads(read(record))
        except (OSError, tomllib.TOMLDecodeError) as error:
            problems.append(f"{rel}: cannot be read as TOML ({error})")
            continue
        for entry in data.get("bmod", {}).get("required_skills", []) or []:
            if not isinstance(entry, dict):
                problems.append(f"{rel}: a required_skills entry is not a table")
                continue
            name, source = entry.get("skill"), entry.get("source")
            if not isinstance(name, str) or not isinstance(source, str):
                problems.append(f"{rel}: a required_skills entry has no skill name or no source")
                continue
            if not source.startswith(UPSTREAM_REPO):
                continue  # not an upstream skill: whoever owns that source owns its layout
            group = bmad_tree.HOME.get(name)
            if group is None:
                problems.append(f"{rel}: required skill {name!r} is not in bmad_tree.HOME, so this repository "
                                "cannot say where the pinned tree keeps it; add it there first")
            elif source != f"{UPSTREAM_REPO}/{group}":
                problems.append(f"{rel}: required skill {name!r} has source {source!r}; at the pin it lives in "
                                f"skills/{group}/, so the source must be {UPSTREAM_REPO}/{group!r}".replace("'", ""))
    return problems


CHECKS = {
    "pin": (check_pin, "BMAD_CORE is the v7.2.0 commit"),
    "old-pin": (check_old_pin, "no file under .github/, tools/, skills/, references/ names the pre-GA pin"),
    "flat-paths": (check_flat_paths, "no workflow or tool reads the upstream tree by the flat layout"),
    "slot-set": (check_slot_set, "bind-targets.toml is exactly the nine slots of P5-13.2; on_complete unbound"),
    "texts": (check_texts, "[vars] and [text] byte-identical to the conditional texts of Story 40.3"),
    "sources": (check_sources, "every required_skills source names the group folder the pin keeps that skill in"),
}


# ----------------------------------------------------------------------------- mutants


def _append(rel: str, line: str):
    def apply(copy: Path) -> None:
        path = copy / rel
        path.write_bytes(path.read_bytes() + line.encode("utf-8"))
    return apply


def _replace(rel: str, old: str, new: str):
    def apply(copy: Path) -> None:
        path = copy / rel
        text = read(path)
        assert text.count(old) == 1, f"mutant anchor occurs {text.count(old)} times in {rel}: {old!r}"
        path.write_bytes(text.replace(old, new).encode("utf-8"))
    return apply


ON_COMPLETE = '\n[[slot]]\nskill = "bmad-facilitate"\ntable = "workflow"\nkey = "on_complete"\nrole = "x"\nform = "string"\ntext = "publish_planning"\n'
PRD = '\n[[slot]]\nskill = "bmad-prd"\ntable = "workflow"\nkey = "external_handoffs"\nrole = "x"\nform = "list"\ntext = "publish_planning"\n'
DUP = '\n[[slot]]\nskill = "bmad-build"\ntable = "workflow"\nkey = "activation_steps_prepend"\nrole = "x"\nform = "list"\ntext = "read_ticket_page"\n'
T = TARGETS.as_posix()

# (name, mutation, the check that must fail)
REC = "skills/bmod-ma-atlassian/bmod.toml"

MUTANTS = (
    ("required_skills source back to the flat repository folder",
     _replace(REC, 'skill = "bmad-agent-po", source = "github:bmad-code-org/BMAD-METHOD/skills/method"',
              'skill = "bmad-agent-po", source = "github:bmad-code-org/BMAD-METHOD/skills"'), "sources"),
    ("bmad taken from the method folder",
     _replace(REC, 'skill = "bmad", version = "6.13.0", source = "github:bmad-code-org/BMAD-METHOD/skills/core-tools"',
              'skill = "bmad", version = "6.13.0", source = "github:bmad-code-org/BMAD-METHOD/skills/method"'), "sources"),
    ("a required skill this repository cannot place",
     _replace(REC, 'skill = "bmad-build", source', 'skill = "bmad-elsewhere", source'), "sources"),
    ("pin back to the pre-GA commit", _replace(".github/workflows/ci.yml", f"BMAD_CORE: {PIN}", f"BMAD_CORE: {OLD_PIN}"), "pin"),
    ("pin given as the tag", _replace(".github/workflows/ci.yml", f"BMAD_CORE: {PIN}", "BMAD_CORE: v7.2.0"), "pin"),
    ("old SHA re-inserted in the workflow", _append(".github/workflows/ci.yml", f"# {OLD_PIN}\n"), "old-pin"),
    ("old short SHA re-inserted in a tool", _append("tools/bmad_tree.py", f"# pinned at {OLD_PIN[:7]}\n"), "old-pin"),
    ("old SHA re-inserted in a skill reference", _append("skills/ma-atlassian-bind/references/confluence-verbs.md", f"\nAt `{OLD_PIN[:10]}`.\n"), "old-pin"),
    ("flat validate_manifests path in the workflow", _replace(".github/workflows/ci.yml", "$BMAD_TREE/skills/core-tools/bmad/scripts/validate_manifests.py", "$BMAD_TREE/skills/bmad/scripts/validate_manifests.py"), "flat-paths"),
    ("flat bmad-agent-po path in a tool", _append("tools/test_jira_starter.py", '\nFLAT = tree / "skills" / "bmad-agent-po"\n'), "flat-paths"),
    ("flat record path in a tool", _append("tools/test_bind.py", '\nFLAT = (self.tree / "skills" / record / "bmod.toml")\n'), "flat-paths"),
    ("two-step flat path in a tool", _append("tools/sweep.py", '\ntree_skills = self.tree / "skills"\nFLAT = tree_skills / name\n'), "flat-paths"),
    ("os.path.join flat path in a tool", _append("tools/sweep.py", '\nFLAT = os.path.join(args.tree, "skills", "bmad")\n'), "flat-paths"),
    ("flat path through env in the workflow", _append(".github/workflows/ci.yml", '      # ${{ env.BMAD_TREE }}/skills/bmad/scripts/setup.py\n'), "flat-paths"),
    ("old SHA re-inserted in a PowerShell script", _append("skills/self-signed-cert/scripts/generate-cert.ps1", f"\n# {OLD_PIN[:8]}\n"), "old-pin"),
    ("bind table not an array of tables", _replace(T, '[[slot]]\nskill = "bmad-facilitate"\ntable = "workflow"\nkey = "external_handoffs"', '[slot]\nskill = "bmad-facilitate"\ntable = "workflow"\nkey = "external_handoffs"'), "slot-set"),
    ("flat template path in a tool", _replace("tools/test_apply_block.py", 'Path("skills") / "method" / "bmad-project-context"', 'Path("skills") / "bmad-project-context"'), "flat-paths"),
    ("flat path in a fixture", _replace("tools/fixtures/coexistence-case-table.json", "from skills/method/bmad-project-context/references/template.md (lines", "from skills/bmad-project-context/references/template.md (lines"), "flat-paths"),
    ("on_complete bound on bmad-facilitate", _append(T, ON_COMPLETE), "slot-set"),
    ("a removed skill's slot added back", _append(T, PRD), "slot-set"),
    ("a slot duplicated", _append(T, DUP), "slot-set"),
    ("a slot removed", _replace(T, 'key = "store_after"', 'key = "board_after"'), "slot-set"),
    ("a slot moved to another key", _replace(T, 'key = "external_sources"', 'key = "external_inputs"'), "slot-set"),
    ("a text changed", _replace(T, "treating it as part of the ticket", "treating it as the ticket"), "texts"),
    ("a var changed", _replace(T, "Report each page link.", "Report the links."), "texts"),
)


def run_checks(repo: Path, names: list[str], log) -> list[str]:
    failed = []
    for name in names:
        fn, label = CHECKS[name]
        problems = fn(repo)
        if problems:
            failed.append(name)
            log(f"  x {name}: {label}")
            for problem in problems[:20]:
                log(f"      {problem}")
        else:
            log(f"  + {name}: {label}")
    return failed


def scratch_copy(repo: Path, work: Path) -> Path:
    copy = Path(tempfile.mkdtemp(prefix="pin-", dir=work))
    for top in FENCED:
        if (repo / top).is_dir():
            shutil.copytree(repo / top, copy / top, ignore=shutil.ignore_patterns("__pycache__", "*.pptx", "node_modules"))
    return copy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=HERE.parent, help="repository root (default: this repository)")
    parser.add_argument("--mutants", action="store_true", help="also require every mutant to turn its check red")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731
    repo = args.repo.resolve()
    log("\n  BMAD v7.2.0 re-pin (Story 40.6)\n")
    failed = run_checks(repo, list(CHECKS), log)
    green: list[str] = []
    if args.mutants:
        log("\n  mutants (each must turn its check red):")
        work = Path(tempfile.mkdtemp(prefix="test-pin-"))
        try:
            for name, mutate, check in MUTANTS:
                copy = scratch_copy(repo, work)
                if run_checks(copy, [check], lambda s: None):
                    green.append(name)
                    log(f"  x mutant {name}: {check} red before the mutation (the copy is not clean)")
                    continue
                try:
                    mutate(copy)
                except AssertionError as error:
                    green.append(name)
                    log(f"  x mutant {name}: {error}")
                    continue
                sink: list[str] = []
                if run_checks(copy, [check], sink.append):
                    log(f"  ok mutant {name}: {check} red ({sink[1].strip()[:160] if len(sink) > 1 else ''})")
                else:
                    green.append(name)
                    log(f"  x mutant {name}: {check} stayed green")
                shutil.rmtree(copy, ignore_errors=True)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    log(f"\n  {len(CHECKS) - len(failed)} of {len(CHECKS)} checks passed"
        + (f"; {len(MUTANTS) - len(green)} of {len(MUTANTS)} mutants red" if args.mutants else "") + "\n")
    return 1 if failed or green else 0


if __name__ == "__main__":
    sys.exit(main())
