"""
Smoke-mode mock API response generator.

Used only during local development (deployed via `python deploy.py --smoke`).
Never active in production — guarded by the `smoke_mode` config flag.

The mock generates plausible cards based on the actual request parameters
(card_types, max_cards, tags) so the full UI flow can be exercised without
a running backend.
"""

from __future__ import annotations

import itertools
from typing import List

from .models import (
    ApiResponse,
    BasicCard,
    ClozeCard,
    CardResult,
    GenerateRequest,
    UsageStats,
)

# ---------------------------------------------------------------------------
# Sample card pool — cycled through to fill max_cards
# ---------------------------------------------------------------------------

_BASIC_POOL: List[tuple[str, str]] = [
    (
        "What is the powerhouse of the cell?",
        "The mitochondria.",
    ),
    (
        "What does Newton's second law of motion state?",
        "Force equals mass times acceleration (F = ma).",
    ),
    (
        "What is the chemical symbol for gold?",
        "Au",
    ),
    (
        "Who wrote 'Pride and Prejudice'?",
        "Jane Austen.",
    ),
    (
        "What is the speed of light in a vacuum?",
        "Approximately 299,792,458 metres per second.",
    ),
    (
        "What does DNA stand for?",
        "Deoxyribonucleic acid.",
    ),
    (
        "What is the Pythagorean theorem?",
        "In a right triangle, a² + b² = c², where c is the hypotenuse.",
    ),
    (
        "What year did the Berlin Wall fall?",
        "1989.",
    ),
]

_CLOZE_POOL: List[tuple[str, List[str]]] = [
    (
        "The mitochondria is known as the powerhouse of the cell.",
        ["mitochondria", "powerhouse"],
    ),
    (
        "DNA stands for deoxyribonucleic acid and carries genetic information.",
        ["deoxyribonucleic acid", "genetic information"],
    ),
    (
        "Newton's second law states that force equals mass times acceleration.",
        ["force", "mass", "acceleration"],
    ),
    (
        "The speed of light in a vacuum is approximately 299,792,458 metres per second.",
        ["299,792,458"],
    ),
    (
        "Jane Austen published Pride and Prejudice in 1813.",
        ["Jane Austen", "1813"],
    ),
    (
        "The Berlin Wall fell in 1989, marking the end of the Cold War era in Europe.",
        ["1989", "Cold War"],
    ),
    (
        "The Pythagorean theorem relates the sides of a right triangle: a² + b² = c².",
        ["right triangle", "c²"],
    ),
    (
        "Photosynthesis converts light energy into chemical energy stored in glucose.",
        ["light energy", "chemical energy", "glucose"],
    ),
]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_mock_response(request: GenerateRequest) -> ApiResponse:
    """
    Return a fake ApiResponse that mirrors what the real backend would return,
    based on the request's card_types, max_cards, and tags.
    """
    cards: List[CardResult] = _build_cards(request)

    usage = UsageStats(
        input_tokens=len(request.text) // 4,
        output_tokens=120 * len(cards),
        total_tokens=len(request.text) // 4 + 120 * len(cards),
        cache_read_tokens=0,
        cache_write_tokens=0,
    )

    return ApiResponse(
        cards=cards,
        card_count=len(cards),
        usage=usage,
        latency_ms=42,
        stop_reason="smoke_mode",
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _build_cards(request: GenerateRequest) -> List[CardResult]:
    want_basic = "basic" in request.card_types
    want_cloze = "cloze" in request.card_types
    limit = request.max_cards
    tags = list(request.tags)

    cards: List[CardResult] = []

    if want_basic and want_cloze:
        # Interleave basic and cloze cards
        basic_iter = itertools.cycle(_BASIC_POOL)
        cloze_iter = itertools.cycle(_CLOZE_POOL)
        for i in range(limit):
            if i % 2 == 0:
                q, a = next(basic_iter)
                cards.append(BasicCard(type="basic", question=q, answer=a, tags=tags))
            else:
                sentence, deletions = next(cloze_iter)
                cards.append(
                    ClozeCard(
                        type="cloze",
                        sentence=sentence,
                        cloze_deletions=deletions,
                        tags=tags,
                    )
                )
    elif want_basic:
        for q, a in itertools.islice(itertools.cycle(_BASIC_POOL), limit):
            cards.append(BasicCard(type="basic", question=q, answer=a, tags=tags))
    elif want_cloze:
        for sentence, deletions in itertools.islice(itertools.cycle(_CLOZE_POOL), limit):
            cards.append(
                ClozeCard(
                    type="cloze",
                    sentence=sentence,
                    cloze_deletions=deletions,
                    tags=tags,
                )
            )

    return cards
