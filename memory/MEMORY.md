# Card Generator Addon — Project Memory

## Project Type
Anki addon (Python, PyQt6/PyQt5 via `aqt.qt`). Repo root = addon package.

## File Structure
```
card_generator/           ← repo root
├── __init__.py           ← entry point; registers Tools menu via profile_did_open
├── config.json           ← {"api_base_url": "http://localhost:8000", "api_timeout_seconds": 30}
├── manifest.json         ← addon metadata
├── API_NOTES.md          ← backend suggestions (not blocking)
├── PLAN.md               ← full architecture and phase plan
├── core/
│   ├── models.py         ← GenerateRequest, BasicCard, ClozeCard, ApiResponse
│   ├── api_client.py     ← urllib-based POST; raises ApiError / NetworkError
│   └── card_builder.py   ← cloze_to_anki(), build_note(), field discovery
├── ui/
│   ├── generator_dialog.py  ← Step 1: input + options; QueryOp.without_collection()
│   └── review_dialog.py     ← Step 2: card review, type mapping, CollectionOp import
└── user_files/README.txt
```

## Key Anki APIs
- `gui_hooks.profile_did_open.append(fn)` — hook after profile loaded
- `mw.form.menuTools.addAction(action)` — add Tools menu item
- `mw.col.decks.all_names_and_ids()` — list decks (returns objects with .name, .id)
- `mw.col.models.all()` — list note types; `m["type"]==0` basic, `m["type"]==1` cloze
- `mw.col.models.by_name(name)` — get notetype dict by name
- `mw.col.new_note(notetype)` — create a new Note object
- `col.add_note(note, deck_id)` — add note (use inside CollectionOp)
- `QueryOp.without_collection().with_progress(msg).run_in_background()` — for network ops
- `CollectionOp(parent, op).success(fn).run_in_background()` — for undoable collection writes

## Completed Phases
- Phase 1: Full scaffold (directories, stubs, config, manifest, .gitignore)
- Phase 2: API client (urllib, typed exceptions)
- Phase 3: Generator dialog (full UI, validation, QueryOp)
- Phase 4: Card builder (cloze conversion, field discovery)
- Phase 5: Review dialog (card list, type mapping, inline editing, CollectionOp import)

## Next Phases
- Phase 6: Polish — health check on dialog open, custom config dialog, PDF upload

## Important Notes
- Use `from aqt.qt import *` style imports — avoids PyQt5/PyQt6 compatibility issues
- Never import Qt widgets at module top-level in __init__.py (lazy-load dialogs)
- Avoid `requests` library — not bundled with Anki; use `urllib` only
- Tags with spaces → replace with underscores (Anki requirement)
- Cloze note type field found via regex on template qfmt: `{{cloze:FieldName}}`
- `_EditedClozeCard` is a lightweight stand-in when cloze markup is already baked in
