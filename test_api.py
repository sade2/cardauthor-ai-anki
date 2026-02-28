#!/usr/bin/env python3
"""
test_api.py — Fire a real request at the Card Generator backend.

Useful for verifying the API is reachable and returning valid responses
before involving Anki. Uses the exact same urllib logic as the addon.

Usage:
    python test_api.py
    python test_api.py --url http://localhost:8000
    python test_api.py --types basic
    python test_api.py --types cloze basic --max 5 --difficulty hard
"""

import argparse
import json
import sys
import urllib.error
import urllib.request

DEFAULT_URL = "http://localhost:8000"

SAMPLE_TEXT = (
    "Photosynthesis is the process by which green plants, algae, and some bacteria "
    "convert light energy—usually from the sun—into chemical energy stored as glucose. "
    "This process occurs primarily in the chloroplasts, which contain chlorophyll, the "
    "pigment responsible for capturing light. The overall reaction can be summarised as: "
    "6CO2 + 6H2O + light energy → C6H12O6 + 6O2. Photosynthesis has two main stages: "
    "the light-dependent reactions (which produce ATP and NADPH) and the Calvin cycle "
    "(which uses those products to fix carbon dioxide into glucose)."
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Test the Card Generator backend API."
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="Base URL of the API")
    parser.add_argument(
        "--types",
        nargs="+",
        choices=["basic", "cloze"],
        default=["basic", "cloze"],
        metavar="TYPE",
        help="Card types to request (default: basic cloze)",
    )
    parser.add_argument(
        "--max", type=int, default=3, dest="max_cards", help="Max cards (1-25)"
    )
    parser.add_argument(
        "--difficulty",
        choices=["easy", "standard", "hard"],
        default="standard",
    )
    args = parser.parse_args()

    endpoint = args.url.rstrip("/") + "/v1/generate"
    payload = {
        "text": SAMPLE_TEXT,
        "card_types": args.types,
        "max_cards": args.max_cards,
        "difficulty": args.difficulty,
        "tags": ["test"],
        "strict_mode": True,
    }

    print(f"POST {endpoint}")
    print(f"Body: {json.dumps(payload, indent=2)}\n")

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = resp.status
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code} error:")
        print(exc.read().decode("utf-8", errors="replace"))
        sys.exit(1)
    except urllib.error.URLError as exc:
        print(f"Connection failed: {exc.reason}")
        print(f"\nIs the API running at {args.url}?")
        sys.exit(1)
    except TimeoutError:
        print("Request timed out after 30 seconds.")
        sys.exit(1)

    print(f"HTTP {status} OK\n")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"Response is not valid JSON: {exc}")
        print(raw.decode("utf-8", errors="replace"))
        sys.exit(1)

    # Pretty-print the metadata
    meta = data.get("metadata", {})
    print(data)
    print(f"Cards returned : {meta.get('card_count', '?')}")
    print(f"Stop reason    : {meta.get('stop_reason', '?')}")
    usage = meta.get("usage", {})
    if usage:
        print(f"Tokens used    : {usage.get('total_tokens', '?')} total")
    print()

    # Print each card
    cards = data.get("cards", [])
    for i, card in enumerate(cards, 1):
        kind = card.get("type", "?").upper()
        print(f"--- Card {i} [{kind}] ---")
        if card.get("type") == "basic":
            print(f"  Front: {card.get('front', '')}")
            print(f"  Back : {card.get('back', '')}")
        elif card.get("type") == "cloze":
            print(f"  Sentence  : {card.get('sentence', '')}")
            print(f"  Deletions : {card.get('cloze_deletions', [])}")
        tags = card.get("tags", [])
        if tags:
            print(f"  Tags: {tags}")
        print()

    print("Success — the API is working correctly.")


if __name__ == "__main__":
    main()
