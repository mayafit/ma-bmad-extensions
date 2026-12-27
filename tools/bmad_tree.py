#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Paths into the pinned BMAD-METHOD tree, grouped layout (Story 40.6; Decision P5-13.1).

From BMAD v7.2.0 the upstream tree is grouped, one folder per module: `skills/<module>/<skill>/`. Every tool
of this repository that reads the upstream tree by a skill's path reads it through this file, so the layout is
written down once. (`tools/validate_customize.py` and ma-agents' wheelhouse builder find skills by searching
the tree for `SKILL.md`, which holds for either layout.) Installed skills are unaffected: a project still installs every skill side by side in one flat folder
(`.claude/skills/<skill>/`); only code that reads the upstream tree uses these helpers.

`HOME` names the module folder of each upstream skill or record a tool here reads by name. `skill_dir`
resolves a name through it and refuses a skill that is not where `HOME` says, so a layout change upstream
fails loudly instead of resolving to a wrong folder. A name outside `HOME` is looked up across the modules
and must occur exactly once. `tools/test_pin.py` fences the flat paths out of `tools/` and `.github/`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

CORE_TOOLS = "core-tools"
METHOD = "method"

HOME: dict[str, str] = {
    "bmod-core-tools": CORE_TOOLS,
    "bmad": CORE_TOOLS,
    "bmad-facilitate": CORE_TOOLS,
    "bmod-method": METHOD,
    "bmad-agent-po": METHOD,
    # Amelia, the developer agent ma-ops and ma-atlassian require from v7.3.0 (Story 41.1).
    "bmad-agent-dev": METHOD,
    "bmad-build": METHOD,
    "bmad-build-auto": METHOD,
    "bmad-code-review": METHOD,
    "bmad-retrospective": METHOD,
    "bmad-project-context": METHOD,
}


class LayoutError(FileNotFoundError):
    """The tree does not hold a skill where the grouped layout puts it."""


def skills_root(tree: Path) -> Path:
    """`<tree>/skills/`, the folder that holds the module folders."""
    return tree / "skills"


def modules(tree: Path) -> list[Path]:
    """Every module folder under `<tree>/skills/`."""
    root = skills_root(tree)
    if not root.is_dir():
        raise LayoutError(f"{tree} holds no skills/ folder; pass the BMAD-METHOD checkout")
    return sorted(p for p in root.iterdir() if p.is_dir())


def skill_dirs(tree: Path) -> Iterator[Path]:
    """Every skill or record folder of the tree, `<tree>/skills/<module>/<name>/`, sorted by module then name.

    A folder counts when it holds a `SKILL.md` (a skill) or a `bmod.toml` (a module record); a module folder that
    is itself a skill (a flat layout) is refused, so a mixed tree fails loudly instead of yielding its subfolders.
    """
    for module in modules(tree):
        if (module / "SKILL.md").is_file():
            raise LayoutError(f"{tree}: skills/{module.name}/ is a skill, not a module folder (flat layout; BMAD v7.2.0 is grouped)")
        yield from sorted(p for p in module.iterdir() if p.is_dir() and ((p / "SKILL.md").is_file() or (p / "bmod.toml").is_file()))


def skill_dir(tree: Path, name: str) -> Path:
    """The folder of the upstream skill or record `name`, `<tree>/skills/<module>/<name>`."""
    if name in HOME:
        path = skills_root(tree) / HOME[name] / name
        if not path.is_dir():
            raise LayoutError(f"{tree} does not hold {name} at skills/{HOME[name]}/{name} (grouped layout, BMAD v7.2.0)")
        return path
    hits = [p for p in skill_dirs(tree) if p.name == name]
    if len(hits) != 1:
        where = ", ".join(p.relative_to(tree).as_posix() for p in hits) or "nowhere"
        raise LayoutError(f"{tree}: {name} must occur once under skills/<module>/, found {where}")
    return hits[0]


def bmad_script(tree: Path, script: str) -> Path:
    """A script of the upstream `bmad` skill (`setup.py`, `config_utils.py`, `validate_manifests.py`, ...)."""
    return skill_dir(tree, "bmad") / "scripts" / script


def method_script(tree: Path, script: str) -> Path:
    """A script of the `method` module record (`tickets.py`, `frontmatter.py`, `spec_lint.py`).

    At BMAD v7.2.0 `tickets.py` is no longer a script of `bmad-agent-po`: it ships in the `bmod-method` record,
    and setup installs it as `{project-root}/_bmad/method/scripts/tickets.py`.
    """
    return skill_dir(tree, "bmod-method") / "scripts" / script


def has_file(tree: Path, name: str, *rel: str) -> bool:
    """The skill `name` is where the grouped layout puts it and holds the file `rel`."""
    try:
        return skill_dir(tree, name).joinpath(*rel).is_file()
    except LayoutError:
        return False


def is_tree(tree: Path) -> bool:
    """The tree has the grouped layout this repository is pinned to: `skills/core-tools/bmad/scripts/setup.py`."""
    return has_file(tree, "bmad", "scripts", "setup.py")
