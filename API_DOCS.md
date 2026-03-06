# Card Generator — Backend API Specification

This document is the authoritative contract between the Anki addon (client)
and the Card Generator backend (server).  All new endpoints must be
implemented to these specs before the corresponding addon feature is enabled.

---

## Base URL

The base URL is user-configurable (default `http://localhost:8000`).
All paths below are relative to that base.

## Authentication

When the user has configured an API key, the addon sends:
```
Authorization: Bearer <api_key>
```
Endpoints that require authentication should return **401** if the key is
missing or invalid.  Endpoints that don't require authentication should
ignore the header.

---

## Endpoints

### 1. `GET /v1/health`

**Purpose:** Settings dialog "Test Connection" button — verifies the server
is reachable and returns its version.

**Authentication:** Not required.

**Request:** None.

**Response `200 OK`:**
```json
{
  "status": "ok",
  "version": "1.2.3"
}
```

**Error responses:** Standard HTTP errors (5xx) if the server is unhealthy.

---

### 2. `POST /v1/generate`

**Purpose:** Core card generation.  Accepts a body of study text and returns
Anki-ready flashcards.

**Authentication:** Optional (used for rate-limiting / quota when provided).

**Request body (JSON):**
```json
{
  "text":       "<string, 50–15000 chars>",
  "card_types": ["basic", "cloze"],
  "max_cards":  10,
  "difficulty": "standard",
  "tags":       ["history", "chapter3"],
  "strict_mode": true,

  // Optional — may be absent; must be handled gracefully if unknown
  "language":     "en",
  "style":        "concise",
  "focus_topics": ["photosynthesis", "ATP"],
  "context":      "Extra instructions for the model (≤ 2000 chars)"
}
```

| Field | Type | Required | Constraints |
|---|---|---|---|
| `text` | string | ✓ | 50–15,000 chars |
| `card_types` | `["basic"\|"cloze"]` | ✓ | ≥ 1 item |
| `max_cards` | int | ✓ | 1–25 |
| `difficulty` | `"easy"\|"standard"\|"hard"` | ✓ | — |
| `tags` | string[] | — | default `[]` |
| `strict_mode` | bool | — | default `true` |
| `language` | string | — | ISO 639-1 code, default `"en"` |
| `style` | `"concise"\|"detailed"\|"socratic"` | — | default `"concise"` |
| `focus_topics` | string[] | — | default `[]` |
| `context` | string | — | max 2,000 chars, default `""` |

**Response `200 OK`:**
```json
{
  "cards": [
    {
      "type": "basic",
      "front": "What is the powerhouse of the cell?",
      "back": "The mitochondria.",
      "tags": ["biology"]
    },
    {
      "type": "cloze",
      "sentence": "The mitochondria is the powerhouse of the cell.",
      "cloze_deletions": ["mitochondria", "powerhouse"],
      "tags": ["biology"]
    }
  ],
  "metadata": {
    "card_count": 2,
    "usage": {
      "input_tokens": 120,
      "output_tokens": 85,
      "total_tokens": 205,
      "cache_read_tokens": 0,
      "cache_write_tokens": 0
    },
    "metrics": {
      "latency_ms": 1240
    },
    "stop_reason": "max_tokens"
  }
}
```

**Error responses:**
| Code | Meaning |
|---|---|
| 400 | Validation error (malformed body, text too short/long, etc.) |
| 401 | Invalid or missing API key |
| 422 | Unprocessable entity (FastAPI validation error) |
| 429 | Quota exceeded |
| 500 | Internal server error |

---

### 3. `GET /v1/account`

**Purpose:** Displays the user's account tier, API usage this period, and
quota limits in the Settings dialog.

**Authentication:** Required (`Authorization: Bearer <key>`).

**Request:** None.

**Response `200 OK`:**
```json
{
  "email": "user@example.com",
  "tier": "pro",
  "usage_this_period": {
    "requests": 42,
    "tokens": 18500
  },
  "limits": {
    "requests_per_period": 500,
    "tokens_per_period": 500000
  },
  "period_resets_at": "2026-04-01T00:00:00Z"
}
```

**Error responses:**
| Code | Meaning |
|---|---|
| 401 | Invalid or missing API key |
| 404 | No account found for this key |

> **Note:** This endpoint is not yet consumed by the addon.  It is spec'd
> here so the backend can be implemented ahead of the account UI (Tier 2.2).

---

### 4. `POST /v1/extract`

**Purpose:** Server-side PDF text extraction.  The addon sends a PDF file
and receives the plain text it contains.

**Authentication:** Optional.

**Request:** `multipart/form-data` with a single field `file` containing
the PDF binary.

**Response `200 OK`:**
```json
{
  "text": "<extracted plain text>",
  "page_count": 12,
  "char_count": 8432
}
```

**Error responses:**
| Code | Meaning |
|---|---|
| 400 | Not a valid PDF, or file is empty |
| 413 | File too large (server-defined limit) |
| 422 | Missing `file` field |

> **Note:** This endpoint is for the planned PDF tab (Tier 3.4).  URL
> scraping is handled client-side using stdlib `urllib` + `html.parser`,
> so no server endpoint is needed for URLs.

---

### 5. `POST /v1/generate-occlusion`

**Purpose:** Detect regions in an image that are suitable for occlusion
flashcards (Tier 4.1).

**Authentication:** Required.

**Request:** `multipart/form-data` with a single field `image` containing
the image binary (PNG, JPEG, or WebP).

**Response `200 OK`:**
```json
{
  "image_width": 800,
  "image_height": 600,
  "regions": [
    {
      "id": "region_1",
      "label": "mitochondria",
      "x": 120,
      "y": 80,
      "width": 95,
      "height": 40
    }
  ]
}
```

**Field descriptions:**
- `x`, `y`: top-left corner of the region in pixels
- `width`, `height`: dimensions of the region in pixels
- `label`: the text that describes what is occluded (used as the card hint)

**Error responses:**
| Code | Meaning |
|---|---|
| 400 | Not a valid image |
| 413 | Image too large |
| 422 | Missing `image` field |

> **Note:** This endpoint is spec'd for Tier 4 (Image Occlusion) and is not
> yet integrated into the addon.

---

## Versioning

All endpoints are under the `/v1/` prefix.  Breaking changes will require
a new prefix (`/v2/`).  Additive changes (new optional request fields, new
response fields) are backward-compatible and do not require a version bump.

## Error Response Shape

All error responses should return JSON with at minimum a `detail` field so
the addon can display a meaningful message:

```json
{
  "detail": "Human-readable error description"
}
```

FastAPI's default 422 shape (`{"detail": [...]}`) is also accepted.
