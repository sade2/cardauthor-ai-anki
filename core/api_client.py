"""
HTTP client for the Card Generator backend.

Uses only the Python standard library (urllib + json) so no third-party
packages are required beyond what Anki already bundles.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Dict, Optional

from .models import GenerateRequest, ApiResponse, api_response_from_dict


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class ApiError(Exception):
    """The server returned a non-2xx HTTP status."""
    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"API error {status_code}: {detail}")


class NetworkError(Exception):
    """A network-level failure (DNS, connection refused, timeout, etc.)."""


class MalformedResponseError(Exception):
    """The server returned a response that couldn't be parsed."""


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

def generate(
    base_url: str,
    request: GenerateRequest,
    timeout: int = 30,
    extra_headers: Optional[Dict[str, str]] = None,
) -> ApiResponse:
    """
    POST the generation request to the backend and return a parsed ApiResponse.

    Raises:
        ApiError: if the server returns a non-2xx status.
        NetworkError: on connection / timeout failures.
        MalformedResponseError: if the response body isn't valid JSON or
            doesn't match the expected schema.
    """
    url = base_url.rstrip("/") + "/v1/generate"
    payload = json.dumps(request.to_dict()).encode("utf-8")

    headers: Dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
    if extra_headers:
        headers.update(extra_headers)

    req = urllib.request.Request(
        url,
        data=payload,
        headers=headers,
        method="POST",
    )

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
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MalformedResponseError(f"Invalid JSON from server: {exc}") from exc

    try:
        return api_response_from_dict(data)
    except (KeyError, ValueError, TypeError) as exc:
        raise MalformedResponseError(
            f"Unexpected response shape: {exc}"
        ) from exc
