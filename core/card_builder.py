"""
Converts API response cards into Anki Note objects ready for import.

This module is the bridge between the API's card format and Anki's internal
data model. It handles:
  - Cloze syntax conversion  (sentence + deletions → {{c1::...}} markup)
  - Field-name discovery     (works with any user-defined note type)
  - Tag normalisation        (spaces → underscores, deduplication)
"""

from __future__ import annotations

import re
from typing import List, Optional, TYPE_CHECKING

from .models import BasicCard, ClozeCard, CardResult

if TYPE_CHECKING:
    from anki.notes import Note
    from anki.models import NotetypeDict


# ---------------------------------------------------------------------------
# Cloze conversion helpers
# ---------------------------------------------------------------------------

def cloze_to_anki(sentence: str, deletions: List[str]) -> str:
    """
    Convert a plain sentence and a list of deletion phrases to Anki cloze markup.

    Example:
        sentence   = "The capital of France is Paris."
        deletions  = ["France", "Paris"]
        → "The capital of {{c1::France}} is {{c2::Paris}}."

    Each deletion is replaced at its first (remaining) occurrence in the sentence,
    case-sensitively. Deletions not found in the sentence are silently skipped.
    """
    result = sentence
    counter = 1
    for deletion in deletions:
        # Escape special regex characters in the deletion phrase
        pattern = re.escape(deletion)
        replacement = "{{{{c{n}::{text}}}}}".format(n=counter, text=deletion)
        new_result, n_subs = re.subn(pattern, replacement, result, count=1)
        if n_subs:
            result = new_result
            counter += 1
    return result


# ---------------------------------------------------------------------------
# Note-type introspection helpers
# ---------------------------------------------------------------------------

def _find_cloze_field(notetype: "NotetypeDict") -> Optional[str]:
    """
    Return the name of the field referenced by {{cloze:FieldName}} in the
    note type's templates, or None if not found.
    """
    for tmpl in notetype.get("tmpls", []):
        match = re.search(r"\{\{cloze:([^}]+)\}\}", tmpl.get("qfmt", ""))
        if match:
            return match.group(1)
    return None


def _field_names(notetype: "NotetypeDict") -> List[str]:
    """Return ordered field names for a note type."""
    return [f["name"] for f in notetype.get("flds", [])]


# ---------------------------------------------------------------------------
# Tag helpers
# ---------------------------------------------------------------------------

def _normalise_tags(tags: List[str]) -> List[str]:
    """
    Anki tags must not contain spaces. Replace spaces with underscores and
    deduplicate while preserving order.
    """
    seen = set()
    result = []
    for tag in tags:
        normalised = tag.strip().replace(" ", "_")
        if normalised and normalised not in seen:
            seen.add(normalised)
            result.append(normalised)
    return result


def merge_tags(api_tags: List[str], user_tags: List[str]) -> List[str]:
    """Combine API-returned tags and user-specified tags, deduplicating."""
    return _normalise_tags(api_tags + user_tags)


# ---------------------------------------------------------------------------
# Note builders
# ---------------------------------------------------------------------------

def build_basic_note(
    card: BasicCard,
    notetype: "NotetypeDict",
    deck_id: int,
    extra_tags: List[str],
) -> "Note":
    """Build an Anki Note from a BasicCard using the first two fields."""
    from aqt import mw

    note = mw.col.new_note(notetype)
    fields = _field_names(notetype)

    if len(fields) >= 1:
        note[fields[0]] = card.question
    if len(fields) >= 2:
        note[fields[1]] = card.answer

    note.tags = merge_tags(card.tags, extra_tags)
    return note


def build_cloze_note(
    card: ClozeCard,
    notetype: "NotetypeDict",
    deck_id: int,
    extra_tags: List[str],
) -> "Note":
    """Build an Anki Note from a ClozeCard, filling the cloze field."""
    from aqt import mw

    note = mw.col.new_note(notetype)

    cloze_field = _find_cloze_field(notetype)
    if cloze_field is None:
        # Fall back to the first field if template introspection fails
        fields = _field_names(notetype)
        cloze_field = fields[0] if fields else "Text"

    note[cloze_field] = cloze_to_anki(card.sentence, card.cloze_deletions)
    note.tags = merge_tags(card.tags, extra_tags)
    return note


def build_note(
    card: CardResult,
    notetype: "NotetypeDict",
    deck_id: int,
    extra_tags: List[str],
) -> "Note":
    """Dispatch to the correct builder based on card type."""
    if card.type == "basic":
        return build_basic_note(card, notetype, deck_id, extra_tags)
    elif card.type == "cloze":
        return build_cloze_note(card, notetype, deck_id, extra_tags)
    else:
        raise ValueError(f"Unknown card type: {card.type!r}")
