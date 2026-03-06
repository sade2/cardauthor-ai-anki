"""
Local model client for OpenAI-compatible endpoints (Ollama, LM Studio, etc.).

Sends a chat completion request with a structured system prompt that instructs
the model to return JSON matching the Card Generator API response schema.
Parses choices[0].message.content and falls back to regex-based JSON
extraction before raising MalformedResponseError.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Dict, List

from .api_client import ApiError, MalformedResponseError, NetworkError
from .models import GenerateRequest, ApiResponse, api_response_from_dict


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a flashcard generation assistant. Given a body of study text you
produce Anki-ready flashcards and return them as a single JSON object.

IMPORTANT: Your entire response must be valid JSON — no markdown, no code
fences, no commentary before or after the JSON.

Required JSON shape:
{
  "cards": [
    {
      "type": "basic",
      "front": "<question text>",
      "back": "<answer text>",
      "tags": []
    },
    {
      "type": "cloze",
      "sentence": "<full sentence containing key terms>",
      "cloze_deletions": ["<term1>", "<term2>"],
      "tags": []
    }
  ],
  "metadata": {
    "card_count": <integer matching len(cards)>,
    "usage": {
      "input_tokens": 0,
      "output_tokens": 0,
      "total_tokens": 0,
      "cache_read_tokens": 0,
      "cache_write_tokens": 0
    },
    "metrics": {"latency_ms": 0},
    "stop_reason": "local_model"
  }
}

Rules:
- Only include card types that are explicitly requested (basic, cloze, or both).
- Do not exceed the requested maximum number of cards.
- Difficulty "easy" = simple recall, "standard" = moderate depth,
  "hard" = nuanced, precise, or conceptual.
- cloze_deletions must be substrings that appear verbatim in the sentence.
- Return ONLY the JSON object — nothing else.
"""


def _build_user_prompt(request: GenerateRequest) -> str:
    parts: List[str] = [
        f"Text to study:\n{request.text}\n",
        f"Card types requested: {', '.join(request.card_types)}",
        f"Maximum cards: {request.max_cards}",
        f"Difficulty: {request.difficulty}",
    ]
    if request.tags:
        parts.append(f"Apply these tags to every card: {', '.join(request.tags)}")
    if request.language and request.language != "en":
        parts.append(f"Generate cards in language: {request.language}")
    if request.style and request.style != "concise":
        parts.append(f"Card style: {request.style}")
    if request.focus_topics:
        parts.append(f"Focus on these topics: {', '.join(request.focus_topics)}")
    if request.context:
        parts.append(f"Additional context: {request.context}")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# JSON extraction
# ---------------------------------------------------------------------------

def _extract_json(text: str) -> dict:
    """
    Attempt to extract a JSON object from text that may contain surrounding
    prose or markdown code fences.  Tries three strategies in order:
      1. Direct parse of the stripped text.
      2. Strip markdown fences then parse.
      3. Find the first {...} block and parse that.
    """
    text = text.strip()

    # Strategy 1: direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Strategy 2: strip markdown code fences
    stripped = re.sub(r"^```(?:json)?\s*", "", text, flags=re.MULTILINE)
    stripped = re.sub(r"\s*```$", "", stripped, flags=re.MULTILINE).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    # Strategy 3: find the outermost {...} block
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    raise MalformedResponseError(
        "Could not extract valid JSON from model response. "
        f"First 500 chars: {text[:500]!r}"
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate(
    base_url: str,
    model: str,
    request: GenerateRequest,
    timeout: int = 120,
) -> ApiResponse:
    """
    POST a chat completion request to an OpenAI-compatible local endpoint
    and parse the model's JSON output into an ApiResponse.

    base_url should include the /v1 prefix
    (e.g. "http://localhost:11434/v1" for Ollama).

    Raises:
        ApiError: if the server returns a non-2xx status.
        NetworkError: on connection / timeout failures.
        MalformedResponseError: if the response can't be parsed.
    """
    url = base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_prompt(request)},
        ],
        "temperature": 0.3,
        "stream": False,
    }).encode("utf-8")

    headers: Dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ApiError(exc.code, detail) from exc
    except urllib.error.URLError as exc:
        raise NetworkError(str(exc.reason)) from exc
    except TimeoutError as exc:
        raise NetworkError("Request timed out") from exc

    try:
        outer = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MalformedResponseError(f"Invalid JSON from local model server: {exc}") from exc

    # Extract text content from the chat completion envelope
    try:
        content: str = outer["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise MalformedResponseError(
            f"Unexpected chat completion response shape: {exc}"
        ) from exc

    # Parse the model's content as our API schema
    data = _extract_json(content)
    try:
        return api_response_from_dict(data)
    except (KeyError, ValueError, TypeError) as exc:
        raise MalformedResponseError(
            f"Model JSON did not match expected schema: {exc}"
        ) from exc


def list_models(base_url: str, timeout: int = 10) -> List[str]:
    """
    Return a list of available model names from an OpenAI-compatible endpoint.
    Uses GET /models.  Returns an empty list on any failure (best-effort).
    """
    url = base_url.rstrip("/") + "/models"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
        return [m["id"] for m in data.get("data", []) if "id" in m]
    except Exception:
        return []
