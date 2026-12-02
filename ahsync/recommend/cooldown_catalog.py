"""The cooldown catalog file, read for the Cooldowns page and the planner (SPEC §3.4F.1, §3.4F.10).

Split from recommend/cooldowns_page.py so the Craft page and the plan can read it without importing the
Cooldowns page (which imports the Gathering and Inventory pages, which import the Craft page's module).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ahsync.engine.cooldowns import CooldownRecipe, catalog

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "cooldown_catalog.json"


def read_catalog(path: Path = CATALOG_PATH) -> tuple[list[Any], int | None, str]:
    """Read the catalog data file's rows and version (SPEC §3.4F.1).

    Args:
        path: The JSON file: {"_comment", "version", "recipes": [...]}.

    Returns:
        (its "recipes" rows, its version, "") or ([], None, why it couldn't be read). A version that
        isn't a positive int is None.
    """
    unread = "cooldown catalog not read ({}): the Cooldowns page is empty"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        rows = document["recipes"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [], None, unread.format(type(error).__name__)
    if not isinstance(rows, list):
        return [], None, unread.format("no recipes list")
    version = document.get("version")
    return rows, version if isinstance(version, int) and not isinstance(version, bool) and version > 0 else None, ""


def catalog_by_spell(path: Path = CATALOG_PATH) -> dict[int, CooldownRecipe]:
    """The catalog's valid rows by spell, for the planner (SPEC §3.4F.10); no Status line (load_catalog sets it).

    Args:
        path: The catalog file.

    Returns:
        Spell id -> row; empty when the file can't be read (the planner then applies no cooldown, as before).
    """
    rows, _version, _unread = read_catalog(path)
    return {r.spell: r for r in catalog(rows)[0]}
