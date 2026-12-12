#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Tests of `skills/ma-atlassian-bind/scripts/migrate_answers.py` (Story 40.4 AC5, AC7 and AC10; FR294, FR300).

The scratch project is `tools/test_bind.py`'s: the pinned `core-tools` and `method` skills set up with
`setup.py`, this repository's `ma-atlassian` record and members beside them, the module's five questions
answered through `setup.py --module-answers`. Each case then writes the EPIC 38 SHAPE into a fresh copy of
that project's `_bmad/`, which is what a customer who installed before Story 40.4 holds:

  - the four answers the story deleted, in `_bmad/config.toml` (the two team-scoped) and in
    `_bmad/custom/config.user.toml` (the two user-scoped), among answers and comments that must survive;
  - `_bmad/custom/<skill>.toml` override files for the five skills BMAD v7.2.0 removed (`bmad-prd`,
    `bmad-architecture`, `bmad-ux`, `bmad-product-brief`, `bmad-prfaq`) -- AC10's files, which nothing else
    would clear, two of them with the user's own bytes around the pair and one that was bind's alone;
  - `_bmad/custom/<skill>.toml` files for skills that are still targets, with the Epic 38 texts in them;
  - `_bmad/custom/ticketing-store-config.toml` with the `tickets.site` and `tickets.mcp_server` pairs the
    removed answers filled, which `bind` alone leaves exactly where they are.

Cases:
  fresh       every removed answer and override gone, the rest of every file byte-identical to its backup
              with only the expected lines missing, the report written, bind bound (AC5, AC7, AC10).
  idempotent  a second run prints `nothing changed (already migrated)` and changes no byte and no mtime --
              the report of the first run included (AC5, AC10).
  untouched   a project never bound under the Epic 38 shape: `nothing to migrate`, no file written, no
              report, and in particular NOT bound by a bind this migration had no business running (AC5).
  damaged     a file with unbalanced ma-atlassian markers: unchanged, named in the report, exit 1 (AC7).
  dry-run     the plan printed, nothing written (AC7's "backs up each file it changes before writing" has
              nothing to back up when nothing is written).

`--mutants` applies one source mutation per copy of the script and requires the case named for it to fail.

Usage: uv run --no-cache tools/test_migrate_answers.py --tree BMAD_TREE [--mutants] [--case NAME ...] [--keep]
Exit: 0 every case passed (and every mutant red), 1 otherwise, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
import tomllib
import traceback
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import bmad_tree  # noqa: E402
import test_bind as tb  # noqa: E402  (the scratch project, the uv runner and the module loader)

SCRIPT = REPO / "skills" / "ma-atlassian-bind" / "scripts" / "migrate_answers.py"
STORE = "ticketing-store-config.toml"
REMOVED_SKILLS = ("bmad-prd", "bmad-architecture", "bmad-ux", "bmad-product-brief", "bmad-prfaq")
REPORT = Path("migration-v6-v7") / "ma-atlassian-migration-2.md"

# The Epic 38 team answers, written into `_bmad/config.toml` around the five the project keeps. The two
# comment lines and the `[core]` table below them are there to be preserved byte for byte.
TEAM_EXTRA = 'jira_site = "https://jira.example.test"\nconfluence_site = "https://wiki.example.test"\n'
USER_FILE = (
    "# a personal layer, written by setup under the Epic 38 shape\n"
    "[modules.ma-atlassian]\n"
    'jira_mcp_server = "corp-jira"\n'
    'confluence_mcp_server = "corp-confluence"\n'
    "\n"
    "[core]\n"
    'editor = "mine"\n'
)


def pair(path: str, value: str) -> str:
    return f"# ma-atlassian:start {path}\n{path.split('.', 1)[1]} = \"{value}\"\n# ma-atlassian:end\n"


def removed_skill_files() -> dict[str, bytes]:
    """The AC10 files: the five skills upstream deleted, as an Epic 38 bind left them."""
    files = {
        # the user's own bytes above the pair, CRLF, no final newline: all three must come back untouched
        "bmad-prd.toml": (b"# team PRD rules\r\n[workflow]\r\npersistent_facts = [\"keep me\"]\r\n"
                          + pair("workflow.external_handoffs", "Publish to PLAN.").replace("\n", "\r\n").encode("utf-8")
                          + b"trailing = 1"),
        # a file bind created alone: nothing of the user's in it, so it goes away entirely
        "bmad-ux.toml": (b"[workflow]  # ma-atlassian:created\n"
                         + pair("workflow.on_complete", "Publish to PLAN.").encode("utf-8")),
        "bmad-architecture.toml": (b"[workflow]\n"
                                   + pair("workflow.external_sources", "Read PLAN.").encode("utf-8")
                                   + b"mine = 2\n"),
        "bmad-product-brief.toml": (b"[workflow]  # ma-atlassian:created\n"
                                    + pair("workflow.on_complete", "Publish to PLAN.").encode("utf-8")),
        "bmad-prfaq.toml": (b"[workflow]  # ma-atlassian:created\n"
                            + pair("workflow.on_complete", "Publish to PLAN.").encode("utf-8")),
    }
    assert set(files) == {f"{s}.toml" for s in REMOVED_SKILLS}, "every removed skill of P5-13.2 must be in the fixture"
    return files


def store_file() -> bytes:
    """A store file as `bind --jira-store` wrote it under Epic 38: a few of the starter's keys, plus the two
    the removed answers filled. Only those two may go; the rest, and the user's own line, stay."""
    return "".join(["[tickets]\n", pair("tickets.store", "jira-onprem"), pair("tickets.key", "SHOP"),
                    pair("tickets.site", "https://jira.example.test"), pair("tickets.mcp_server", "corp-jira"),
                    "\n# the user's own line, kept\nown = true\n"]).encode("utf-8")


def write_epic38(project: Path, *, store: bool = True, damaged: bool = False) -> dict[str, bytes]:
    """The Epic 38 shape, into a fresh copy of the scratch project. Returns the bytes of every file written."""
    config = project / "_bmad" / "config.toml"
    # bytes in, bytes out: reading as text would translate CRLF to LF and quietly rewrite the whole file,
    # which is precisely the change AC7 says must not happen
    data = config.read_bytes()
    anchor = b"[modules.ma-atlassian]\n"
    assert anchor in data, data
    config.write_bytes(data.replace(anchor, anchor + TEAM_EXTRA.encode("utf-8"), 1))
    written = {"_bmad/config.toml": config.read_bytes()}

    custom = project / "_bmad" / "custom"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "config.user.toml").write_bytes(USER_FILE.encode("utf-8"))
    written["_bmad/custom/config.user.toml"] = (custom / "config.user.toml").read_bytes()

    files = removed_skill_files()
    if damaged:
        # a start marker with no end: the file must be left exactly as it is and reported
        files["bmad-prfaq.toml"] = b"[workflow]\n# ma-atlassian:start workflow.on_complete\non_complete = \"x\"\n"
    # a skill that IS still a target, with an Epic 38 text in it: bind rewrites the value, the user's bytes stay
    files["bmad-build.toml"] = (b"# our build notes\n[workflow]\n"
                                + pair("workflow.activation_steps_prepend", "Old Epic 38 text.").encode("utf-8"))
    if store:
        files[STORE] = store_file()
    for name, data in files.items():
        (custom / name).write_bytes(data)
        written[f"_bmad/custom/{name}"] = data
    return written


# ----------------------------------------------------------------------------- the runner


class Runner:
    def __init__(self, world: tb.World, script: Path) -> None:
        self.w, self.script = world, script

    def project(self) -> Path:
        return self.w.project()

    def migrate(self, project: Path, *extra: str) -> tuple[int, list[str]]:
        argv = [tb.uv(), "run", "--no-cache", str(self.script), "--project-root", str(project),
                "--skills-root", str(self.w.skills), "--targets", str(tb.TARGETS),
                "--starter", str(self.w.starter), *extra]
        result = tb.run(argv)
        return result.returncode, (result.stdout + result.stderr).splitlines()


def snapshot(project: Path) -> dict[str, tuple[bytes, int]]:
    out = {}
    for path in sorted(project.rglob("*")):
        if path.is_file():
            out[path.relative_to(project).as_posix()] = (path.read_bytes(), path.stat().st_mtime_ns)
    return out


OLD = 978307200


def age(project: Path) -> None:
    for path in project.rglob("*"):
        if path.is_file():
            os.utime(path, (OLD, OLD))


def backups(project: Path) -> dict[str, bytes]:
    """Every backup of the one run under `.mv7/`, by the source path its `index.txt` records."""
    runs = sorted((project / ".mv7").iterdir()) if (project / ".mv7").is_dir() else []
    assert len(runs) == 1, f"expected one backup run, found {[r.name for r in runs]}"
    out = {}
    for line in (runs[0] / "index.txt").read_text(encoding="utf-8").splitlines():
        name, source = line.split("\t", 1)
        out[source] = (runs[0] / name).read_bytes()
    return out


def without(data: bytes, drop: list[bytes]) -> bytes:
    """`data` with each whole line in `drop` removed once, in order: the only change AC7 allows."""
    out = data
    for line in drop:
        assert out.count(line) == 1, f"{line!r} occurs {out.count(line)} times"
        out = out.replace(line, b"", 1)
    return out


def keeps(old: bytes, new: bytes) -> bool:
    """Every line of `old` still in `new`, in the same order. What AC7 asks of a file bind also rewrites:
    this migration may only REMOVE, so nothing of the backup may be missing once the removals are taken out
    -- but bind legitimately adds the starter keys the file did not define, so equality is the wrong test."""
    lines = new.split(b"\n")
    at = 0
    for line in old.split(b"\n"):
        while at < len(lines) and lines[at] != line:
            at += 1
        if at == len(lines):
            return False
        at += 1
    return True


def answers(project: Path) -> dict:
    return tomllib.loads((project / "_bmad" / "config.toml").read_text(encoding="utf-8")) \
        .get("modules", {}).get("ma-atlassian", {})


# ----------------------------------------------------------------------------- cases


def c_fresh(r: Runner) -> None:
    p = r.project()
    before = write_epic38(p)
    code, out = r.migrate(p)
    assert code == 0, out

    # AC5: the four answers are gone from both files, and nothing else of either file changed.
    got = answers(p)
    assert set(got) == {"jira_project_key", "planning_space", "planning_root_page", "tickets_space",
                        "tickets_root_page"}, got
    assert got["jira_project_key"] == "SHOP" and got["planning_space"] == "PLAN", got
    user = (p / "_bmad" / "custom" / "config.user.toml").read_bytes()
    assert b"mcp_server" not in user and b'editor = "mine"' in user, user
    assert b"a personal layer" in user, "a comment of the user's was removed"

    # AC7: byte comparison of each changed file against its backup, only the expected lines gone.
    kept = backups(p)
    assert without(kept["_bmad/config.toml"], [b'jira_site = "https://jira.example.test"\n',
                                               b'confluence_site = "https://wiki.example.test"\n']) \
        == (p / "_bmad" / "config.toml").read_bytes()
    assert without(kept["_bmad/custom/config.user.toml"], [b'jira_mcp_server = "corp-jira"\n',
                                                           b'confluence_mcp_server = "corp-confluence"\n']) == user
    assert kept["_bmad/config.toml"] == before["_bmad/config.toml"], "the backup is not the file as it was"

    # AC5: the store overrides the removed answers filled are gone; every other byte of the store file stays.
    store = (p / "_bmad" / "custom" / STORE).read_bytes()
    assert b"tickets.site" not in store and b"tickets.mcp_server" not in store, store
    assert b"own = true" in store and b"tickets.key" in store, store
    # bind --jira-store also adds the starter keys this fixture's file does not define, so the comparison is
    # "nothing of the backup is missing except the two pairs", not byte equality.
    assert keeps(without(kept[f"_bmad/custom/{STORE}"],
                         [pair("tickets.site", "https://jira.example.test").encode("utf-8"),
                          pair("tickets.mcp_server", "corp-jira").encode("utf-8")]), store), store

    # AC10: the five removed skills. The user's bytes come back exactly; a file bind alone wrote is deleted.
    assert (p / "_bmad" / "custom" / "bmad-prd.toml").read_bytes() == \
        b"# team PRD rules\r\n[workflow]\r\npersistent_facts = [\"keep me\"]\r\ntrailing = 1", \
        (p / "_bmad" / "custom" / "bmad-prd.toml").read_bytes()
    assert (p / "_bmad" / "custom" / "bmad-architecture.toml").read_bytes() == b"[workflow]\nmine = 2\n"
    for name in ("bmad-ux.toml", "bmad-product-brief.toml", "bmad-prfaq.toml"):
        assert not (p / "_bmad" / "custom" / name).exists(), f"{name} was bind's alone and should be gone"
    for skill in REMOVED_SKILLS:
        assert f"_bmad/custom/{skill}.toml" in kept, f"{skill}.toml was changed without a backup"
        assert kept[f"_bmad/custom/{skill}.toml"] == before[f"_bmad/custom/{skill}.toml"]

    # bind ran and re-bound every slot that is still a target; the user's own bytes in that file stayed.
    build = (p / "_bmad" / "custom" / "bmad-build.toml").read_bytes()
    assert b"# our build notes" in build and b"Old Epic 38 text." not in build, build
    # AC7: a file bind rewrote mid-migration has a copy too, holding the bytes it had before the run
    assert kept["_bmad/custom/bmad-build.toml"] == before["_bmad/custom/bmad-build.toml"], \
        "the file bind rewrote has no pre-run backup"
    assert any("bind: " in l and "slot(s) bound" in l for l in out), out

    text = (output_folder(p) / REPORT).read_text(encoding="utf-8")
    assert "status: done" in text, text
    for needle in ("`jira_site` removed", "`confluence_mcp_server` removed", "tickets.site", "bmad-prfaq.toml",
                   ".mv7/"):
        assert needle in text, needle


def output_folder(project: Path) -> Path:
    return project / "_bmad-output"


def c_idempotent(r: Runner) -> None:
    p = r.project()
    write_epic38(p)
    code, out = r.migrate(p)
    assert code == 0, out
    age(p)
    before = snapshot(p)
    code, out = r.migrate(p)
    assert code == 0, out
    assert any("nothing changed (already migrated)" in l for l in out), out
    after = snapshot(p)
    assert before.keys() == after.keys(), sorted(set(before) ^ set(after))
    changed = [k for k in before if before[k] != after[k]]
    assert not changed, f"a second run rewrote: {changed}"


def c_untouched(r: Runner) -> None:
    p = r.project()
    (p / "_bmad" / "custom").mkdir(parents=True, exist_ok=True)
    (p / "_bmad" / "custom" / "team.toml").write_bytes(b"[workflow]\nmine = 1\n")
    age(p)
    before = snapshot(p)
    code, out = r.migrate(p)
    assert code == 0, out
    assert any("nothing to migrate" in l for l in out), out
    after = snapshot(p)
    assert before == after, sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    assert not (output_folder(p) / REPORT).exists(), "a report was written for a project with nothing to migrate"
    assert not (p / ".mv7").exists()


def c_damaged(r: Runner) -> None:
    p = r.project()
    write_epic38(p, damaged=True)
    # a line that LOOKS like an ma-atlassian marker but is not one, in a file this script edits itself:
    # the file must come through untouched and be named, not half-rewritten
    user = p / "_bmad" / "custom" / "config.user.toml"
    user.write_bytes(user.read_bytes() + b"# ma-atlassian:start not a bare path\n")
    broken_user = user.read_bytes()
    broken = (p / "_bmad" / "custom" / "bmad-prfaq.toml").read_bytes()
    code, out = r.migrate(p)
    assert code == 1, out
    assert (p / "_bmad" / "custom" / "bmad-prfaq.toml").read_bytes() == broken, "a damaged file was written"
    assert user.read_bytes() == broken_user, "the script rewrote a file whose markers it could not read"
    assert any("bmad-prfaq" in l and "refused" in l for l in out), out
    assert any("config.user.toml" in l and "refused" in l for l in out), out
    # the rest of the migration still happened
    assert "jira_site" not in answers(p), answers(p)
    text = (output_folder(p) / REPORT).read_text(encoding="utf-8")
    assert "status: incomplete" in text and "Refused, left unchanged" in text, text


def c_dry_run(r: Runner) -> None:
    p = r.project()
    write_epic38(p)
    age(p)
    before = snapshot(p)
    code, out = r.migrate(p, "--dry-run")
    assert code == 0, out
    assert any("dry run" in l for l in out) and any("`jira_site` removed" in l for l in out), out
    assert snapshot(p) == before, "a dry run wrote a file"
    assert not (p / ".mv7").exists()


def c_unreadable(r: Runner) -> None:
    """Nothing of the Epic 38 shape, but a file this script reads has a line that is not an exact marker.
    That is a file it could not READ, not work it found: bind must not run, or a project that was never
    bound under the Epic 38 shape is bound by its migration."""
    p = r.project()
    (p / "_bmad" / "custom").mkdir(parents=True, exist_ok=True)
    config = p / "_bmad" / "config.toml"
    config.write_bytes(config.read_bytes() + b"\n# ma-atlassian:start not a bare path\n")
    age(p)
    before = snapshot(p)
    code, out = r.migrate(p)
    assert code == 1, out
    assert any("config.toml" in l and "refused" in l for l in out), out
    assert not any(l.startswith("bind: ") for l in out), "bind ran on a project with nothing to migrate"
    after = snapshot(p)
    assert before == after, sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    assert not (output_folder(p) / REPORT).exists() and not (p / ".mv7").exists()


CASES = {
    "fresh": (c_fresh, "the Epic 38 fixture: four answers, two store overrides and five removed skills' files cleared, backups byte-compared, bind bound"),
    "idempotent": (c_idempotent, "a second run: nothing changed (already migrated), no byte and no mtime touched"),
    "untouched": (c_untouched, "a project never bound under Epic 38: nothing to migrate, nothing written, no bind"),
    "damaged": (c_damaged, "a file with an unbalanced marker: left unchanged, reported, exit 1, the rest migrated"),
    "dry-run": (c_dry_run, "--dry-run: the plan printed, nothing written"),
    "unreadable": (c_unreadable, "nothing to migrate and a file that cannot be read: reported, exit 1, bind not run, nothing written"),
}

MUTANTS = (
    ("no backup", "        backup(ctx, path)\n        path.write_bytes(text.encode(\"utf-8\"))",
     "        path.write_bytes(text.encode(\"utf-8\"))", "fresh"),
    ("store overrides left", "    targets = [pairs[p] for p in REMOVED_STORE_PAIRS if p in pairs]",
     "    targets = []", "fresh"),
    ("removed skills not backed up", "        if not ctx.dry_run:\n            backup(ctx, path)\n\n    report_path",
     "        if False:\n            backup(ctx, path)\n\n    report_path", "fresh"),
    ("bind run on a project with nothing to migrate", "    if not report.anything:", "    if False:", "untouched"),
    ("report rewritten on a re-run", "    if not report.anything:", "    if False:", "idempotent"),
    ("bind run although a file could not be read",
     '            out("nothing migrated: the file(s) above could not be read; repair them and run again")\n            return 1\n',
     "", "unreadable"),
    ("the files bind rewrites are not backed up",
     "            if target.is_file():\n                backup(ctx, target)",
     "            if False:\n                backup(ctx, target)", "fresh"),
    ("a file with damaged markers edited anyway",
     "        report.refused.append(f\"{rel(ctx, path)}: refused ({error}); left unchanged\")\n        return\n    if not found:",
     "        report.refused.append(f\"{rel(ctx, path)}: refused ({error}); left unchanged\")\n    if not found:", "damaged"),
    ("dry run writes", '    if ctx.dry_run:\n        out(f"dry run: ', '    if False:\n        out(f"dry run: ', "dry-run"),
)


def run_cases(runner: Runner, names: list[str], log) -> list[str]:
    failed = []
    for name in names:
        fn, label = CASES[name]
        start = time.monotonic()
        try:
            fn(runner)
        except Exception:  # noqa: BLE001
            failed.append(name)
            log(f"  x {name}: {label}")
            log("    " + " | ".join(traceback.format_exc().strip().splitlines()[-3:])[-900:])
            continue
        log(f"  + {name}: {label} ({time.monotonic() - start:.1f}s)")
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", type=Path, default=os.environ.get("BMAD_V7_TREE"))
    parser.add_argument("--mutants", action="store_true")
    parser.add_argument("--case", action="append", default=[], choices=sorted(CASES))
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731
    work = Path(tempfile.mkdtemp(prefix="test-migrate-answers-"))
    try:
        if args.tree is None or not bmad_tree.is_tree(Path(args.tree)):
            raise tb.Prerequisite("--tree (or BMAD_V7_TREE) must be a BMAD-METHOD checkout at the pinned commit")
        world = tb.World(Path(args.tree).resolve(), work, tb.STARTER)
        world.build()
    except tb.Prerequisite as error:
        print(f"prerequisite: {error}", file=sys.stderr)
        shutil.rmtree(work, ignore_errors=True)
        return 2
    log("\n ma-atlassian migration 2: the Epic 38 answers and overrides (Story 40.4)\n")
    names = args.case or list(CASES)
    failed = run_cases(Runner(world, SCRIPT), names, log)
    green = []
    if args.mutants:
        log("\n  mutants of migrate_answers.py (each must turn its case red):")
        source = SCRIPT.read_text(encoding="utf-8")
        for name, old, new, case in MUTANTS:
            if source.count(old) != 1:
                # The code moved under the mutant. That is a test that no longer proves anything, so it is
                # counted with the green ones -- never silently with the red, which is what "9 of 9 red"
                # would otherwise say about a fence that had stopped checking.
                failed.append(f"mutant {name}")
                green.append(name)
                log(f"  x mutant {name}: the text to mutate occurs {source.count(old)} times; the anchor is "
                    "stale, so this mutant proves nothing -- repoint it at the code that moved")
                continue
            copy = work / f"mutant-{abs(hash(name))}.py"
            copy.write_text(source.replace(old, new), encoding="utf-8", newline="\n")
            shutil.copy2(SCRIPT.parent / "bind.py", copy.parent / "bind.py")
            sink: list[str] = []
            red = run_cases(Runner(world, copy), [case], sink.append)
            if red:
                log(f"  ok mutant {name}: {case} red ({sink[-1].strip()[:200]})")
            else:
                green.append(name)
                log(f"  x mutant {name}: {case} stayed green")
    total = len(names)
    log(f"\n  {total - len([f for f in failed if f in CASES])} passed, {len([f for f in failed if f in CASES])} failed"
        + (f"; {len(MUTANTS) - len(green)} of {len(MUTANTS)} mutants red" if args.mutants else "") + "\n")
    if args.keep:
        log(f"  scratch kept: {work}")
    else:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if failed or green else 0


if __name__ == "__main__":
    sys.exit(main())
