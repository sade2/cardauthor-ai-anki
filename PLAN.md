# Anki Card Generator Addon — Implementation Plan

## Project Name
`card_generator` (internal module name; display name TBD)

---

## Architecture Overview

The addon is split into two logical layers:

- **`core/`** — pure Python, no Qt, no Anki UI dependencies. Contains data models, the API client, and the card-building logic that converts API responses to Anki notes.
- **`ui/`** — Qt dialogs that drive the user workflow.

This separation makes the core independently testable and keeps the UI layer thin.

---

## File Structure

```
card_generator/                  ← repo root = addon package
├── __init__.py                  ← entry point; registers Tools menu item
├── config.json                  ← default config (API URL, timeout)
├── manifest.json                ← addon metadata for AnkiWeb
├── core/
│   ├── __init__.py
│   ├── models.py                ← dataclasses: GenerateRequest, CardResult, ApiResponse
│   ├── api_client.py            ← HTTP POST using urllib (stdlib)
│   └── card_builder.py          ← converts API CardResult dicts → Anki Note objects
├── ui/
│   ├── __init__.py
│   ├── generator_dialog.py      ← Step 1: text input + generation options
│   └── review_dialog.py         ← Step 2: review/edit cards + import
└── user_files/
    └── README.txt               ← placeholder; preserved across upgrades
```

---

## Data Flow

```
User opens Tools > Card Generator
        │
        ▼
GeneratorDialog (ui/generator_dialog.py)
  • Text input (paste or file path)
  • Card types: [x] Basic  [x] Cloze
  • Deck selector (from mw.col.decks)
  • Tags (comma-separated)
  • Max cards (1–25)
  • Difficulty (easy / standard / hard)
  [Generate]
        │
        ▼
QueryOp.without_collection()  ← runs in background, no UI freeze
  api_client.generate(request) → POST /generate → ApiResponse
        │
        ▼ on success
ReviewDialog (ui/review_dialog.py)
  • Cloze note-type mapping (QComboBox, only cloze note types)
  • Basic note-type mapping (QComboBox, only standard note types)
  • Scrollable card list — each card editable inline
  [Import N Cards]
        │
        ▼
CollectionOp  ← undoable
  card_builder.build_notes(cards, mappings, deck_id, extra_tags)
  → mw.col.add_note(note, deck_id) for each card
        │
        ▼
Dialog closes → mw.col.decks.select(deck_id) → deck browser refreshes
```

---

## Module Details

### `__init__.py`
```python
from aqt import gui_hooks, mw
from aqt.qt import QAction, qconnect

def open_generator():
    from ui.generator_dialog import GeneratorDialog
    dialog = GeneratorDialog(mw)
    dialog.exec()

def on_profile_loaded():
    action = QAction("Card Generator", mw)
    qconnect(action.triggered, open_generator)
    mw.form.menuTools.addAction(action)

gui_hooks.profile_did_open.append(on_profile_loaded)
```

Key points:
- Use `gui_hooks.profile_did_open` (new-style) so the collection is available when the menu item is clicked.
- Lazy-import the dialog so Anki startup isn't blocked.

---

### `core/models.py`

```python
from dataclasses import dataclass, field
from typing import Literal

@dataclass
class GenerateRequest:
    text: str
    card_types: list[Literal["cloze", "basic"]]
    max_cards: int
    difficulty: Literal["easy", "standard", "hard"] = "standard"
    tags: list[str] = field(default_factory=list)
    strict_mode: bool = True

@dataclass
class ClozeCard:
    type: Literal["cloze"]
    sentence: str
    cloze_deletions: list[str]
    tags: list[str]

@dataclass
class BasicCard:
    type: Literal["basic"]
    question: str
    answer: str
    tags: list[str]

CardResult = ClozeCard | BasicCard   # Python 3.10+; use Union for older

@dataclass
class UsageStats:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int

@dataclass
class ApiResponse:
    cards: list[CardResult]
    card_count: int
    usage: UsageStats
    latency_ms: int
    stop_reason: str
```

---

### `core/api_client.py`

Uses only the Python standard library (`urllib.request`, `json`) to avoid any dependency on third-party packages not bundled with Anki.

```python
import json, urllib.request, urllib.error
from .models import GenerateRequest, ApiResponse

class ApiError(Exception):
    def __init__(self, status_code: int, detail: str): ...

class NetworkError(Exception): ...

def generate(base_url: str, request: GenerateRequest, timeout: int = 30) -> ApiResponse:
    payload = json.dumps(asdict(request)).encode()
    req = urllib.request.Request(
        f"{base_url}/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
            return _parse_response(data)
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, e.read().decode())
    except urllib.error.URLError as e:
        raise NetworkError(str(e.reason))
```

---

### `core/card_builder.py`

**Cloze conversion** — the API returns a plain sentence and a list of words/phrases to delete. We must convert them to Anki's `{{c1::...}}` syntax:

```
Input:  sentence = "The capital of France is Paris."
        cloze_deletions = ["France", "Paris"]
Output: "The capital of {{c1::France}} is {{c2::Paris}}."
```

Algorithm:
1. For each deletion (in order), find its first occurrence in the remaining sentence.
2. Replace with `{{cN::deletion}}`, incrementing N.
3. Fall back gracefully if a deletion is not found (skip, don't crash).

**Note creation:**
```python
def build_note(card: CardResult, notetype: dict, deck_id: int, extra_tags: list[str]) -> Note:
    note = mw.col.new_note(notetype)
    if card.type == "basic":
        note["Front"] = card.question
        note["Back"] = card.answer
    elif card.type == "cloze":
        note["Text"] = cloze_to_anki(card.sentence, card.cloze_deletions)
    note.tags = list(set(card.tags + extra_tags))
    return note
```

Field names ("Front"/"Back"/"Text") may vary per user's note type. The builder will discover field names from the note type object rather than hard-coding them:
- For basic types: first field = front, second field = back
- For cloze types: the field with `{{cloze:FieldName}}` in the template

---

### `ui/generator_dialog.py`

A `QDialog` with this layout:

```
┌─────────────────────────────────────────────┐
│  Card Generator                             │
├─────────────────────────────────────────────┤
│  INPUT                                      │
│  ┌──── Paste Text ─────┬──── Upload File ───┐│
│  │ [QTextEdit          ]│ [Browse...] path   ││
│  └─────────────────────┴────────────────────┘│
│                                             │
│  OPTIONS                                    │
│  Card Types:  [x] Basic   [x] Cloze         │
│  Deck:        [▼ My Deck             ]      │
│  Tags:        [history, chapter3          ] │
│  Max Cards:   [⬆10⬇]  Difficulty: [standard]│
│                                             │
│             [Cancel]  [Generate]            │
└─────────────────────────────────────────────┘
```

Validation before sending:
- Text length ≥ 50 and ≤ 15,000 characters
- At least one card type selected
- A deck is selected

On Generate:
```python
op = QueryOp(
    parent=self,
    op=lambda col: api_client.generate(base_url, request),
    success=self._on_generate_success,
)
op.failure(self._on_generate_failure)
op.without_collection().with_progress("Generating cards…").run_in_background()
```

---

### `ui/review_dialog.py`

A `QDialog` with this layout:

```
┌──────────────────────────────────────────────────────┐
│  Review Generated Cards  (12 cards)                  │
├──────────────────────────────────────────────────────┤
│  Note Type Mapping                                   │
│  Basic cards  → [▼ Basic (and reversed card)     ]   │
│  Cloze cards  → [▼ Cloze                         ]   │
│  Deck: My Deck   Tags: history, chapter3             │
├──────────────────────────────────────────────────────┤
│  [#1  BASIC]  What is the capital of France?         │
│    ▼ expanded edit view                              │
│       Front: [What is the capital of France?      ]  │
│       Back:  [Paris                               ]  │
│       Tags:  [geography, capitals                 ]  │
│  ─────────────────────────────────────────────────   │
│  [#2  CLOZE]  The {{c1::capital}} of France is …    │
│  [#3  BASIC]  …                                      │
│  …                                                   │
├──────────────────────────────────────────────────────┤
│  [← Back]                  [Import 12 Cards]         │
└──────────────────────────────────────────────────────┘
```

Key behaviors:
- Only show the "Basic note type" dropdown if there are basic cards in the result.
- Only show the "Cloze note type" dropdown if there are cloze cards.
- Cards can be individually expanded for editing.
- Cards can be deleted (removed from import list) via a small "✕" button.
- The "Import" button label updates dynamically to reflect count after deletions.

On Import:
```python
from aqt.operations.note import add_note  # if available in Anki version
# or use CollectionOp directly:
def _do_import(col):
    for note in notes:
        col.add_note(note, deck_id)
    return len(notes)

op = CollectionOp(parent=self, op=_do_import)
op.success(self._on_import_success).run_in_background()
```

Post-import: select the deck in the deck browser.
```python
def _on_import_success(count: int):
    self.accept()
    mw.col.decks.select(deck_id)
    mw.reset()
```

---

### `config.json`

```json
{
    "api_base_url": "http://localhost:8000",
    "api_timeout_seconds": 30
}
```

Config is editable via Tools > Add-ons > (select addon) > Config.

---

### Note Type Detection

Anki's internal model type constants:
- `0` = Standard (basic, basic+reversed, etc.)
- `1` = Cloze

```python
all_models = mw.col.models.all()
basic_note_types = [m for m in all_models if m["type"] == 0]
cloze_note_types = [m for m in all_models if m["type"] == 1]
```

---

## Implementation Phases

### Phase 1 — Scaffold (this session)
- All directories and `__init__.py` stubs
- `config.json`, `manifest.json`, `.gitignore`
- `core/models.py` (complete)

### Phase 2 — API Client
- `core/api_client.py` with full request/response handling
- Error hierarchy: `ApiError`, `NetworkError`, `ValidationError`

### Phase 3 — Generator Dialog
- `ui/generator_dialog.py` — complete UI
- Input validation
- `QueryOp` background call

### Phase 4 — Card Builder
- `core/card_builder.py` — cloze conversion + note construction
- Field-name detection from note type template

### Phase 5 — Review Dialog
- `ui/review_dialog.py` — card list, inline editing, type mapping
- `CollectionOp` import + post-import navigation

### Phase 6 — Polish
- Config dialog: `mw.addonManager.setConfigAction`
- File upload (text files; PDF deferred to future)
- Thorough error messages shown via `showWarning` / `showInfo`
- Keyboard shortcuts, styling

---

## Decisions & Rationale

| Decision | Rationale |
|---|---|
| `urllib` over `requests` | `requests` is not bundled with Anki; `urllib` is always available |
| `gui_hooks.profile_did_open` | Ensures `mw.col` is available before user clicks the menu item |
| `QueryOp.without_collection()` for API call | API call doesn't touch the collection; avoids serialization lock |
| `CollectionOp` for note import | Makes import undoable; triggers UI refresh automatically |
| Lazy dialog imports in `__init__.py` | Avoids loading Qt/dialog code at Anki startup |
| Field names discovered from notetype | Users may rename fields; hard-coding "Front"/"Back" would break |
| Cloze conversion in `card_builder` (not API) | Keeps API response format clean; conversion is deterministic |

---

## Caveats & Known Limitations

1. **PDF uploads**: Requires a third-party library (e.g. `pypdf`). Not bundled with Anki. Deferred to a future phase; current implementation accepts `.txt` and `.md` files only.
2. **Python version**: The `X | Y` union type syntax requires Python 3.10+. Will use `Union[X, Y]` for compatibility with Anki's bundled Python.
3. **Field name mapping for cloze**: Anki's built-in "Cloze" note type uses a field called "Text". Custom cloze types may differ. The builder will inspect the template to find the correct cloze field.
4. **Tag format**: Anki tags cannot contain spaces. The addon will replace spaces in user-entered tags with underscores.

---

## API Backend Notes

See `API_NOTES.md` for suggested changes to the backend contract.
