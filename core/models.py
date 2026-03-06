"""
Data models for the Card Generator addon.

These are plain Python dataclasses with no dependency on Anki or Qt,
making them independently testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal, Union


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------

@dataclass
class GenerateRequest:
    text: str
    card_types: List[Literal["cloze", "basic"]]
    max_cards: int
    difficulty: Literal["easy", "standard", "hard"] = "standard"
    tags: List[str] = field(default_factory=list)
    strict_mode: bool = True

    # Optional Tier-3 fields — omitted from to_dict() when at their defaults
    # so older backends that reject unknown keys continue to work.
    language: str = "en"
    style: Literal["concise", "detailed", "socratic"] = "concise"
    focus_topics: List[str] = field(default_factory=list)
    context: str = ""

    def to_dict(self) -> dict:
        d: dict = {
            "text": self.text,
            "card_types": self.card_types,
            "max_cards": self.max_cards,
            "difficulty": self.difficulty,
            "tags": self.tags,
            "strict_mode": self.strict_mode,
        }
        # Only include optional fields when they differ from defaults
        if self.language and self.language != "en":
            d["language"] = self.language
        if self.style and self.style != "concise":
            d["style"] = self.style
        if self.focus_topics:
            d["focus_topics"] = self.focus_topics
        if self.context:
            d["context"] = self.context
        return d


# ---------------------------------------------------------------------------
# Response — individual cards
# ---------------------------------------------------------------------------

@dataclass
class ClozeCard:
    type: Literal["cloze"]
    sentence: str
    cloze_deletions: List[str]
    tags: List[str]


@dataclass
class BasicCard:
    type: Literal["basic"]
    front: str
    back: str
    tags: List[str]


@dataclass
class EditedClozeCard:
    """
    Stand-in for a ClozeCard whose {{c1::...}} markup has already been
    applied by the card editor (cloze_deletions are no longer needed).
    Used exclusively by the review dialog after the user edits cloze text.
    """
    cloze_text: str
    tags: List[str]
    type: str = "cloze"


# Union type for cards that come straight from the API
CardResult = Union[ClozeCard, BasicCard]

# Union type for cards as they exist in the review dialog
# (may have been edited into an EditedClozeCard)
ReviewCard = Union[ClozeCard, BasicCard, EditedClozeCard]


def card_from_dict(data: dict) -> CardResult:
    """Parse a single card dict from the API response."""
    card_type = data.get("type")
    if card_type == "basic":
        return BasicCard(
            type="basic",
            front=data["front"],
            back=data["back"],
            tags=data.get("tags", []),
        )
    elif card_type == "cloze":
        return ClozeCard(
            type="cloze",
            sentence=data["sentence"],
            cloze_deletions=data.get("cloze_deletions", []),
            tags=data.get("tags", []),
        )
    else:
        raise ValueError(f"Unknown card type: {card_type!r}")


# ---------------------------------------------------------------------------
# Response — metadata
# ---------------------------------------------------------------------------

@dataclass
class UsageStats:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


@dataclass
class ApiResponse:
    cards: List[CardResult]
    card_count: int
    usage: UsageStats
    latency_ms: int
    stop_reason: str


def api_response_from_dict(data: dict) -> ApiResponse:
    """Parse the full API response dict."""
    cards = [card_from_dict(c) for c in data.get("cards", [])]
    meta = data.get("metadata", {})
    usage_raw = meta.get("usage", {})
    usage = UsageStats(
        input_tokens=usage_raw.get("input_tokens", 0),
        output_tokens=usage_raw.get("output_tokens", 0),
        total_tokens=usage_raw.get("total_tokens", 0),
        cache_read_tokens=usage_raw.get("cache_read_tokens", 0),
        cache_write_tokens=usage_raw.get("cache_write_tokens", 0),
    )
    return ApiResponse(
        cards=cards,
        card_count=meta.get("card_count", len(cards)),
        usage=usage,
        latency_ms=meta.get("metrics", {}).get("latency_ms", 0),
        stop_reason=meta.get("stop_reason", ""),
    )
