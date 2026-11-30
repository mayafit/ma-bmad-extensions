#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Tests of the contract validator's fenced-code exemption (Story 39.6; FR303).

Story 36.4 built `validate_customize.py` to catch an undefined placeholder, because
`render_skill.py` halts a target skill on an undeclared key. Its placeholder check did not tell
prose from a fenced code block, so a brace in a documentation sample read as a placeholder; Story
37.2 worked around that by escaping those braces as `{{ '{' }}`, which is correct output but wrong
source -- it puts Jinja escaping into samples a reader is meant to copy. Story 39.6 exempts fenced
code blocks and takes the escapes back out.

The risk this story carries is loss of coverage, not breakage: an exemption that is too generous
stops catching real undefined placeholders. The mutant set below is what stands in the way, and it
is why these tests were written before the escapes were removed.

Cases: the fence forms (backtick and tilde, longer than three, info strings, indented in a list,
nested-looking inner fences, unterminated, a closing fence with trailing text, an inline-backtick
info string); the decision that an inline span is NOT exempt; that `{diff_output}` stays refused
inside a fence; and the four mutants of the scanner that must each turn a case red.

Usage: uv run --no-cache tools/test_validate_customize.py [--mutants]
Exit: 0 every case passed, 1 a case failed or a mutant stayed green, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
VALIDATOR = HERE / "validate_customize.py"
sys.path.insert(0, str(HERE))


class Prerequisite(RuntimeError):
    """Something this test needs is not available."""


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise Prerequisite(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class FakePlaceholders:
    """Just enough of `Placeholders` for `check_placeholders`, so no BMAD tree is needed."""

    def __init__(self, single: set[str] | None = None, jinja: set[str] | None = None) -> None:
        self.single = single or {"project-root", "output_folder"}
        self.jinja = jinja or {"project_name"}


def findings(v, text: str, *, toml: bool = False, allowed: set[str] | None = None) -> list[str]:
    """Run the placeholder check over `text` and return one string per finding."""
    report = v.Report()
    v.check_placeholders(
        Path("sample.md"), text, allowed or set(), FakePlaceholders(), report, "owner", toml=toml
    )
    return [f"{f.code}:{f.line}:{f.message}" for f in report.findings]


# --------------------------------------------------------------------------------------
# Cases
# --------------------------------------------------------------------------------------


def c_fence_forms(v) -> None:
    """AC1: every fence form exempts the braces inside it."""
    samples = {
        "backtick": "prose\n```\nlogger.info(\"{undefined_one}\")\n```\n",
        "tilde": "prose\n~~~\nvalue = {undefined_two}\n~~~\n",
        "info string": "prose\n```python\nf\"{undefined_three}\"\n```\n",
        "long fence": "prose\n`````\n{undefined_four}\n`````\n",
        "tilde long": "prose\n~~~~~\n{undefined_five}\n~~~~~\n",
        "indented in a list": "- item:\n\n   ```js\n   `${undefined_six}`\n   ```\n",
        "inner shorter fence": "```````\n```\n{undefined_seven}\n```\n```````\n",
    }
    for label, text in samples.items():
        got = findings(v, text)
        assert got == [], f"{label}: a brace inside a fence was reported: {got}"

    # A fence opened and never closed runs to the end of the document rather than throwing.
    got = findings(v, "prose\n```\n{undefined_eight}\nstill inside\n{undefined_nine}\n")
    assert got == [], f"an unterminated fence did not exempt to end of file: {got}"


def c_closing_fence_rules(v) -> None:
    """AC1: a closing fence must match the opener; trailing text does not close a block."""
    # A tilde fence is not closed by backticks.
    text = "~~~\n{inside_a}\n```\n{inside_b}\n~~~\n"
    assert findings(v, text) == [], "a backtick line wrongly closed a tilde fence"

    # A shorter fence does not close a longer one.
    text = "````\n{inside_c}\n```\n{inside_d}\n````\n"
    assert findings(v, text) == [], "a shorter fence wrongly closed a longer one"

    # A closing fence may not carry an info string, so the block stays open.
    text = "```\n{inside_e}\n``` trailing\n{inside_f}\n"
    assert findings(v, text) == [], "a fence line with trailing text wrongly closed the block"


def c_prose_still_reported(v) -> None:
    """AC4: a placeholder OUTSIDE a fence is still a finding."""
    cases = {
        "plain prose": "see {undefined_prose} here\n",
        "after a closed fence": "```\n{fine_inside}\n```\n{undefined_after} in prose\n",
        "before a fence": "{undefined_before}\n```\n{fine_inside}\n```\n",
        "between two fences": "```\na\n```\n{undefined_between}\n```\nb\n```\n",
    }
    for label, text in cases.items():
        got = findings(v, text)
        assert len(got) == 1, f"{label}: expected exactly one finding, got {got}"
        assert "placeholder-undefined" in got[0], f"{label}: wrong finding code: {got}"

    # A fence indented by four spaces is an indented code block, not a fence opener, and the
    # scanner must not treat it as one -- otherwise everything after it would be exempt.
    got = findings(v, "    ```\n{undefined_indented}\n")
    assert len(got) == 1, f"a 4-space-indented fence marker opened a block: {got}"


def c_inline_not_exempt(v) -> None:
    """AC2: the decision, pinned. An inline single-backtick span is NOT exempt."""
    got = findings(v, "set `{undefined_inline}` in the file\n")
    assert len(got) == 1, (
        "an inline code span is deliberately NOT exempt: prose names real placeholders inline "
        f"(`{{project-root}}`), so exempting it would hide a genuine finding. Got: {got}"
    )
    # And a backtick fence whose info string contains a backtick is not a fence at all.
    got = findings(v, "``` `x`\n{undefined_badinfo}\n")
    assert len(got) == 1, f"a backtick info string containing a backtick opened a fence: {got}"


def c_diff_output_still_refused(v) -> None:
    """AC: the exemption covers the placeholder rules only, not the wrong-variable rule."""
    got = findings(v, "```\nuse {diff_output} here\n```\n")
    assert any(f.startswith("diff-output:") for f in got), (
        f"{{diff_output}} must stay refused inside a fence; got {got}"
    )


def c_defined_placeholders_pass(v) -> None:
    """A defined placeholder outside a fence is still fine (no false positive from the change)."""
    assert findings(v, "under {project-root} and {output_folder}\n") == []
    assert findings(v, "{{ project_name }}\n") == []


def c_real_tree_has_no_escapes(v) -> None:
    """AC3: the 37.2 escapes are gone from the shipped skills."""
    offenders = [
        p.relative_to(REPO).as_posix()
        for p in sorted((REPO / "skills").rglob("*.md"))
        if "{{ '{' }}" in p.read_text(encoding="utf-8")
    ]
    assert not offenders, f"the 37.2 brace escapes are still present in: {offenders}"


# AC5: the validator ships in TWO repositories and must not drift. ma-bmad-extensions holds
# `tools/validate_customize.py`; ma-agents holds `scripts/validate_customize.py`. Neither CI can
# see the other repository (the ma-agents gates run air-gapped), so each side pins the SAME
# SHA-256 of the LF-normalised file. A change landed in one copy only turns that side red, and
# updating the pin forces the author to touch both. Both repos checked in at Story 39.6.
VALIDATOR_SHA256 = "5f216835d518518d3aa1e2dca33bef7e814fa587d3391fbc3beca4f33702a3e7"


def c_copies_pinned(v) -> None:
    """AC5: this copy matches the pin the ma-agents copy also asserts."""
    import hashlib

    actual = hashlib.sha256(VALIDATOR.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert actual == VALIDATOR_SHA256, (
        "validate_customize.py no longer matches the cross-repository pin.\n"
        f"  expected {VALIDATOR_SHA256}\n  actual   {actual}\n"
        "If the change is intended, copy this file to ma-agents scripts/validate_customize.py and "
        "update VALIDATOR_SHA256 here AND the same constant in ma-agents "
        "test/customize-contract-v7.test.js, in the same cycle."
    )


CASES = {
    "fence-forms": (c_fence_forms, "AC1 backtick, tilde, long, info string, indented, unterminated"),
    "closing-rules": (c_closing_fence_rules, "AC1 a closing fence must match the opener"),
    "prose-reported": (c_prose_still_reported, "AC4 a placeholder outside a fence is still a finding"),
    "inline-not-exempt": (c_inline_not_exempt, "AC2 an inline span is deliberately not exempt"),
    "diff-output": (c_diff_output_still_refused, "{diff_output} stays refused inside a fence"),
    "defined-pass": (c_defined_placeholders_pass, "a defined placeholder is still accepted"),
    "no-escapes-left": (c_real_tree_has_no_escapes, "AC3 no {{ '{' }} escape remains in skills/"),
    "copies-pinned": (c_copies_pinned, "AC5 both repositories' copies match one pinned SHA-256"),
}

# (name, old, new, the case that must turn red)
MUTANTS = (
    ("fence-never-opens", 'char, length = match.group("fence")[0], len(match.group("fence"))',
     'char, length = "", 0', "fence-forms"),
    ("fence-exempts-everything", "        if number in exempt:", "        if number not in exempt:",
     "prose-reported"),
    ("closing-ignores-char", 'if match and match.group("fence")[0] == char and len(match.group("fence")) >= length:',
     "if match:", "closing-rules"),
    ("indent-unbounded", r'^(?P<indent> {0,3})(?P<fence>`{3,}|~{3,})(?P<info>.*)$',
     r'^(?P<indent> *)(?P<fence>`{3,}|~{3,})(?P<info>.*)$', "prose-reported"),
)


def run_cases(v, names: list[str], log) -> list[str]:
    failed = []
    for name in names:
        fn, label = CASES[name]
        start = time.monotonic()
        try:
            fn(v)
        except Exception:  # noqa: BLE001 - report every failure and keep going
            failed.append(name)
            log(f"  x {name}: {label}")
            log("    " + " | ".join(traceback.format_exc().strip().splitlines()[-3:])[-900:])
            continue
        log(f"  + {name}: {label} ({time.monotonic() - start:.1f}s)")
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mutants", action="store_true", help="also run every mutant of the scanner")
    parser.add_argument("--case", action="append", default=[], choices=sorted(CASES))
    args = parser.parse_args(argv)

    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731

    if not VALIDATOR.is_file():
        print(f"prerequisite: {VALIDATOR} not found", file=sys.stderr)
        return 2

    names = args.case or list(CASES)
    validator = load(VALIDATOR, "validate_customize_under_test")
    log(f"\n  validator fence exemption: {len(names)} case(s)\n")
    failed = run_cases(validator, names, log)

    red = 0
    if args.mutants:
        source = VALIDATOR.read_text(encoding="utf-8")
        work = Path(tempfile.mkdtemp(prefix="test-validate-customize-"))
        try:
            for name, old, new, case in MUTANTS:
                if old not in source:
                    log(f"  x mutant {name}: its anchor is no longer in the source; update the mutant")
                    failed.append(f"mutant:{name}")
                    continue
                path = work / f"{name}.py"
                path.write_text(source.replace(old, new, 1), encoding="utf-8")
                mutated = load(path, f"validate_customize_mutant_{name.replace('-', '_')}")
                if run_cases(mutated, [case], lambda _s: None):
                    red += 1
                    log(f"  ok mutant {name}: {case} red")
                else:
                    log(f"  x mutant {name}: {case} stayed GREEN -- the exemption is not covered here")
                    failed.append(f"mutant:{name}")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    total = len(names)
    tail = f"; {red} of {len(MUTANTS)} mutants red" if args.mutants else ""
    log(f"\n  {total - len([f for f in failed if not f.startswith('mutant:')])} passed, "
        f"{len([f for f in failed if not f.startswith('mutant:')])} failed{tail}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
