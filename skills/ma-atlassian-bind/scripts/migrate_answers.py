#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""migrate_answers: a project bound under the Epic 38 shape, carried forward to the five answers of FR300.

The module asked nine config questions until Story 40.4 and asks five now (FR300, Decision P5-12.6). Four are
gone -- two sites and two MCP server names -- because an Atlassian MCP server holds the instance, its address
and its credentials, and nothing this module writes may hold an endpoint. A project set up under the earlier
shape still records those four answers and still carries the overrides they filled. This script removes them,
and nothing else (`bmod-ma-atlassian/migration-2.toml`; Decision P5-12.8).

What it changes, in order, each file backed up before it is written:

  1. the four removed answers, deleted from `_bmad/config.toml` and `_bmad/custom/config.user.toml`: only the
     key lines of the `modules.ma-atlassian` table, every other byte of the file kept, line endings included;
  2. the store overrides those answers filled -- the `tickets.site` and `tickets.mcp_server` marker pairs of
     `_bmad/custom/<store file>`, which no slot of the bind target table walks any more, so bind would leave
     them where they are (Decision P5-12.4 removed both keys from the starter);
  3. `ma-atlassian-bind bind`, which rewrites every override of a slot that is still a target and removes the
     ma-atlassian lines left in a `_bmad/custom/<skill>.toml` whose skill BMAD v7.2.0 deleted (`bmad-prd`,
     `bmad-architecture`, `bmad-ux`, `bmad-product-brief`, `bmad-prfaq`; Story 40.6, Decision P5-13.2). Bind
     owns that removal; this script backs those files up first, so the byte comparison AC7 asks for can be
     made, and reports each one;
  4. the report, `<output folder>/migration-v6-v7/ma-atlassian-migration-2.md`.

Bind runs only when step 1, 2 or 3 found something to change: a project that was never bound under the Epic 38
shape must pass through untouched, and on such a project a bind would be a first binding, not a migration. A
second run finds nothing, writes nothing -- the report of the first run included -- and says so.

A file whose ma-atlassian markers are damaged, or that is not UTF-8, is left exactly as it is and reported; the
run ends with exit 1 so the user repairs it and runs the migration again.

Usage (from `{skill-root}/scripts/migrate_answers.py`):
  uv run --no-cache migrate_answers.py --project-root DIR [--skills-root DIR] [--targets FILE] [--starter FILE]
                                       [--output-folder DIR] [--dry-run]
Exit: 0 done, nothing to migrate, or already migrated; 1 work left undone (a refused file, or bind reported a
problem); 2 a prerequisite is missing (no BMad setup, no uv, the skill not found).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent


def _load_bind():
    """bind.py, as a module: its text model, scanner and marker rules are the ones this migration must match.

    Re-implementing them here would be a second set of byte-preservation rules to keep in step with the first;
    the pair rules of AC7 are the same rules bind and unbind already prove on every target.
    """
    path = HERE / "bind.py"
    if not path.is_file():
        raise SystemExit(f"prerequisite: {path} not found: run this script from ma-atlassian-bind/scripts/")
    spec = importlib.util.spec_from_file_location("ma_atlassian_bind", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ma_atlassian_bind"] = module
    spec.loader.exec_module(module)
    return module


bind_mod = _load_bind()
Refused = bind_mod.Refused
Prerequisite = bind_mod.Prerequisite

MODULE = "ma-atlassian"
SKILL = "ma-atlassian-bind"
# The four answers Story 40.4 deleted (FR300, Decision P5-12.6). This script and `migration-2.toml` are the only
# places in the product that may still name them: the fence of `tools/test_atlassian_reduction.py` exempts both
# by path, because a migration that removes a key has to be able to say which key.
REMOVED_ANSWERS = ("jira_site", "jira_mcp_server", "confluence_site", "confluence_mcp_server")
# The store keys those answers filled, by their `[store.answers]` mapping before Story 40.1 removed them.
REMOVED_STORE_PAIRS = ("tickets.site", "tickets.mcp_server")
# The skills BMAD v7.2.0 removed and an Epic 38 bind wrote into (Decision P5-13.2).
REMOVED_SKILLS = ("bmad-prd", "bmad-architecture", "bmad-ux", "bmad-product-brief", "bmad-prfaq")
REPORT_NAME = "ma-atlassian-migration-2.md"
BACKUP_DIR = ".mv7"  # short, so a backup path fits MAX_PATH on Windows whenever its source does


@dataclass
class Ctx:
    project: Path
    skills_root: Path
    targets: Path
    starter: Path
    table: object
    uv: str
    output_folder: Path
    stamp: str
    dry_run: bool
    backup_dir: Path = field(init=False)
    backups: list[tuple[Path, Path]] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Never reuse a run folder. Two runs in the same second -- a refused first run and a retry, or a
        # scripted pair -- would otherwise overwrite the first run's copies with already-migrated bytes, and
        # those copies are the only record of what the files held before anything was written.
        base = self.project / BACKUP_DIR
        self.backup_dir = base / self.stamp
        suffix = 0
        while self.backup_dir.exists():
            suffix += 1
            self.backup_dir = base / f"{self.stamp}-{suffix}"

    @property
    def custom(self) -> Path:
        return self.project / "_bmad" / "custom"


def rel(ctx: Ctx, path: Path) -> str:
    try:
        return path.relative_to(ctx.project).as_posix()
    except ValueError:
        return path.as_posix()


def backup(ctx: Ctx, path: Path) -> None:
    """Copy `path` under `.mv7/<run>/` before it is written. `index.txt` maps each copy back to its source."""
    if ctx.dry_run or any(src == path for src, _ in ctx.backups):
        return
    ctx.backup_dir.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(rel(ctx, path).encode("utf-8")).hexdigest()[:16] + path.suffix
    copy = ctx.backup_dir / name
    shutil.copy2(path, copy)
    ctx.backups.append((path, copy))
    with (ctx.backup_dir / "index.txt").open("a", encoding="utf-8", newline="\n") as index:
        index.write(f"{name}\t{rel(ctx, path)}\n")


def write(ctx: Ctx, path: Path, text: str, report: Report) -> bool:
    """Back `path` up and write `text`. A removal that empties a file leaves an EMPTY FILE, never deletes it:
    `bind_mod.write_text` unlinks on an empty string, and this migration removes lines, it does not remove
    files. An unwritable file is reported and left alone rather than ending the run in a traceback."""
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        report.refused.append(f"{rel(ctx, path)}: refused (removing the lines would leave invalid TOML: "
                              f"{error}); left unchanged")
        return False
    try:
        backup(ctx, path)
        path.write_bytes(text.encode("utf-8"))
    except OSError as error:
        report.refused.append(f"{rel(ctx, path)}: refused (could not be written: {error}); left unchanged")
        return False
    return True


# ------------------------------------------------------------------ step 1: the removed answers


def removed_answer_lines(text: str) -> list[tuple[str, int, int]]:
    """(key, first line, last line) for every removed answer of the `modules.ma-atlassian` table.

    `scan` resolves a dotted key against its table header, so a value written as `modules.ma-atlassian.jira_site
    = "x"` at the top level is found exactly as one written under `[modules.ma-atlassian]`. It raises `Refused`
    on a line that merely looks like an ma-atlassian marker, which is the rule this migration wants too.
    """
    prefix = f"modules.{MODULE}."
    found = []
    for st in bind_mod.scan(bind_mod.split_lines(text)):
        if st.kind != "key":
            continue
        if st.path == f"modules.{MODULE}":
            # `ma-atlassian = { jira_site = "...", ... }` under `[modules]`: one statement holding every
            # answer. Removing a key from it is not removing a line, so this migration will not guess.
            raise Refused(f"line {st.first + 1} writes modules.{MODULE} as an inline table; this migration "
                          f"edits whole lines. Write the answers as a [modules.{MODULE}] table and run again")
        if st.path.startswith(prefix) and st.path[len(prefix):] in REMOVED_ANSWERS:
            found.append((st.path[len(prefix):], st.first, st.last))
    return found


def drop_answers(ctx: Ctx, path: Path, report: Report) -> None:
    try:
        text = bind_mod.read_text(path)  # raises Refused when the file is not UTF-8
        if text is None:
            return
        found = removed_answer_lines(text)
    except Refused as error:
        report.refused.append(f"{rel(ctx, path)}: refused ({error}); left unchanged")
        return
    if not found:
        return
    lines = bind_mod.split_lines(text)
    removed = []
    for key, first, last in sorted(found, key=lambda f: f[1], reverse=True):
        bind_mod.delete_range(lines, first, last)
        removed.append(key)
    if ctx.dry_run or write(ctx, path, bind_mod.join_lines(lines), report):
        report.changed.add(path)
        report.answers += [f"{rel(ctx, path)}: `{key}` removed" for key in removed]


# ------------------------------------------------------------------ step 2: the store overrides


def drop_store_pairs(ctx: Ctx, report: Report) -> None:
    path = ctx.custom / ctx.table.store_file
    if not path.is_file():
        return
    try:
        text = bind_mod.read_text(path)  # raises Refused when the file is not UTF-8
        if text is None:
            return
        lines = bind_mod.split_lines(text)
        pairs = bind_mod.find_pairs(bind_mod.scan(lines))
    except Refused as error:
        report.refused.append(f"{rel(ctx, path)}: refused ({error}); left unchanged")
        return
    targets = [pairs[p] for p in REMOVED_STORE_PAIRS if p in pairs]
    if not targets:
        return
    removed = []
    for pair in sorted(targets, key=lambda p: p.first, reverse=True):
        bind_mod.delete_range(lines, pair.first, pair.last)
        removed.append(pair.path)
    # A `# ma-atlassian:created` table header left with nothing of ours under it goes with the last pair --
    # bind's own rule. It only fires when no pair of ours is left in that table, so the store keys bind still
    # writes keep their header.
    bind_mod.removed_created(lines)
    if ctx.dry_run or write(ctx, path, bind_mod.join_lines(lines), report):
        report.changed.add(path)
        report.store += [f"{rel(ctx, path)}: the `{p}` override removed (its answer no longer exists)"
                         for p in removed]


# ------------------------------------------------------------------ step 3: the removed skills' overrides


def orphan_files(ctx: Ctx) -> list[Path]:
    """`_bmad/custom/<skill>.toml` files holding ma-atlassian lines for a skill the bind table no longer targets.

    Bind removes the lines (Story 40.6); this script only has to know which files that will be, so that each is
    backed up first and named in the report. The list is bind's own, so the two can never disagree.
    """
    return bind_mod.orphans(bind_mod.Context(ctx.project, ctx.skills_root, ctx.starter, ctx.table, ctx.uv))


# ------------------------------------------------------------------ the report


@dataclass
class Report:
    answers: list[str] = field(default_factory=list)
    store: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    bind_lines: list[str] = field(default_factory=list)
    bind_code: int | None = None
    changed: set = field(default_factory=set)

    @property
    def anything(self) -> bool:
        return bool(self.answers or self.store or self.orphans)


def report_text(ctx: Ctx, report: Report) -> str:
    done = not report.refused and report.bind_code == 0
    lines = [
        "---",
        "type: migration",
        "title: 'ma-atlassian migration 2: the Epic 38 answers and overrides into the five of FR300'",
        f"status: {'done' if done else 'incomplete'}",
        f"created: '{ctx.stamp[:8]}'",
        "---",
        "",
        "# ma-atlassian migration 2: the Epic 38 answers and overrides into the five of FR300",
        "",
        f"Run `{ctx.stamp}` by `migrate_answers.py`. " + (
            f"Backups of every changed file: `{rel(ctx, ctx.backup_dir)}/` (its `index.txt` maps each copy to "
            "its source); nothing was overwritten or deleted without one."
            if ctx.backups else "No file changed this run, so no backup was made."),
        "",
        "## Answers removed",
        "",
        *([f"- {l}" for l in report.answers] or ["- none: the project records no answer this story deleted"]),
        "",
        "## Store overrides removed",
        "",
        *([f"- {l}" for l in report.store] or ["- none"]),
        "",
        "## Overrides of the skills BMAD v7.2.0 removed",
        "",
        *([f"- {l}" for l in report.orphans] or ["- none"]),
        "",
        "## bind",
        "",
        "```",
        *(report.bind_lines or ["(bind was not run: nothing to migrate)"]),
        "```",
        "",
    ]
    if report.refused:
        lines += ["## Refused, left unchanged", "", *[f"- {l}" for l in report.refused], "",
                  "Repair each file and run this migration again.", ""]
    lines += ["## Verification", "", "Run every `checklist` item of `migration-2.toml` and record its result here.", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ the run


def run_bind(ctx: Ctx, jira_store: bool) -> tuple[int, list[str]]:
    argv = ["bind", "--project-root", str(ctx.project), "--skills-root", str(ctx.skills_root),
            "--targets", str(ctx.targets), "--starter", str(ctx.starter)]
    if jira_store:
        argv.append("--jira-store")
    result = subprocess.run([ctx.uv, "run", "--no-cache", str(HERE / "bind.py"), *argv],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            stdin=subprocess.DEVNULL, check=False)
    return result.returncode, (result.stdout + result.stderr).splitlines()


def output_folder(project: Path, uv: str, given: Path | None) -> Path:
    if given is not None:
        return given if given.is_absolute() else project / given
    script = project / "_bmad" / "scripts" / "resolve_config.py"
    if script.is_file():
        result = subprocess.run([uv, "run", "--no-cache", str(script), "--project-root", str(project),
                                 "--key", "core.output_folder"], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, check=False)
        if result.returncode == 0:
            try:
                value = json.loads(result.stdout).get("core.output_folder")
            except json.JSONDecodeError:
                value = None
            if isinstance(value, str) and value.strip():
                # BMad writes `core.output_folder` with a `{project-root}` placeholder by default, and
                # `resolve_config.py` returns it as stored; an unexpanded placeholder in a path would make a
                # folder literally named `{project-root}`.
                folder = Path(value.strip().replace("{project-root}", str(project)))
                return folder if folder.is_absolute() else project / folder
    return project / "_bmad-output"


def migrate(ctx: Ctx, out) -> int:
    report = Report()
    # Sampled BEFORE step 2: a store file whose every line this migration removes is left empty, and the
    # question `bind` has to answer is whether this project HAD a Jira store, not whether a byte is left in it.
    jira_store = (ctx.custom / ctx.table.store_file).is_file()
    drop_answers(ctx, ctx.project / "_bmad" / "config.toml", report)
    drop_answers(ctx, ctx.custom / "config.user.toml", report)
    drop_store_pairs(ctx, report)
    for path in orphan_files(ctx):
        why = ("a skill the pinned BMAD no longer ships" if path.stem in REMOVED_SKILLS
               else "a skill the bind target table no longer targets")
        report.orphans.append(f"{rel(ctx, path)}: ma-atlassian lines for `{path.stem}`, {why}; bind removes them")
        report.changed.add(path)
        if not ctx.dry_run:
            backup(ctx, path)

    report_path = ctx.output_folder / "migration-v6-v7" / REPORT_NAME
    if not report.anything:
        # Nothing to migrate. A refusal here is a file this script could not READ, not work it found: running
        # `bind` now would be a first binding of a project that was never bound under the Epic 38 shape, which
        # is exactly what `migration-2.toml` promises will not happen.
        for line in report.refused:
            out(line)
        if report.refused:
            out("nothing migrated: the file(s) above could not be read; repair them and run again")
            return 1
        out("nothing changed (already migrated)" if report_path.is_file()
            else "nothing to migrate: this project records no answer, store override or skill override of the "
                 "Epic 38 shape (nothing written)")
        return 0

    for line in report.answers + report.store + report.orphans + report.refused:
        out(line)
    if ctx.dry_run:
        out(f"dry run: {len(report.changed)} file(s) would change" +
            ("; bind would NOT run until the refused file(s) above are repaired" if report.refused
             else "; bind would then run") + "; nothing written")
        return 1 if report.refused else 0

    # AC7: bind rewrites the override of every slot that is still a target, so each of those files is copied
    # too. Backing up only what this script writes itself would leave the checklist's "every file the script
    # changed has a copy" false for exactly the files a user is most likely to want to compare.
    try:
        for skill in sorted({slot.skill for slot in ctx.table.slots}):
            target = ctx.custom / f"{skill}.toml"
            if target.is_file():
                backup(ctx, target)
        if jira_store and (ctx.custom / ctx.table.store_file).is_file():
            backup(ctx, ctx.custom / ctx.table.store_file)
    except OSError as error:
        out(f"backup failed ({error}); bind was not run, so no file bind would rewrite was left without a copy")
        report.refused.append(f"backup: refused ({error}); bind was not run")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report_text(ctx, report), encoding="utf-8", newline="\n")
        return 1
    report.bind_code, report.bind_lines = run_bind(ctx, jira_store)
    for line in report.bind_lines:
        out(f"bind: {line}")
    # A file bind refused -- damaged markers, a value that did not resolve -- is a file left unchanged, and the
    # report's "Refused" section is where the user is told to repair it. Bind's own line says which and why.
    # `refused (` is bind's own refusal line and its reason; its closing summary says `N target(s) refused`
    # even when N is 0, so matching the bare word would make every run look refused.
    report.refused += [f"bind: {line}" for line in report.bind_lines if "refused (" in line]

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report_text(ctx, report), encoding="utf-8", newline="\n")
    out(f"report: {rel(ctx, report_path)}")
    if ctx.backups:
        out(f"backups: {rel(ctx, ctx.backup_dir)}/ ({len(ctx.backups)} file(s); its index.txt maps each copy to its source)")
    return 1 if report.refused or report.bind_code != 0 else 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", type=Path, required=True, help="the folder holding _bmad/")
    parser.add_argument("--skills-root", type=Path, help="folder of the installed skills (default: this skill's parent)")
    parser.add_argument("--targets", type=Path, help="bind target table (default: the skill's references/bind-targets.toml)")
    parser.add_argument("--starter", type=Path, help="store starter (default: the skill's config/jira-onprem-ticketing.toml)")
    parser.add_argument("--output-folder", type=Path, help="core.output_folder (default: read with resolve_config.py)")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; write nothing")
    args = parser.parse_args(argv)
    try:
        project = args.project_root.resolve()
        if not (project / "_bmad").is_dir():
            raise Prerequisite(f"{project} holds no _bmad/: BMad is not set up there; ask bmad to run setup")
        skill_root = bind_mod.default_root()
        if skill_root is None:
            if args.skills_root is None or args.targets is None:
                raise Prerequisite(f"run this script from {SKILL}/scripts/, or pass --skills-root and --targets")
            skill_root = args.skills_root.resolve() / SKILL
        targets = (args.targets or skill_root / "references" / "bind-targets.toml").resolve()
        table = bind_mod.load_table(targets)
        starter = (args.starter or skill_root / table.store_starter).resolve()
        skills_root = (args.skills_root or skill_root.parent).resolve()
        uv = shutil.which("uv")
        if not uv:
            raise Prerequisite("uv not found on PATH (this migration runs bind.py and resolve_config.py with it)")
        ctx = Ctx(project, skills_root, targets, starter, table, uv,
                  output_folder(project, uv, args.output_folder), time.strftime("%Y%m%d-%H%M%S"), args.dry_run)
        return migrate(ctx, out)
    except Prerequisite as error:
        out(f"prerequisite: {error}")
        return 2


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
