#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Epic 38 release gate, as reduced by Epic 40 (Story 38.6, Story 40.2; FR291, NFR84; Decision P5-12).

Story 38.6 shipped five end-to-end propositions. Decision P5-12 (Atlassian through MCP, with default BMAD as
the fallback) removed the code two of them exercised: the Jira round-trip ran the REST forms against a Jira
Data Center mock, and the two publish cases ran the Confluence engine against a Confluence Data Center mock.
Story 40.2 deletes the engine, the mocks and the REST forms, so those cases went with them; the MCP and the
no-MCP paths are proved by Story 40.5's gate, not here.

What remains is what still holds under P5-12, unchanged: bind then unbind leaving a scratch project
byte-identical over the WHOLE tree, not only the files bind happened to touch; a user-authored override
surviving a bind as a reported collision; and the module installing alone.

This gate does NOT re-run the per-story checks of `ci.yml`. It imports `test_bind` and `install_test`, so a
change in either reaches this gate instead of drifting away from a private copy.

Usage: uv run --no-cache tools/test_epic_38_gate.py --tree BMAD_TREE [--skills-cli DIR] [--case NAME ...] [--keep]
Exit: 0 every selected case passed, 1 a case failed, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))


class Prerequisite(RuntimeError):
    """A tool, a checkout or a flag this gate needs is not available."""


def load(path: Path, name: str):
    """Load a sibling tool as a module under its own name."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise Prerequisite(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def tree_digest(root: Path) -> str:
    """One hash over every file's relative path and bytes: any added, removed or changed byte changes it."""
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


# --------------------------------------------------------------------------------------
# 38.6 AC4, AC5 -- bind leaves no trace, and a user override survives
# --------------------------------------------------------------------------------------

# Story 40.6 (Decision P5-13.2): the seeds were bmad-prd.toml and bmad-ux.toml, two skills BMAD v7.2.0 removed, so
# bind no longer writes into them and the case would not prove coexistence. They are seeded on two targets bind
# writes into, bmad-facilitate (CRLF) and bmad-build (no final newline), with keys those skills declare: bind
# validates every file it writes with resolve_customization.py --check, which refuses an undeclared key.
USER_FILE = b"# my own notes\r\n[workflow]\r\npersistent_facts = [\"mine\"]\r\n"
USER_FILE_NO_EOL = b"[workflow]\nactivation_steps_append = [\"this\"]"


def c_unbind_no_trace(r) -> None:
    """38.6 AC4: bind then unbind leaves the WHOLE project tree byte-identical."""
    tb = r.tb
    project = r.bind_world.project()

    # Seed user-authored files bind will have to coexist with, including a CRLF file and one with no
    # final newline, so the comparison covers the byte shapes most likely to be normalised by accident.
    tb.custom(project, "bmad-facilitate.toml").write_bytes(USER_FILE)
    tb.custom(project, "bmad-build.toml").write_bytes(USER_FILE_NO_EOL)

    before = tree_digest(project)

    code, out = r.bind.call("bind", project)
    assert code == 0, f"bind exited {code}: {out[-5:]}"
    assert any("slot(s) bound" in line for line in out), f"no bind summary: {out[-5:]}"
    after_bind = tree_digest(project)
    assert after_bind != before, "bind changed nothing, so this case would prove nothing"
    for name, seed in (("bmad-facilitate.toml", USER_FILE), ("bmad-build.toml", USER_FILE_NO_EOL)):
        assert tb.custom(project, name).read_bytes() != seed, f"bind did not write into the seeded {name}"

    code, out = r.bind.call("unbind", project)
    assert code == 0, f"unbind exited {code}: {out[-5:]}"

    after_unbind = tree_digest(project)
    assert after_unbind == before, (
        "bind then unbind did not restore the project tree.\n"
        f"  before: {before}\n  after:  {after_unbind}"
    )
    r.log("      whole-tree digest restored")

    code, out = r.bind.call("unbind", project)
    assert code == 0 and out and out[-1].endswith("nothing was bound"), f"second unbind: {out[-3:]}"


def c_override_survives(r) -> None:
    """38.6 AC5: a user-authored value in an owned key is a collision; the file is left byte-identical."""
    tb = r.tb
    project = r.bind_world.project()

    slots = tb.tomllib.loads(tb.TARGETS.read_text(encoding="utf-8"))["slot"]
    target = slots[0]
    skill, table, key = target["skill"], target["table"], target["key"]

    # The user has already set the very key bind owns, plus prose and a table of their own.
    owned = (
        "# hand written, do not touch\r\n"
        f"[{table}]\r\n"
        f'{key} = "the user\'s own value"\r\n'
        "other = 1\r\n"
    ).encode("utf-8")
    path = tb.custom(project, f"{skill}.toml")
    path.write_bytes(owned)

    code, out = r.bind.call("bind", project)
    assert path.read_bytes() == owned, f"bind rewrote a user-authored {skill}.toml"
    assert code == 1, f"a collision must exit 1, got {code}: {out[-5:]}"
    reported = [line for line in out if skill in line and key in line]
    assert reported, f"the collision on {skill}.{table}.{key} was not reported: {out[-8:]}"
    r.log(f"      collision reported on {skill}.{table}.{key}, file untouched")

    # The remaining slots still bound, and unbind does not take the user's value away.
    code, _ = r.bind.call("unbind", project)
    assert path.read_bytes() == owned, "unbind removed a user-authored value it never wrote"


# --------------------------------------------------------------------------------------
# 38.6 AC6 -- the module installs alone
# --------------------------------------------------------------------------------------


def c_installs_alone(r) -> None:
    """38.6 AC6 (NFR84): ma-atlassian installs on its own, with no sibling module present."""
    if r.skills_cli is None:
        raise Prerequisite("--skills-cli is required for the installs-alone case (tools/pack-skills-cli.mjs)")
    # `cli` is the packed Skills CLI COMMAND (a list), not the directory: install_test does `[*cli, "add", ...]`.
    r.install_test.test_module(
        "ma-atlassian",
        str(REPO),
        r.tree,
        r.install_test.skills_cli(r.skills_cli),
        r.work / "install-alone",
        r.log,
    )


# --------------------------------------------------------------------------------------
# Harness
# --------------------------------------------------------------------------------------

CASES = {
    "unbind-no-trace": (c_unbind_no_trace, "38.6 AC4 bind then unbind restores the whole tree byte for byte"),
    "override-survives": (c_override_survives, "38.6 AC5 a user-authored override is a reported collision"),
    "installs-alone": (c_installs_alone, "38.6 AC6 the module installs alone"),
}


class Gate:
    """Everything the cases share."""

    def __init__(self, tree: Path | None, skills_cli: Path | None, work: Path, log) -> None:
        if tree is None:
            raise Prerequisite("--tree (a BMAD-METHOD checkout at the pinned commit) is required")
        self.tree = tree
        self.skills_cli = skills_cli
        self.work = work
        self.log = log
        self.tb = load(HERE / "test_bind.py", "gate_test_bind")
        self.install_test = load(HERE / "install_test.py", "gate_install_test")
        self.bind_world = self.tb.World(self.tree, self.work / "bind", self.tb.STARTER)
        self.bind_world.build()
        self.bind = self.tb.Runner(self.bind_world, self.tb.load(self.tb.SCRIPT))


def run_cases(gate: Gate, names: list[str], log) -> list[str]:
    failed = []
    for name in names:
        fn, label = CASES[name]
        start = time.monotonic()
        try:
            fn(gate)
        except Exception:  # noqa: BLE001 - report every failure and keep going
            failed.append(name)
            log(f"  x {name}: {label}")
            log("    " + " | ".join(traceback.format_exc().strip().splitlines()[-3:])[-900:])
            continue
        log(f"  + {name}: {label} ({time.monotonic() - start:.1f}s)")
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--tree",
        type=Path,
        default=os.environ.get("BMAD_V7_TREE") or os.environ.get("BMAD_TREE"),
        help="BMAD-METHOD checkout at the pinned commit",
    )
    parser.add_argument("--skills-cli", type=Path, default=None, help="packed Skills CLI (tools/pack-skills-cli.mjs)")
    parser.add_argument("--case", action="append", default=[], choices=sorted(CASES))
    parser.add_argument("--keep", action="store_true", help="keep the scratch folder")
    args = parser.parse_args(argv)

    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731

    names = args.case or list(CASES)
    work = Path(tempfile.mkdtemp(prefix="test-epic-38-gate-"))
    try:
        gate = Gate(Path(args.tree).resolve() if args.tree else None, args.skills_cli, work, log)
    except Prerequisite as error:
        print(f"prerequisite: {error}", file=sys.stderr)
        shutil.rmtree(work, ignore_errors=True)
        return 2

    log(f"\n  Epic 38 gate (as reduced by Epic 40): {len(names)} case(s)\n")
    failed = run_cases(gate, names, log)

    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    log(f"\n  {len(names) - len(failed)} passed, {len(failed)} failed\n")
    if failed:
        return 1
    log("  OK: bind reversibility, collision reporting and a lone install still hold.")
    log("  The MCP and no-MCP paths are Story 40.5's gate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
