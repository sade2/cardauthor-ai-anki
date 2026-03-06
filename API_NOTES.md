# API Backend Notes

Suggestions for the backend API based on the addon's needs.
These do not block the addon's implementation — they are improvement ideas.

---

## Current Contract (as specified)

**POST** `/generate`

Request body (Pydantic):
```
text: str                              # min 50, max 15,000 chars
card_types: List[Literal["cloze", "basic"]]
max_cards: int                         # 1–25
difficulty: Literal["easy", "standard", "hard"] = "standard"
tags: List[str] = []
strict_mode: bool = True
```

Response body:
```json
{
    "cards": [...],
    "metadata": {
        "card_count": int,
        "usage": { ... },
        "metrics": { "latency_ms": int },
        "stop_reason": str
    }
}
```

---

## Suggested Changes

### 1. Add a `GET /health` endpoint
The addon should be able to check connectivity before the user clicks
"Generate". A simple health-check endpoint prevents confusing timeout
errors.

```
GET /health
→ 200 { "status": "ok", "version": "1.0.0" }
```

### 2. Versioned API path
Prefix endpoints with `/v1/` to allow future breaking changes without
disrupting existing addon installs:

```
POST /v1/generate
GET  /v1/health
```

### 3. Structured error responses
Currently the addon just displays the raw error body on non-2xx responses.
A consistent error schema would allow the addon to surface more actionable
messages:

```json
{
    "error": {
        "code": "TEXT_TOO_SHORT",
        "message": "Input text must be at least 50 characters.",
        "field": "text"
    }
}
```

### 4. Cloze deletion ordering guarantee
The API should guarantee that `cloze_deletions` are returned in the order
they appear in `sentence`. The addon relies on this to number them
sequentially (`{{c1::...}}`, `{{c2::...}}`). If a deletion appears
multiple times in the sentence, the API should indicate which occurrence
to use (or the addon will always replace the first one).

### 5. `card_count` consistency
In the current schema, `metadata.card_count` is a separate field from
`len(cards)`. These should always be equal — or the response should omit
`card_count` and let clients use `len(cards)` directly.

### 6. Tag validation
The API accepts `tags: List[str]` but does not document whether spaces
are allowed. Anki does not support spaces in tags. The API should either:
- Reject tags containing spaces (clear validation error), or
- Replace spaces with underscores before storing/returning them.
