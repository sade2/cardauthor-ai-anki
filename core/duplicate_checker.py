"""
Duplicate detection for the Card Generator addon.

Checks proposed notes against the existing Anki collection before import
so users can decide how to handle them.  Uses Anki's own search query
rather than a full Python scan, so it is fast even on large collections.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, List

if TYPE_CHECKING:
    from anki.collection import Collection
    from anki.notes import Note


def find_duplicates(col: "Collection", notes: List["Note"]) -> List["Note"]:
    """
    Return the subset of *notes* whose first field value already exists
    in the collection (exact match, case-insensitive — same heuristic
    Anki's built-in duplicate warning uses).

    Notes with an empty first field are never considered duplicates.
    """
    duplicates: List["Note"] = []
    for note in notes:
        if not note.fields:
            continue
        first_field = note.fields[0].strip()
        if not first_field:
            continue
        # Escape double-quotes so they don't break the search expression
        escaped = _escape(first_field)
        if col.find_notes(f'"{escaped}"'):
            duplicates.append(note)
    return duplicates


def _escape(text: str) -> str:
    """Escape characters that have special meaning in Anki search strings."""
    return text.replace("\\", "\\\\").replace('"', '\\"')
