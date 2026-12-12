#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""`ci.yml`'s `SKILLS_CLI` is the Skills CLI version `ma-agents` ships (Story 40.9; FR280, FR283, NFR84).

`ma-agents` `package.json` holds `bmadRef.skillsCli`: the npm `skills` version its installer bundles. This
repository's CI packs `SKILLS_CLI` and proves every module against it. When the two drift, the per-module
NFR84 gate is evidence about a CLI nobody ships — which is exactly what happened between Story 36.7 (which
re-picked `bmadRef.skillsCli` at `1.10.1`) and Story 40.9 (where `SKILLS_CLI` was still `1.7.6`). The drift
PREDATES the 2026-12-13 sprint change proposal and is not a consequence of the v7.2.1 re-pin of Story 40.8.

`ma-agents` is the source of truth, never the reverse (proposal §3.6, D3): the extension repository follows it.

Checks, each a function of the repository root so a mutant can run it on a scratch copy:

  env       `SKILLS_CLI` in `.github/workflows/ci.yml` is written exactly once, as an exact version.
  match     It equals `bmadRef.skillsCli` of `ma-agents` `package.json`.
  stale     No file (binaries skipped) under `.github/` or `tools/`, nor `README.md` at the repository root,
            still names a superseded CLI version (`SUPERSEDED`) — in any of the forms it comes back in: bare,
            tag-shaped (`v1.2.3`), as a packed tarball name (`skills-1.2.3.tgz`) or `@`-pinned. Exemptions are
            named one path at a time, never by directory.
  wired     `ci.yml` actually runs this file. A fence that can be deleted from the workflow without anything
            going red is not a fence.

How the other repository's value is reached, and what happens when it cannot be read
------------------------------------------------------------------------------------
`--package-json PATH` reads a local `ma-agents` checkout. Without it the file is fetched over HTTPS from
`MA_AGENTS_PACKAGE_JSON` — `mayafit/AI_Agents` at the ref named by `--ma-agents-ref` (default `main`), the
same public repository `ci.yml`'s offline job already clones anonymously.

**An unreachable or unreadable value FAILS; it never passes silently.** A network error, a non-200 response,
JSON that will not parse, a missing `bmadRef`, a missing or non-string `skillsCli`, and a value that is not an
exact version are each reported as a `match` problem and exit 1. There is deliberately no fallback to a
vendored copy, no "skip when offline" and no cached value: a check that goes green when it cannot see the
thing it compares against is not a fence.

Usage: uv run --no-cache tools/test_skills_cli.py [--repo DIR] [--package-json PATH] [--ma-agents-ref REF]
                                                  [--mutants]
Exit: 0 every check passed (and every mutant red), 1 otherwise, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent

MA_AGENTS_PACKAGE_JSON = "https://raw.githubusercontent.com/mayafit/AI_Agents/{ref}/package.json"
DEFAULT_REF = "main"
EXACT = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
REF_OK = re.compile(r"^[0-9A-Za-z._-]+$")  # a branch, tag or SHA; never a path that leaves the repository
CI = Path(".github") / "workflows" / "ci.yml"
ENV_LINE = re.compile(r"^\s*SKILLS_CLI:\s*(\S+)\s*$", re.M)

# Superseded Skills CLI versions. A version joins this tuple when `SKILLS_CLI` moves off it, and never leaves:
# the point of the fence is that the old number cannot quietly come back in a tool or a workflow.
SUPERSEDED = ("1.7.6",)
FENCED = (".github", "tools")
# Files at the repository root the fence also reads: the README carried the superseded version in a worked
# example, which is exactly where a stale number is copied from.
FENCED_FILES = ("README.md",)
# By path, per version, each with its reason. Never a directory. Empty today, and kept so the next exemption
# has to be written down with its reason instead of widening `SELF` or `FENCED`.
STALE_EXEMPT: dict[str, frozenset[str]] = {}
BINARY_SUFFIXES = frozenset({".pptx", ".docx", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".gz", ".whl"})
# This file names the superseded versions it fences, and the story that moved off them.
SELF = frozenset({"tools/test_skills_cli.py"})
TIMEOUT = 30


class Prerequisite(Exception):
    """Something the check needs is missing; exit 2 rather than claim a verdict."""


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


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


# ----------------------------------------------------------------------------- the two values


def ci_value(repo: Path) -> tuple[str | None, list[str]]:
    """`SKILLS_CLI` as `ci.yml` sets it, and the problems with how it is written."""
    path = repo / CI
    if not path.is_file():
        raise Prerequisite(f"{CI.as_posix()} is missing; pass --repo pointing at this repository")
    found = ENV_LINE.findall(read(path))
    if len(found) != 1:
        return None, [f"{CI.as_posix()}: SKILLS_CLI is set {len(found)} time(s), expected exactly once"]
    value = found[0].strip('"\'')
    if not EXACT.match(value):
        return None, [f"{CI.as_posix()}: SKILLS_CLI is {value!r}, which is not an exact version "
                      "(the CLI is packed at one exact version, never a range)"]
    return value, []


def ma_agents_value(package_json: Path | None, ref: str) -> tuple[str | None, list[str]]:
    """`bmadRef.skillsCli` of `ma-agents`, or the reason it could not be read. Unreadable is a FAILURE."""
    if package_json is not None:
        try:
            raw = read(package_json)
        except OSError as error:
            return None, [f"{package_json}: cannot be read ({error}); the ma-agents value is the source of "
                          "truth and a check that cannot see it does not pass"]
        where = str(package_json)
    else:
        if not REF_OK.match(ref):
            return None, [f"--ma-agents-ref {ref!r} is not a plain ref; it goes into the URL of the repository "
                          "that is the source of truth and must not be able to point somewhere else"]
        url = MA_AGENTS_PACKAGE_JSON.format(ref=ref)
        where = url
        request = urllib.request.Request(url, headers={"User-Agent": "ma-bmad-extensions-ci"})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 (https literal above)
                if response.status != 200:
                    return None, [f"{url}: HTTP {response.status}; the ma-agents value could not be read, "
                                  "so this check fails rather than passing on an unseen value"]
                raw = response.read().decode("utf-8", errors="replace")
        # Everything that can go wrong on the wire, named rather than left to a traceback: URLError and
        # HTTPError (4xx/5xx), socket and TLS errors (OSError), a timeout, and a truncated body
        # (http.client.IncompleteRead, which is a ValueError, not an OSError).
        except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException, ValueError) as error:
            return None, [f"{url}: could not be fetched ({type(error).__name__}: {error}); the ma-agents value "
                          "could not be read, so this check fails rather than passing on an unseen value"]
        if not raw.strip():
            return None, [f"{url}: returned an empty body; the ma-agents value could not be read"]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        return None, [f"{where}: is not valid JSON ({error})"]
    if not isinstance(data, dict) or not isinstance(data.get("bmadRef"), dict):
        return None, [f"{where}: holds no `bmadRef` object"]
    value = data["bmadRef"].get("skillsCli")
    if not isinstance(value, str) or not value:
        return None, [f"{where}: `bmadRef.skillsCli` is {value!r}, not a version string"]
    if not EXACT.match(value):
        return None, [f"{where}: `bmadRef.skillsCli` is {value!r}, which is not an exact version"]
    return value, []


# ----------------------------------------------------------------------------- checks


def check_env(repo: Path, **_) -> list[str]:
    return ci_value(repo)[1]


def check_match(repo: Path, package_json: Path | None = None, ref: str = DEFAULT_REF, **_) -> list[str]:
    ours, problems = ci_value(repo)
    theirs, their_problems = ma_agents_value(package_json, ref)
    problems = list(problems) + list(their_problems)
    if ours is not None and theirs is not None and ours != theirs:
        problems.append(f"{CI.as_posix()}: SKILLS_CLI is {ours}, but ma-agents `bmadRef.skillsCli` is {theirs}. "
                        "ma-agents is the source of truth: move SKILLS_CLI to its value in the same change "
                        "(Story 40.9 AC4). The per-module NFR84 gate must run the CLI the bundle ships.")
    return problems


def stale_pattern(version: str) -> re.Pattern[str]:
    """The forms a superseded CLI version comes back in.

    Bare (`1.7.6`), tag-shaped (`v1.7.6`), `@`-pinned (`skills@1.7.6`), hyphenated as npm packs it
    (`skills-1.7.6.tgz`) and dot-joined. The leading guard allows a word character or `@`/`-`/`v` before the
    number; the trailing guard rejects only a longer number (`1.7.60`), never a following `.` or word — that
    narrower guard is what let `skills-1.7.6.tgz` through.
    """
    return re.compile(r"(?<![\d.])[vV@-]?" + re.escape(version) + r"(?![\d])")


def check_stale(repo: Path, **_) -> list[str]:
    problems = []
    for version in SUPERSEDED:
        for rel in sorted(STALE_EXEMPT.get(version, frozenset())):
            if not (repo / rel).is_file():
                problems.append(f"STALE_EXEMPT exempts {rel}, which does not exist; drop the exemption")
    for path, rel in files(repo, FENCED, FENCED_FILES):
        if rel in SELF:
            continue
        lines = None
        for version in SUPERSEDED:
            if rel in STALE_EXEMPT.get(version, frozenset()):
                continue
            if lines is None:
                lines = read(path).splitlines()
            pattern = stale_pattern(version)
            for number, line in enumerate(lines, 1):
                if pattern.search(line):
                    problems.append(f"{rel}:{number}: names the superseded Skills CLI version {version}: {line.strip()[:120]}")
    return problems


WIRED = "tools/test_skills_cli.py"


def check_wired(repo: Path, **_) -> list[str]:
    ci = repo / CI
    if not ci.is_file():
        return [f"{CI.as_posix()}: missing"]
    for line in read(ci).splitlines():
        stripped = line.strip()
        if stripped.startswith("run:") and WIRED in stripped and "--mutants" in stripped:
            return []
    return [f"{CI.as_posix()}: no step runs `{WIRED} --mutants`; the divergence fence is not wired in "
            "(Story 40.9 AC4), so nothing would go red if the two repositories drifted apart"]


CHECKS = {
    "env": (check_env, "ci.yml sets SKILLS_CLI exactly once, as an exact version"),
    "match": (check_match, "SKILLS_CLI equals ma-agents bmadRef.skillsCli (unreadable is a failure)"),
    "stale": (check_stale, "no workflow, tool or README names a superseded Skills CLI version"),
    "wired": (check_wired, "ci.yml runs this fence"),
}


# ----------------------------------------------------------------------------- mutants


def _replace(rel: str, old: str, new: str):
    def apply(copy: Path) -> None:
        path = copy / rel
        text = read(path)
        assert text.count(old) == 1, f"mutant anchor occurs {text.count(old)} times in {rel}: {old!r}"
        path.write_bytes(text.replace(old, new).encode("utf-8"))
    return apply


def _append(rel: str, line: str):
    def apply(copy: Path) -> None:
        path = copy / rel
        path.write_bytes(path.read_bytes() + line.encode("utf-8"))
    return apply


def _set_env(value: str):
    """Rewrite the one `SKILLS_CLI:` line, whatever its spelling: the anchor is the line, not its value."""
    def apply(copy: Path) -> None:
        path = copy / CI
        text = read(path)
        found = ENV_LINE.findall(text)
        assert len(found) == 1, f"mutant anchor: SKILLS_CLI is set {len(found)} time(s) in {CI.as_posix()}"
        path.write_bytes(ENV_LINE.sub(f"  SKILLS_CLI: {value}", text, count=1).encode("utf-8"))
    return apply


def _unwire():
    """Delete the workflow step that runs this fence."""
    def apply(copy: Path) -> None:
        path = copy / CI
        kept = [line for line in read(path).splitlines(keepends=True) if WIRED not in line]
        path.write_bytes("".join(kept).encode("utf-8"))
    return apply


def _write(rel: str, body: str):
    def apply(copy: Path) -> None:
        path = copy / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode("utf-8"))
    return apply


def _delete(rel: str):
    def apply(copy: Path) -> None:
        (copy / rel).unlink()
    return apply


SUPERSEDED_SAMPLE = SUPERSEDED[0]


def mutants(ours: str):
    """(name, mutation, the check that must fail, which copy the mutation is applied to).

    `repo`  mutate the extensions copy; the ma-agents side keeps the real value.
    `other` mutate the scratch `ma-agents/package.json`; the extensions copy is untouched. These are the
            mutants of AC4's second half: the check must be red when the other repository's value moves, and
            red — never green — when it cannot be read at all.
    """
    return (
        ("SKILLS_CLI moved off the shipped version", _set_env(SUPERSEDED_SAMPLE), "match", "repo"),
        ("SKILLS_CLI bumped ahead of the shipped version", _set_env("1.11.0"), "match", "repo"),
        ("SKILLS_CLI given as a range", _set_env(f"^{ours}"), "env", "repo"),
        ("the fence unwired from ci.yml", _unwire(), "wired", "repo"),
        ("the superseded version back in the README", _append("README.md", f"\nPacked at v{SUPERSEDED_SAMPLE}.\n"), "stale", "repo"),
        ("the superseded version back as a packed tarball name",
         _append("tools/pack-skills-cli.mjs", f"\n// produced skills-{SUPERSEDED_SAMPLE}.tgz\n"), "stale", "repo"),
        ("SKILLS_CLI set twice",
         _append(".github/workflows/ci.yml", f"\n  SKILLS_CLI: {ours}\n"), "env", "repo"),
        ("the superseded version back in a tool",
         _append("tools/pack-skills-cli.mjs", f"\n// pinned at {SUPERSEDED_SAMPLE}\n"), "stale", "repo"),
        ("the superseded version back in the workflow",
         _append(".github/workflows/ci.yml", f"\n# was {SUPERSEDED_SAMPLE}\n"), "stale", "repo"),
        ("ma-agents moves its shipped CLI and the workflow does not follow",
         _write("package.json", json.dumps({"bmadRef": {"skillsCli": "1.11.3"}}) + "\n"), "match", "other"),
        ("the ma-agents value cannot be read: the file is gone",
         _delete("package.json"), "match", "other"),
        ("the ma-agents value cannot be read: the file is not JSON",
         _write("package.json", "{ not json\n"), "match", "other"),
        ("the ma-agents value cannot be read: no bmadRef",
         _write("package.json", json.dumps({"name": "ma-agents"}) + "\n"), "match", "other"),
        ("the ma-agents value cannot be read: skillsCli missing",
         _write("package.json", json.dumps({"bmadRef": {"core": "x"}}) + "\n"), "match", "other"),
        ("the ma-agents value is not an exact version",
         _write("package.json", json.dumps({"bmadRef": {"skillsCli": f"^{ours}"}}) + "\n"), "match", "other"),
    )


def run_checks(repo: Path, names: list[str], log, **kw) -> list[str]:
    failed = []
    for name in names:
        fn, label = CHECKS[name]
        problems = fn(repo, **kw)
        if problems:
            failed.append(name)
            log(f"  x {name}: {label}")
            for problem in problems[:20]:
                log(f"      {problem}")
        else:
            log(f"  + {name}: {label}")
    return failed


def scratch_copy(repo: Path, work: Path) -> Path:
    copy = Path(tempfile.mkdtemp(prefix="cli-", dir=work))
    for top in FENCED:
        if (repo / top).is_dir():
            shutil.copytree(repo / top, copy / top,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pptx", "node_modules"))
    for name in FENCED_FILES:
        if (repo / name).is_file():
            shutil.copy2(repo / name, copy / name)
    return copy


# The HTTPS path is the one CI uses, and no file mutant reaches it: these mutate the REF instead, so the
# "unreadable must fail" rule of AC4 is proven on the branch that actually runs in CI.
NET_MUTANTS = (
    ("over the network: the ref does not exist (HTTP 404)", "no-such-ref-for-story-40-9"),
    ("over the network: the ref would leave the repository", "../../bmad-code-org/BMAD-METHOD/main"),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=HERE.parent, help="repository root (default: this repository)")
    parser.add_argument("--package-json", type=Path, default=None,
                        help="ma-agents package.json from a local checkout (default: fetch it from GitHub)")
    parser.add_argument("--ma-agents-ref", default=DEFAULT_REF, help=f"ma-agents ref to read (default: {DEFAULT_REF})")
    parser.add_argument("--mutants", action="store_true", help="also require every mutant to turn its check red")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731
    repo = args.repo.resolve()
    log("\n  Skills CLI: ci.yml SKILLS_CLI against ma-agents bmadRef.skillsCli (Story 40.9)\n")
    try:
        ours, _ = ci_value(repo)
        failed = run_checks(repo, list(CHECKS), log, package_json=args.package_json, ref=args.ma_agents_ref)
    except Prerequisite as error:
        print(f"prerequisite missing: {error}", file=sys.stderr)
        return 2
    green: list[str] = []
    if args.mutants:
        if ours is None:
            log("\n  mutants NOT RUN: SKILLS_CLI is not readable, so there is nothing to mutate. This is a "
                "failure, not a skip.")
            return 1
        else:
            log("\n  mutants (each must turn its check red):")
            work = Path(tempfile.mkdtemp(prefix="test-skills-cli-"))
            try:
                # The mutants compare against a scratch ma-agents package.json holding the real value, so that a
                # mutant of the OTHER repository's file can be applied without touching a checkout and without a
                # second network read per mutant.
                truth, truth_problems = ma_agents_value(args.package_json, args.ma_agents_ref)
                if truth is None:
                    for problem in truth_problems:
                        log(f"  x cannot read the ma-agents value, so the mutants cannot run: {problem}")
                    return 1
                all_mutants = mutants(ours)
                for name, mutate, check, side in all_mutants:
                    copy = scratch_copy(repo, work)
                    other = copy / "ma-agents"
                    other.mkdir(parents=True, exist_ok=True)
                    (other / "package.json").write_text(
                        json.dumps({"bmadRef": {"skillsCli": truth}}, indent=2) + "\n", encoding="utf-8")
                    kw = {"package_json": other / "package.json", "ref": args.ma_agents_ref}
                    if run_checks(copy, [check], lambda s: None, **kw):
                        green.append(name)
                        log(f"  x mutant {name}: {check} red before the mutation (the copy is not clean)")
                        continue
                    try:
                        mutate(other if side == "other" else copy)
                    except AssertionError as error:
                        green.append(name)
                        log(f"  x mutant {name}: {error}")
                        continue
                    sink: list[str] = []
                    if run_checks(copy, [check], sink.append, **kw):
                        log(f"  ok mutant {name}: {check} red ({sink[1].strip()[:160] if len(sink) > 1 else ''})")
                    else:
                        green.append(name)
                        log(f"  x mutant {name}: {check} stayed green")
                    shutil.rmtree(copy, ignore_errors=True)
                for name, bad_ref in NET_MUTANTS:
                    sink: list[str] = []
                    if run_checks(repo, ["match"], sink.append, package_json=None, ref=bad_ref):
                        log(f"  ok mutant {name}: match red ({sink[1].strip()[:160] if len(sink) > 1 else ''})")
                    else:
                        green.append(name)
                        log(f"  x mutant {name}: match stayed green — an unread value must never pass")
            finally:
                shutil.rmtree(work, ignore_errors=True)
    total = len(mutants(ours)) + len(NET_MUTANTS) if ours is not None else 0
    log(f"\n  {len(CHECKS) - len(failed)} of {len(CHECKS)} checks passed"
        + (f"; {total - len(green)} of {total} mutants red" if args.mutants else "") + "\n")
    return 1 if failed or green else 0


if __name__ == "__main__":
    sys.exit(main())
