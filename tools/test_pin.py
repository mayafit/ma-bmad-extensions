#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""The re-pin to BMAD v7.3.0 holds (Stories 40.6, 40.8 and 41.1; Decisions P5-13, P5-14, P5-15; FR280, FR281, FR290,
FR302, FR303).

Checks, each a function of the repository root so a mutant can run it on a scratch copy:

  pin         `BMAD_CORE` in `.github/workflows/ci.yml` is the full v7.3.0 commit, written once.
  old-pin     No file (binaries skipped) under `.github/`, `tools/`, `skills/` or `references/` names a
              SUPERSEDED pin, by any prefix of seven or more hex digits of its SHA. `OLD_PINS` holds every one
              of them — the pre-GA pin of Story 40.6 and the v7.2.0 pin this story replaced — because a fence
              re-aimed at the newest superseded pin stops guarding the older one, and nothing else in the
              repository would notice (Story 40.8 AC2). This check has no self-exemption, which is why no SHA
              is spelled in prose anywhere in this file; `OLD_PINS` assembles each in pieces. Exemptions are
              named one path at a time, per pin, in `OLD_PIN_EXEMPT`, and an exemption whose path has gone or
              whose pin is not fenced is itself a failure. The scope includes `README.md` at the repository
              root (`FENCED_FILES`), which is where the pin is written for readers.
  core-version
              The tree passed as `--tree` carries `bmod-core-tools` at `REQUIRED_BMAD`. This is what keeps
              `REQUIRED_BMAD` from being a number somebody typed: CI passes the checkout it already fetches at
              `BMAD_CORE`, so a re-pin that moves the pin and forgets the records fails here. Without `--tree`
              it is reported NOT RUN and the run fails; it is never quietly green.
  record-version
              The `bmad` entry of `required_skills` in all four `skills/bmod-*/bmod.toml` carries the same
              version, and that version is `REQUIRED_BMAD` — the `[bmod] version` of `bmod-core-tools` in the
              tree at `PIN` (Decision P5-15.1). This is the number `setup.py` compares an installed core
              against, so records ahead of the pin turn every module `outdated` and records behind it
              understate the pin: both move in one commit (P5-15.5). It is NOT the records' own `[bmod]
              version`, the shared NFR86 line, which this check never reads.
  flat-paths  No workflow or tool reads the upstream tree by its pre-GA flat layout: `<tree>/skills/<skill>`
              for the skills and records this repository reads by name. The tree is grouped,
              `skills/<module>/<skill>/`, read through `tools/bmad_tree.py`. Installed skills stay flat
              (`.claude/skills/<skill>/`) and are not matched.
  slot-set    `bind-targets.toml` declares exactly the ten slots of Decision P5-13.2 as Story 41.1 extended it, as a set by skill, table
              and key: an added slot fails as surely as a removed one, a duplicate fails, the count is ten, no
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

PIN = "8ab4695d53138a554fb473030fd11cfb47c6dafc"  # BMAD v7.3.0 (Story 41.1; `git ls-remote --tags` v7.3.0^{})
# The version of `bmod-core-tools` in the tree at PIN: the number all four records declare for `bmad`
# (Decision P5-15.1). It moves with PIN, in the same commit as PIN (P5-15.3(b), P5-15.5).
REQUIRED_BMAD = "7.3.0"
# The four module records, by path: a count alone would not notice a renamed or a nested record.
RECORDS = frozenset(f"skills/bmod-ma-{code}/bmod.toml" for code in ("atlassian", "knowledge", "ops", "standards"))
# Every superseded pin, each assembled so this file does not name it in one piece. A pin joins this tuple when
# it is replaced and never leaves it: re-aiming the fence at the newest one only would silently stop guarding
# the older, which is exactly the regression this fence exists to catch (Story 40.8 AC2).
OLD_PINS = (
    "e734" + "d3ac3c0f4ea31cc2c2bbbe79e86e54f2cae6",  # pre-GA (fenced by Story 40.6)
    "c978" + "bf8542c3f13f734dc70356266d40514c3a94",  # BMAD v7.2.0 (superseded by Story 40.8)
    "5b91" + "38e610fb5f9d16e302b4be3f5f031f440864",  # BMAD v7.2.1 (superseded by Story 41.1)
)
FENCED = (".github", "tools", "skills", "references")
# Files at the repository root the fence also reads. The README names the pin, so leaving it outside the fence
# would let a superseded SHA sit in the one file Story 40.8 AC9 is about, with CI green.
FENCED_FILES = ("README.md",)
# By path, per pin, each with its reason. Never a directory. The v7.2.0 pin has NO exemption: the two dated
# provenance rows of Story 40.7 that named it now name the tag alone (`BMAD v7.2.0`), which dates the
# measurement just as well without leaving a superseded SHA in the tree.
OLD_PIN_EXEMPT: dict[str, frozenset[str]] = {
    # A dated audit report: history, which records the pin it ran against.
    OLD_PINS[0]: frozenset({"tools/reports/sweep-audit-2026-11-15.md"}),
}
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
    # Amelia, the v7.3.0 developer agent. `agent`, not `workflow`: she declares
    # activation_steps_prepend under [agent], as bmad-agent-po does (Story 41.1).
    ("bmad-agent-dev", "agent", "activation_steps_prepend"),
    # Deprecated upstream at v7.3.0 but still shipped, so still bound. These two
    # leave the set when upstream retires the shims.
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


def files(repo: Path, tops: tuple[str, ...], also: tuple[str, ...] = ()):
    for top in tops:
        base = repo / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file() and path.suffix.lower() not in BINARY_SUFFIXES and "__pycache__" not in path.parts:
                yield path, path.relative_to(repo).as_posix()
    for name in also:
        path = repo / name
        if path.is_file():
            yield path, name


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


# ----------------------------------------------------------------------------- checks


def check_pin(repo: Path) -> list[str]:
    ci = read(repo / ".github" / "workflows" / "ci.yml")
    found = re.findall(r"^\s*BMAD_CORE:\s*(\S+)\s*$", ci, re.M)
    if found != [PIN]:
        return [f".github/workflows/ci.yml: BMAD_CORE is {found}, expected exactly [{PIN}] (BMAD v7.3.0)"]
    return []


def check_old_pin(repo: Path) -> list[str]:
    patterns = [(old, re.compile(r"(?<![0-9a-f])" + old[:7] + r"[0-9a-f]{0,33}(?![0-9a-f])", re.I)) for old in OLD_PINS]
    problems = []
    # An exemption that names a pin this file no longer fences, or a path that no longer exists, is a hole that
    # nothing else would report: say so rather than carry it.
    for old, exempt in OLD_PIN_EXEMPT.items():
        if old not in OLD_PINS:
            problems.append(f"OLD_PIN_EXEMPT names a pin that is not in OLD_PINS ({old[:8]}...)")
        for rel in sorted(exempt):
            if not (repo / rel).is_file():
                problems.append(f"OLD_PIN_EXEMPT exempts {rel}, which does not exist; drop the exemption")
    for path, rel in files(repo, FENCED, FENCED_FILES):
        lines = None
        for old, pattern in patterns:
            if rel in OLD_PIN_EXEMPT.get(old, frozenset()):
                continue
            if lines is None:
                lines = read(path).splitlines()
            for number, line in enumerate(lines, 1):
                for match in pattern.finditer(line):
                    if old.startswith(match.group(0).lower()):
                        problems.append(f"{rel}:{number}: names the superseded pin {match.group(0)}")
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
    if len(slots) != 10:
        problems.append(f"{TARGETS.as_posix()}: {len(slots)} slot(s), expected ten (Decision P5-13.2, extended by Story 41.1)")
    dupes = sorted({s for s in slots if slots.count(s) > 1})
    if dupes:
        problems.append(f"{TARGETS.as_posix()}: duplicated slot(s) {dupes}")
    got = set(slots)
    for extra in sorted(got - SLOTS):
        problems.append(f"{TARGETS.as_posix()}: slot {extra} is not one of the ten")
    for lost in sorted(SLOTS - got):
        problems.append(f"{TARGETS.as_posix()}: slot {lost} is missing")
    for skill, table, key in sorted(got):
        if skill in REMOVED:
            problems.append(f"{TARGETS.as_posix()}: slot on {skill}, which BMAD v7.2.0 removed")
        if skill == "bmad-facilitate" and key == "on_complete":
            problems.append(f"{TARGETS.as_posix()}: bmad-facilitate [{table}] on_complete is bound; it must stay unbound (P5-13.2)")
    if len({s[0] for s in slots}) != 7 and not problems:
        problems.append(f"{TARGETS.as_posix()}: {len({s[0] for s in slots})} skills, expected seven")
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


def check_record_version(repo: Path) -> list[str]:
    """All four records declare the same `bmad` required version, and it is the pinned core module's version.

    Identity alone is not enough: four records that agree on a superseded number still understate the pin, so
    the check names `REQUIRED_BMAD` and that constant moves with `PIN`. The records' own `[bmod] version` (the
    shared NFR86 line, bumped at the tag cut) is a different field and is deliberately not read here.
    """
    problems = []
    records = sorted(repo.glob("skills/bmod-*/bmod.toml"))
    found = {r.relative_to(repo).as_posix() for r in records}
    for missing in sorted(RECORDS - found):
        problems.append(f"{missing}: missing; the four module records are named here, not counted")
    for extra in sorted(found - RECORDS):
        problems.append(f"{extra}: a module record this check does not know; add it to RECORDS with its story")
    seen: dict[str, list[str]] = {}
    for record in records:
        rel = record.relative_to(repo).as_posix()
        try:
            data = tomllib.loads(read(record))
        except (OSError, tomllib.TOMLDecodeError) as error:
            problems.append(f"{rel}: cannot be read as TOML ({error})")
            continue
        bmod = data.get("bmod")
        if not isinstance(bmod, dict):
            problems.append(f"{rel}: has no [bmod] table")
            continue
        declared = bmod.get("required_skills", []) or []
        if not isinstance(declared, list):
            problems.append(f"{rel}: `required_skills` is not a list")
            continue
        entries = [e for e in declared if isinstance(e, dict) and e.get("skill") == "bmad"]
        if len(entries) != 1:
            problems.append(f"{rel}: {len(entries)} required_skills entry for `bmad`, expected exactly one "
                            "(FR302: every module declares the bmad required skill)")
            continue
        version = entries[0].get("version")
        if not isinstance(version, str):
            problems.append(f"{rel}: the `bmad` required_skills entry declares no version; it must declare "
                            f"{REQUIRED_BMAD!r}, the pinned core module's version (Decision P5-15.1)")
            continue
        seen.setdefault(version, []).append(rel)
    if len(seen) > 1:
        drift = "; ".join(f"{v}: {', '.join(rs)}" for v, rs in sorted(seen.items()))
        problems.append(f"the four records declare different `bmad` versions ({drift}); they move together "
                        "(Decision P5-15.5)")
    for version, rels in sorted(seen.items()):
        if version != REQUIRED_BMAD:
            problems.append(f"{', '.join(rels)}: `bmad` required version is {version!r}, expected {REQUIRED_BMAD!r} "
                            f"— the [bmod] version of bmod-core-tools in the tree at BMAD_CORE {PIN[:8]}. "
                            "A re-pin moves all four records in the same commit (Decisions P5-15.1, P5-15.3(b), P5-15.5)")
    return problems


def check_core_version(repo: Path, tree: Path | None = None) -> list[str]:
    """`REQUIRED_BMAD` really is `bmod-core-tools`' version in the tree at `PIN`.

    Without this, `REQUIRED_BMAD` is a number somebody typed, and the next re-pin could move `PIN` and leave
    all four records behind with every check green — the standing cost of Decision P5-15.3(b). CI passes the
    checkout it already fetches at `BMAD_CORE`, so the re-pin that forgets the records fails here.
    """
    if tree is None:
        return []
    record = tree / "skills"  # replaced below; named here so the error message can mention the tree
    try:
        record = bmad_tree.skill_dir(tree, "bmod-core-tools") / "bmod.toml"
        data = tomllib.loads(read(record))
    except (OSError, tomllib.TOMLDecodeError, bmad_tree.LayoutError) as error:
        return [f"{tree}: cannot read bmod-core-tools' record ({error})"]
    version = (data.get("bmod") or {}).get("version") if isinstance(data.get("bmod"), dict) else None
    if not isinstance(version, str):
        return [f"{record}: [bmod] version is {version!r}, not a version string"]
    if version != REQUIRED_BMAD:
        return [f"the pinned tree's bmod-core-tools is {version}, but REQUIRED_BMAD is {REQUIRED_BMAD}. "
                "The number the four records declare IS the pinned core module's version (Decision P5-15.1): "
                "move REQUIRED_BMAD and all four records in the same commit as BMAD_CORE (P5-15.5)."]
    return []


CHECKS = {
    "pin": (check_pin, "BMAD_CORE is the v7.3.0 commit"),
    "old-pin": (check_old_pin, "no file under .github/, tools/, skills/, references/ names a superseded pin"),
    "flat-paths": (check_flat_paths, "no workflow or tool reads the upstream tree by the flat layout"),
    "slot-set": (check_slot_set, "bind-targets.toml is exactly the ten slots of P5-13.2 + 41.1; on_complete unbound"),
    "texts": (check_texts, "[vars] and [text] byte-identical to the conditional texts of Story 40.3"),
    "sources": (check_sources, "every required_skills source names the group folder the pin keeps that skill in"),
    "record-version": (check_record_version, f"all four records declare bmad {REQUIRED_BMAD}, the pinned core module's version"),
    "core-version": (check_core_version, f"the tree at BMAD_CORE really carries bmod-core-tools {REQUIRED_BMAD} (needs --tree)"),
}
TREE_AWARE = frozenset({"core-version"})


# ----------------------------------------------------------------------------- mutants


def _append(rel: str, line: str):
    def apply(copy: Path) -> None:
        path = copy / rel
        path.write_bytes(path.read_bytes() + line.encode("utf-8"))
    return apply


def _delete(rel: str):
    def apply(copy: Path) -> None:
        (copy / rel).unlink()
    return apply


def _replace(rel: str, old: str, new: str):
    def apply(copy: Path) -> None:
        path = copy / rel
        text = read(path)
        assert text.count(old) == 1, f"mutant anchor occurs {text.count(old)} times in {rel}: {old!r}"
        path.write_bytes(text.replace(old, new).encode("utf-8"))
    return apply


def _all_records(old: str, new: str):
    """Move the `bmad` required version in every record at once: identity holds, the number is still wrong."""
    def apply(copy: Path) -> None:
        for path in sorted(copy.glob("skills/bmod-*/bmod.toml")):
            text = read(path)
            anchor = f'skill = "bmad", version = "{old}"'
            assert text.count(anchor) == 1, f"mutant anchor occurs {text.count(anchor)} times in {path.name}"
            path.write_bytes(text.replace(anchor, f'skill = "bmad", version = "{new}"').encode("utf-8"))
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
     _replace(REC, f'skill = "bmad", version = "{REQUIRED_BMAD}", source = "github:bmad-code-org/BMAD-METHOD/skills/core-tools"',
              f'skill = "bmad", version = "{REQUIRED_BMAD}", source = "github:bmad-code-org/BMAD-METHOD/skills/method"'), "sources"),
    ("a required skill this repository cannot place",
     _replace(REC, 'skill = "bmad-agent-dev", source', 'skill = "bmad-elsewhere", source'), "sources"),
    ("pin back to the pre-GA commit", _replace(".github/workflows/ci.yml", f"BMAD_CORE: {PIN}", f"BMAD_CORE: {OLD_PINS[0]}"), "pin"),
    ("pin back to the v7.2.0 commit", _replace(".github/workflows/ci.yml", f"BMAD_CORE: {PIN}", f"BMAD_CORE: {OLD_PINS[1]}"), "pin"),
    ("pin back to the v7.2.1 commit", _replace(".github/workflows/ci.yml", f"BMAD_CORE: {PIN}", f"BMAD_CORE: {OLD_PINS[2]}"), "pin"),
    ("pin given as the tag", _replace(".github/workflows/ci.yml", f"BMAD_CORE: {PIN}", "BMAD_CORE: v7.3.0"), "pin"),
    ("pre-GA SHA re-inserted in the workflow", _append(".github/workflows/ci.yml", f"# {OLD_PINS[0]}\n"), "old-pin"),
    ("v7.2.0 SHA re-inserted in the workflow", _append(".github/workflows/ci.yml", f"# {OLD_PINS[1]}\n"), "old-pin"),
    ("pre-GA short SHA re-inserted in a tool", _append("tools/bmad_tree.py", f"# pinned at {OLD_PINS[0][:7]}\n"), "old-pin"),
    ("v7.2.0 short SHA re-inserted in a tool", _append("tools/bmad_tree.py", f"# pinned at {OLD_PINS[1][:7]}\n"), "old-pin"),
    ("pre-GA SHA re-inserted in a skill reference", _append("skills/ma-atlassian-bind/references/confluence-verbs.md", f"\nAt `{OLD_PINS[0][:10]}`.\n"), "old-pin"),
    ("v7.2.0 SHA re-inserted in a skill reference", _append("skills/ma-atlassian-bind/references/confluence-verbs.md", f"\nAt `{OLD_PINS[1][:10]}`.\n"), "old-pin"),
    # The exemption is per path AND per pin: the dated report exempted for the pre-GA SHA is not exempt for the
    # v7.2.0 one, and the fence reaches the repository root, where the README names the pin.
    ("v7.2.0 SHA in the file exempted only for the pre-GA SHA",
     _append("tools/reports/sweep-audit-2026-11-15.md", f"\nAt `{OLD_PINS[1][:10]}`.\n"), "old-pin"),
    ("pre-GA SHA in the README", _append("README.md", f"\nPinned at `{OLD_PINS[0]}`.\n"), "old-pin"),
    ("v7.2.0 SHA in the README", _append("README.md", f"\nPinned at `{OLD_PINS[1][:8]}`.\n"), "old-pin"),
    ("an exemption that names a path which no longer exists",
     _delete("tools/reports/sweep-audit-2026-11-15.md"), "old-pin"),
    ("one record's bmad version drifts from the other three",
     _replace("skills/bmod-ma-knowledge/bmod.toml", f'skill = "bmad", version = "{REQUIRED_BMAD}"', 'skill = "bmad", version = "7.2.0"'), "record-version"),
    ("a record's bmad version removed",
     _replace("skills/bmod-ma-standards/bmod.toml", f'skill = "bmad", version = "{REQUIRED_BMAD}", source', 'skill = "bmad", source'), "record-version"),
    ("all four records left behind the pin (identical, and wrong)", _all_records(REQUIRED_BMAD, "7.2.0"), "record-version"),
    ("the shared [bmod] version mistaken for the required version",
     _replace("skills/bmod-ma-ops/bmod.toml", f'skill = "bmad", version = "{REQUIRED_BMAD}"', 'skill = "bmad", version = "4.0.0-beta.2"'), "record-version"),
    ("a record drops its bmad required skill (FR302)",
     _replace("skills/bmod-ma-knowledge/bmod.toml", f'  {{ skill = "bmad", version = "{REQUIRED_BMAD}", source = "github:bmad-code-org/BMAD-METHOD/skills/core-tools" }},\n', ""), "record-version"),
    ("flat validate_manifests path in the workflow", _replace(".github/workflows/ci.yml", "$BMAD_TREE/skills/core-tools/bmad/scripts/validate_manifests.py", "$BMAD_TREE/skills/bmad/scripts/validate_manifests.py"), "flat-paths"),
    ("flat bmad-agent-po path in a tool", _append("tools/test_jira_starter.py", '\nFLAT = tree / "skills" / "bmad-agent-po"\n'), "flat-paths"),
    ("flat record path in a tool", _append("tools/test_bind.py", '\nFLAT = (self.tree / "skills" / record / "bmod.toml")\n'), "flat-paths"),
    ("two-step flat path in a tool", _append("tools/sweep.py", '\ntree_skills = self.tree / "skills"\nFLAT = tree_skills / name\n'), "flat-paths"),
    ("os.path.join flat path in a tool", _append("tools/sweep.py", '\nFLAT = os.path.join(args.tree, "skills", "bmad")\n'), "flat-paths"),
    ("flat path through env in the workflow", _append(".github/workflows/ci.yml", '      # ${{ env.BMAD_TREE }}/skills/bmad/scripts/setup.py\n'), "flat-paths"),
    ("pre-GA SHA re-inserted in a PowerShell script", _append("skills/self-signed-cert/scripts/generate-cert.ps1", f"\n# {OLD_PINS[0][:8]}\n"), "old-pin"),
    ("v7.2.0 SHA re-inserted in a PowerShell script", _append("skills/self-signed-cert/scripts/generate-cert.ps1", f"\n# {OLD_PINS[1][:8]}\n"), "old-pin"),
    ("bind table not an array of tables", _replace(T, '[[slot]]\nskill = "bmad-facilitate"\ntable = "workflow"\nkey = "external_handoffs"', '[slot]\nskill = "bmad-facilitate"\ntable = "workflow"\nkey = "external_handoffs"'), "slot-set"),
    ("flat template path in a tool", _replace("tools/test_apply_block.py", 'Path("skills") / "method" / "bmad-project-context"', 'Path("skills") / "bmad-project-context"'), "flat-paths"),
    # The copied table used to carry the grouped template path, and this mutant flattened it. Story 41.1
    # froze the foreign template as a local fixture, so the table names no upstream path at all; the mutant
    # now introduces one, which proves the same thing: flat-paths is live over the fixtures.
    ("flat path in a fixture", _replace("tools/fixtures/coexistence-case-table.json", "from the frozen fixture legacy-fenced-block-template.md (lines", "from skills/bmad-project-context/references/template.md (lines"), "flat-paths"),
    ("on_complete bound on bmad-facilitate", _append(T, ON_COMPLETE), "slot-set"),
    ("a removed skill's slot added back", _append(T, PRD), "slot-set"),
    ("a slot duplicated", _append(T, DUP), "slot-set"),
    ("a slot removed", _replace(T, 'key = "store_after"', 'key = "board_after"'), "slot-set"),
    ("a slot moved to another key", _replace(T, 'key = "external_sources"', 'key = "external_inputs"'), "slot-set"),
    ("a text changed", _replace(T, "treating it as part of the ticket", "treating it as the ticket"), "texts"),
    ("a var changed", _replace(T, "Report each page link.", "Report the links."), "texts"),
)


NOT_RUN: list[str] = []


def run_checks(repo: Path, names: list[str], log, tree: Path | None = None) -> list[str]:
    failed = []
    for name in names:
        fn, label = CHECKS[name]
        if name in TREE_AWARE and tree is None:
            NOT_RUN.append(name)
            log(f"  - {name}: NOT RUN, no --tree ({label}). CI always passes one; this is not a pass.")
            continue
        problems = fn(repo, tree) if name in TREE_AWARE else fn(repo)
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
    for name in FENCED_FILES:
        if (repo / name).is_file():
            shutil.copy2(repo / name, copy / name)
    return copy


def fake_tree(work: Path, version: str) -> Path:
    """A grouped tree holding nothing but `bmod-core-tools`' record, for the `core-version` mutants."""
    tree = Path(tempfile.mkdtemp(prefix="tree-", dir=work))
    record = tree / "skills" / "core-tools" / "bmod-core-tools"
    record.mkdir(parents=True)
    (record / "bmod.toml").write_text(f'[bmod]\ncode = "core-tools"\nversion = "{version}"\n', encoding="utf-8")
    return tree


# (name, the version bmod-core-tools carries in the scratch tree) — each must turn `core-version` red.
TREE_MUTANTS = (
    ("the pin moved to a tree whose core module is older", "7.2.0"),
    ("the pin moved to a tree whose core module is newer", "7.2.2"),
    ("the tree's core module carries a prerelease of the number", f"{REQUIRED_BMAD}-next"),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=HERE.parent, help="repository root (default: this repository)")
    parser.add_argument("--tree", type=Path, default=None,
                        help="the BMAD-METHOD checkout at BMAD_CORE; without it `core-version` does not run")
    parser.add_argument("--mutants", action="store_true", help="also require every mutant to turn its check red")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731
    repo = args.repo.resolve()
    log("\n  BMAD v7.3.0 re-pin (Stories 40.6, 40.8 and 41.1)\n")
    tree = args.tree.resolve() if args.tree else None
    failed = run_checks(repo, list(CHECKS), log, tree)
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
            # `core-version` is not a property of this repository's files, so its mutants move the TREE instead:
            # each stands for a re-pin that moved BMAD_CORE and left REQUIRED_BMAD and the four records behind.
            for name, version in TREE_MUTANTS:
                sink: list[str] = []
                if run_checks(repo, ["core-version"], sink.append, fake_tree(work, version)):
                    log(f"  ok mutant {name}: core-version red ({sink[1].strip()[:160] if len(sink) > 1 else ''})")
                else:
                    green.append(name)
                    log(f"  x mutant {name}: core-version stayed green")
        finally:
            shutil.rmtree(work, ignore_errors=True)
    total = len(MUTANTS) + len(TREE_MUTANTS)
    log(f"\n  {len(CHECKS) - len(failed) - len(NOT_RUN)} of {len(CHECKS)} checks passed"
        + (f", {len(NOT_RUN)} NOT RUN" if NOT_RUN else "")
        + (f"; {total - len(green)} of {total} mutants red" if args.mutants else "") + "\n")
    return 1 if failed or green or NOT_RUN else 0


if __name__ == "__main__":
    sys.exit(main())
