"""Forgotten characters: what a SavedVariables file may still say about them (SPEC §3.5 POST /api/forget_character, S30).

A character forgotten on the dashboard (renamed or deleted) keeps its old record in the addon's file. While the
forget mark stands, every section of that id is skipped, so the stale record can't bring it back; a later login,
the file's character updated after the forget, brings it back. Pure: data in, data out.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from ahsync.state import savedvars as sv

FORGOTTEN_PREFIX = "forgotten_character:"     # meta name prefix; value: the forget time, UTC ms


def drop_forgotten(data: sv.AHProfitData, forgotten: Mapping[str, int]) -> tuple[sv.AHProfitData, frozenset[str]]:
    """The file without its forgotten characters, and the forgotten characters it brings back (S30).

    Args:
        data: The parsed file.
        forgotten: Character id -> when it was forgotten, UTC ms.

    Returns:
        (the file with every section of each still-forgotten id left out, the ids whose character record in the
        file was updated after their forget time: a later login, so they are read as usual and their mark goes).
    """
    back = frozenset(c.char_id for c in data.characters
                     if c.char_id in forgotten and c.updated_ms > forgotten[c.char_id])
    gone = set(forgotten) - back
    if not gone:
        return data, back

    def keep(rows: tuple) -> tuple:
        """Rows of characters not forgotten.

        Args:
            rows: Records with a char_id.

        Returns:
            The rows whose char_id is not a still-forgotten id, in order.
        """
        return tuple(r for r in rows if r.char_id not in gone)
    return replace(data, characters=keep(data.characters), professions=keep(data.professions),
                   known_recipes=keep(data.known_recipes), inventories=keep(data.inventories),
                   own_auctions=keep(data.own_auctions), scans=keep(data.scans), events=keep(data.events),
                   rejected=keep(data.rejected), cooldowns=keep(data.cooldowns),
                   equipment=keep(data.equipment),
                   reserves=None if data.reserves is None else keep(data.reserves),
                   reserves_set_aside=tuple(c for c in data.reserves_set_aside if c not in gone)), back
