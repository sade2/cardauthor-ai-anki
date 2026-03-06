"""
ReviewDialog — Step 2 of the card generation workflow.

Lets the user:
  - Map generated card types to Anki note types
  - Scroll through each proposed card with multi-select checkboxes
  - Edit individual cards inline (front/back or cloze text with live preview)
  - Reorder cards (up/down buttons)
  - Delete cards they don't want (individually or in bulk)
  - Add bulk tags to selected cards
  - Choose the target deck (with per-card overrides)
  - Click "Import" to add everything to the collection with full undo support
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Union

from aqt import mw
from aqt.qt import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    Qt,
    qconnect,
)
from aqt.operations import CollectionOp
from aqt.utils import showInfo, showWarning

from ..core.models import ApiResponse, BasicCard, CardResult, ClozeCard, EditedClozeCard
from ..core import card_builder


# ---------------------------------------------------------------------------
# Inline card editor widget
# ---------------------------------------------------------------------------

class CardEditor(QFrame):
    """
    A widget showing a single card's data.
    Expands to allow editing when the Edit button is clicked.
    """

    def __init__(self, index: int, card: CardResult, parent: QWidget) -> None:
        super().__init__(parent)
        self.index = index
        self.card = card

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFrameShadow(QFrame.Shadow.Raised)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(4)

        # Header row
        header = QHBoxLayout()

        self._select_cb = QCheckBox()
        self._select_cb.setToolTip("Select for bulk operations")
        header.addWidget(self._select_cb)

        badge = "BASIC" if card.type == "basic" else "CLOZE"
        type_label = QLabel(f"<b>[{badge}]</b>")
        type_label.setFixedWidth(60)
        header.addWidget(type_label)

        self._summary_label = QLabel(self._summary_text())
        self._summary_label.setWordWrap(True)
        self._summary_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        header.addWidget(self._summary_label, stretch=1)

        self._toggle_btn = QPushButton("Edit")
        self._toggle_btn.setMinimumWidth(56)
        qconnect(self._toggle_btn.clicked, self._toggle)

        self._up_btn = QPushButton("▲")
        self._up_btn.setMaximumWidth(32)
        self._up_btn.setToolTip("Move up")

        self._down_btn = QPushButton("▼")
        self._down_btn.setMaximumWidth(32)
        self._down_btn.setToolTip("Move down")

        self._delete_btn = QPushButton("Remove")
        self._delete_btn.setMinimumWidth(64)
        self._delete_btn.setToolTip("Remove this card from import")

        header.addWidget(self._toggle_btn)
        header.addWidget(self._up_btn)
        header.addWidget(self._down_btn)
        header.addWidget(self._delete_btn)
        root.addLayout(header)

        # Edit area (hidden by default)
        self._edit_widget = self._build_edit_area()
        self._edit_widget.setVisible(False)
        root.addWidget(self._edit_widget)

    # ------------------------------------------------------------------
    # Edit area construction
    # ------------------------------------------------------------------

    def _build_edit_area(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.setContentsMargins(4, 4, 4, 4)

        if self.card.type == "basic":
            assert isinstance(self.card, BasicCard)
            self._front_edit = QTextEdit()
            self._front_edit.setPlainText(self.card.front)
            self._front_edit.setFixedHeight(72)
            self._back_edit = QTextEdit()
            self._back_edit.setPlainText(self.card.back)
            self._back_edit.setFixedHeight(72)
            form.addRow("Front:", self._front_edit)
            form.addRow("Back:", self._back_edit)
        else:
            assert isinstance(self.card, ClozeCard)
            cloze_text = card_builder.cloze_to_anki(
                self.card.sentence, self.card.cloze_deletions
            )
            self._cloze_edit = QTextEdit()
            self._cloze_edit.setPlainText(cloze_text)
            self._cloze_edit.setFixedHeight(88)
            form.addRow("Text:", self._cloze_edit)

            # Live cloze preview
            self._cloze_preview = QLabel()
            self._cloze_preview.setWordWrap(True)
            self._cloze_preview.setStyleSheet("color: gray; font-style: italic;")
            self._cloze_preview.setText(self._render_cloze_preview(cloze_text))
            form.addRow("Preview:", self._cloze_preview)
            qconnect(self._cloze_edit.textChanged, self._update_cloze_preview)

        self._tags_edit = QLineEdit()
        self._tags_edit.setText(", ".join(self.card.tags))
        form.addRow("Tags:", self._tags_edit)
        self._setup_tag_completer(self._tags_edit)

        # Per-card deck override
        self._deck_override_combo = QComboBox()
        self._deck_override_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._deck_override_combo.addItem("Use global deck", userData=None)
        try:
            for deck in sorted(mw.col.decks.all_names_and_ids(), key=lambda d: d.name):
                self._deck_override_combo.addItem(deck.name, userData=deck.id)
        except Exception:
            pass
        form.addRow("Deck:", self._deck_override_combo)

        return widget

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _summary_text(self) -> str:
        if self.card.type == "basic":
            assert isinstance(self.card, BasicCard)
            text = self.card.front
        else:
            assert isinstance(self.card, ClozeCard)
            text = self.card.sentence
        return text[:100] + ("…" if len(text) > 100 else "")

    def _toggle(self) -> None:
        visible = not self._edit_widget.isVisible()
        self._edit_widget.setVisible(visible)
        self._toggle_btn.setText("Done" if visible else "Edit")

    @staticmethod
    def _render_cloze_preview(text: str) -> str:
        """Replace {{cN::word}} with [word] for display."""
        return re.sub(r"\{\{c\d+::(.*?)\}\}", r"[\1]", text)

    def _update_cloze_preview(self) -> None:
        text = self._cloze_edit.toPlainText()
        self._cloze_preview.setText(self._render_cloze_preview(text))

    def _setup_tag_completer(self, line_edit: QLineEdit) -> None:
        """Attach a comma-aware tag completer to a QLineEdit."""
        try:
            all_tags = sorted(mw.col.tags.all())
        except Exception:
            all_tags = []

        completer = QCompleter(all_tags)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setWidget(line_edit)

        def on_text_edited(text: str) -> None:
            parts = text.split(",")
            prefix = parts[-1].strip()
            completer.setCompletionPrefix(prefix)
            if prefix and completer.completionCount() > 0:
                completer.complete()

        def on_activated(completion: str) -> None:
            parts = line_edit.text().split(",")
            parts[-1] = " " + completion
            line_edit.setText(",".join(parts) + ", ")
            line_edit.setCursorPosition(len(line_edit.text()))

        qconnect(line_edit.textEdited, on_text_edited)
        qconnect(completer.activated, on_activated)

    # ------------------------------------------------------------------
    # Data extraction
    # ------------------------------------------------------------------

    def get_card(self) -> Union[CardResult, EditedClozeCard]:
        """Return the (possibly edited) card data."""
        if not self._edit_widget.isVisible():
            return self.card

        tags_raw = self._tags_edit.text()
        tags = [t.strip() for t in tags_raw.split(",") if t.strip()]

        if self.card.type == "basic":
            assert isinstance(self.card, BasicCard)
            return BasicCard(
                type="basic",
                front=self._front_edit.toPlainText().strip(),
                back=self._back_edit.toPlainText().strip(),
                tags=tags,
            )
        else:
            return EditedClozeCard(
                cloze_text=self._cloze_edit.toPlainText().strip(),
                tags=tags,
            )

    def get_override_deck_id(self) -> Optional[int]:
        """Return the per-card deck id override, or None to use the global deck."""
        return self._deck_override_combo.currentData()


# ---------------------------------------------------------------------------
# ReviewDialog
# ---------------------------------------------------------------------------

class ReviewDialog(QDialog):
    """Card review / import dialog (Step 2)."""

    def __init__(
        self,
        parent: QWidget,
        response: ApiResponse,
        extra_tags: List[str],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Review Generated Cards")
        self.setMinimumWidth(640)
        self.setMinimumHeight(580)

        self._response = response
        self._extra_tags = extra_tags
        self._card_editors: List[CardEditor] = []
        self._deck_id_map: Dict[str, int] = {}

        self._build_ui()
        self._populate_note_types()
        self._populate_decks()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        root.addWidget(self._build_header())
        root.addWidget(self._build_mapping_group())
        root.addLayout(self._build_bulk_ops_bar())
        root.addWidget(self._build_card_list(), stretch=1)

        self._status_label = QLabel()
        root.addWidget(self._status_label)
        root.addLayout(self._build_deck_row())
        root.addLayout(self._build_button_row())

        self._update_status()

    def _build_header(self) -> QLabel:
        count = len(self._response.cards)
        label = QLabel(
            f"<b>{count} card{'s' if count != 1 else ''} generated</b>"
            " — Review and edit before importing."
        )
        return label

    def _build_mapping_group(self) -> QGroupBox:
        group = QGroupBox("Note Type Mapping")
        form = QFormLayout(group)

        has_basic = any(c.type == "basic" for c in self._response.cards)
        has_cloze = any(c.type == "cloze" for c in self._response.cards)

        self._basic_type_combo: Optional[QComboBox] = None
        self._cloze_type_combo: Optional[QComboBox] = None

        if has_basic:
            self._basic_type_combo = QComboBox()
            form.addRow("Basic cards →", self._basic_type_combo)

        if has_cloze:
            self._cloze_type_combo = QComboBox()
            form.addRow("Cloze cards →", self._cloze_type_combo)

        if not has_basic and not has_cloze:
            form.addRow(QLabel("(No cards to map)"))

        return group

    def _build_bulk_ops_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()

        select_all_btn = QPushButton("Select All")
        select_all_btn.setMaximumWidth(90)
        qconnect(select_all_btn.clicked, lambda: self._set_all_checked(True))

        deselect_btn = QPushButton("Deselect All")
        deselect_btn.setMaximumWidth(90)
        qconnect(deselect_btn.clicked, lambda: self._set_all_checked(False))

        remove_sel_btn = QPushButton("Remove Selected")
        remove_sel_btn.setMaximumWidth(120)
        qconnect(remove_sel_btn.clicked, self._remove_selected)

        bar.addWidget(select_all_btn)
        bar.addWidget(deselect_btn)
        bar.addWidget(remove_sel_btn)
        bar.addStretch()

        bar.addWidget(QLabel("Bulk tag:"))
        self._bulk_tag_edit = QLineEdit()
        self._bulk_tag_edit.setPlaceholderText("tag name")
        self._bulk_tag_edit.setMaximumWidth(130)
        apply_tag_btn = QPushButton("Apply")
        apply_tag_btn.setMaximumWidth(56)
        qconnect(apply_tag_btn.clicked, self._apply_bulk_tag)
        bar.addWidget(self._bulk_tag_edit)
        bar.addWidget(apply_tag_btn)

        return bar

    def _build_card_list(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        container = QWidget()
        self._card_list_layout = QVBoxLayout(container)
        self._card_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._card_list_layout.setSpacing(6)

        for i, card in enumerate(self._response.cards):
            self._add_editor(i, card)

        scroll.setWidget(container)
        return scroll

    def _add_editor(self, index: int, card: CardResult) -> None:
        editor = CardEditor(index=index, card=card, parent=self)
        qconnect(editor._delete_btn.clicked, lambda _, e=editor: self._remove_card(e))
        qconnect(editor._up_btn.clicked, lambda _, e=editor: self._move_card(e, -1))
        qconnect(editor._down_btn.clicked, lambda _, e=editor: self._move_card(e, 1))
        self._card_editors.append(editor)
        self._card_list_layout.addWidget(editor)

    def _build_deck_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel("Import to deck:"))
        self._deck_combo = QComboBox()
        self._deck_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        qconnect(self._deck_combo.currentTextChanged, self._update_status)
        row.addWidget(self._deck_combo, stretch=1)
        return row

    def _build_button_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        back_btn = QPushButton("Back")
        qconnect(back_btn.clicked, self.reject)
        self._import_btn = QPushButton(self._import_label())
        self._import_btn.setDefault(True)
        qconnect(self._import_btn.clicked, self._on_import)
        row.addWidget(back_btn)
        row.addStretch()
        row.addWidget(self._import_btn)
        return row

    # ------------------------------------------------------------------
    # Population helpers
    # ------------------------------------------------------------------

    def _populate_note_types(self) -> None:
        all_models = mw.col.models.all()
        basic_models = [m for m in all_models if m["type"] == 0]
        cloze_models = [m for m in all_models if m["type"] == 1]

        if self._basic_type_combo is not None:
            for m in sorted(basic_models, key=lambda x: x["name"]):
                self._basic_type_combo.addItem(m["name"])

        if self._cloze_type_combo is not None:
            for m in sorted(cloze_models, key=lambda x: x["name"]):
                self._cloze_type_combo.addItem(m["name"])

    def _populate_decks(self) -> None:
        self._deck_combo.clear()
        self._deck_id_map = {}
        for deck in sorted(mw.col.decks.all_names_and_ids(), key=lambda d: d.name):
            self._deck_combo.addItem(deck.name)
            self._deck_id_map[deck.name] = deck.id

    # ------------------------------------------------------------------
    # Status bar
    # ------------------------------------------------------------------

    def _import_label(self) -> str:
        n = len(self._card_editors)
        return f"Import {n} Card{'s' if n != 1 else ''}"

    def _update_status(self) -> None:
        total = len(self._card_editors)
        basic = sum(1 for e in self._card_editors if e.card.type == "basic")
        cloze = total - basic
        parts = [f"{total} card{'s' if total != 1 else ''}"]
        if basic:
            parts.append(f"{basic} basic")
        if cloze:
            parts.append(f"{cloze} cloze")
        self._status_label.setText(" · ".join(parts))
        self._import_btn.setText(self._import_label())

    # ------------------------------------------------------------------
    # Card list manipulation
    # ------------------------------------------------------------------

    def _remove_card(self, editor: CardEditor) -> None:
        self._card_list_layout.removeWidget(editor)
        editor.setParent(None)  # type: ignore[call-overload]
        self._card_editors.remove(editor)
        self._update_status()

    def _move_card(self, editor: CardEditor, direction: int) -> None:
        idx = self._card_editors.index(editor)
        new_idx = idx + direction
        if not (0 <= new_idx < len(self._card_editors)):
            return
        self._card_editors[idx], self._card_editors[new_idx] = (
            self._card_editors[new_idx],
            self._card_editors[idx],
        )
        # Re-insert all widgets in the new order
        for ed in self._card_editors:
            self._card_list_layout.removeWidget(ed)
        for ed in self._card_editors:
            self._card_list_layout.addWidget(ed)

    def _set_all_checked(self, checked: bool) -> None:
        for editor in self._card_editors:
            editor._select_cb.setChecked(checked)

    def _remove_selected(self) -> None:
        for editor in list(self._card_editors):
            if editor._select_cb.isChecked():
                self._remove_card(editor)

    def _apply_bulk_tag(self) -> None:
        tag = self._bulk_tag_edit.text().strip()
        if not tag:
            return
        for editor in self._card_editors:
            if editor._select_cb.isChecked():
                current = editor._tags_edit.text()
                tags = [t.strip() for t in current.split(",") if t.strip()]
                if tag not in tags:
                    tags.append(tag)
                editor._tags_edit.setText(", ".join(tags))

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    def _resolve_notetype(self, name: str) -> Optional[dict]:
        return mw.col.models.by_name(name)

    def _on_import(self) -> None:
        if not self._card_editors:
            showWarning("No cards to import.", parent=self)
            return

        # Resolve deck
        deck_name = self._deck_combo.currentText()
        if not deck_name:
            showWarning("Please select a deck.", parent=self)
            return
        global_deck_id: int = self._deck_id_map.get(deck_name, mw.col.decks.get_current_id())

        # Resolve note types
        has_basic = any(e.card.type == "basic" for e in self._card_editors)
        has_cloze = any(e.card.type == "cloze" for e in self._card_editors)
        basic_notetype = cloze_notetype = None

        if has_basic and self._basic_type_combo:
            name = self._basic_type_combo.currentText()
            basic_notetype = self._resolve_notetype(name)
            if basic_notetype is None:
                showWarning(f"Note type '{name}' not found.", parent=self)
                return

        if has_cloze and self._cloze_type_combo:
            name = self._cloze_type_combo.currentText()
            cloze_notetype = self._resolve_notetype(name)
            if cloze_notetype is None:
                showWarning(f"Note type '{name}' not found.", parent=self)
                return

        # Build note objects on the main thread
        notes_and_decks = []
        for editor in self._card_editors:
            card = editor.get_card()
            notetype = (
                cloze_notetype
                if (card.type == "cloze" or isinstance(card, EditedClozeCard))
                else basic_notetype
            )
            if notetype is None:
                continue
            override_id = editor.get_override_deck_id()
            effective_deck_id = override_id if override_id is not None else global_deck_id
            note = _build_note(card, notetype, effective_deck_id, self._extra_tags)
            if note is not None:
                notes_and_decks.append((note, effective_deck_id))

        if not notes_and_decks:
            showWarning("No valid cards to import.", parent=self)
            return

        # Duplicate detection
        all_notes = [n for n, _ in notes_and_decks]
        try:
            from ..core.duplicate_checker import find_duplicates
            duplicates = find_duplicates(mw.col, all_notes)
        except Exception:
            duplicates = []

        if duplicates:
            choice = _ask_about_duplicates(self, len(duplicates))
            if choice == "cancel":
                return
            if choice == "skip":
                dup_ids = {id(n) for n in duplicates}
                notes_and_decks = [(n, d) for n, d in notes_and_decks if id(n) not in dup_ids]

        if not notes_and_decks:
            showWarning("No cards to import (all were duplicates).", parent=self)
            return

        # Import via CollectionOp for grouped undo
        count = len(notes_and_decks)
        _notes_and_decks = list(notes_and_decks)
        _global_deck_id = global_deck_id

        def do_import(col):
            undo_entry = col.add_custom_undo_entry("Card Generator: Import")
            for note, deck_id in _notes_and_decks:
                col.add_note(note, deck_id)
            return col.merge_undo_entries(undo_entry)

        def on_success(_) -> None:
            mw.col.decks.select(_global_deck_id)
            mw.reset()
            self.accept()
            showInfo(
                f"Successfully imported {count} card{'s' if count != 1 else ''}!",
            )

        self._import_btn.setEnabled(False)
        CollectionOp(
            parent=self,
            op=do_import,
            success=on_success,
        ).run_in_background()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_note(
    card: Union[CardResult, EditedClozeCard],
    notetype: dict,
    deck_id: int,
    extra_tags: List[str],
):
    """Build an Anki Note object from any card variant."""
    if isinstance(card, EditedClozeCard):
        note = mw.col.new_note(notetype)
        cloze_field = card_builder._find_cloze_field(notetype)
        if cloze_field is None:
            fields = card_builder._field_names(notetype)
            cloze_field = fields[0] if fields else "Text"
        note[cloze_field] = card.cloze_text
        note.tags = card_builder.merge_tags(card.tags, extra_tags)
        return note

    return card_builder.build_note(card, notetype, deck_id, extra_tags)


def _ask_about_duplicates(parent: QWidget, count: int) -> str:
    """
    Show a dialog asking what to do about duplicate cards.
    Returns "import_anyway", "skip", or "cancel".
    """
    msg = QMessageBox(parent)
    msg.setWindowTitle("Duplicate Cards Detected")
    msg.setText(
        f"{count} card{'s' if count != 1 else ''} appear{'s' if count == 1 else ''}"
        " to already exist in your collection."
    )
    msg.setInformativeText("What would you like to do?")

    import_btn = msg.addButton("Import Anyway", QMessageBox.ButtonRole.ActionRole)
    skip_btn = msg.addButton("Skip Duplicates", QMessageBox.ButtonRole.ActionRole)
    msg.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    msg.setDefaultButton(skip_btn)
    msg.exec()

    clicked = msg.clickedButton()
    if clicked is import_btn:
        return "import_anyway"
    if clicked is skip_btn:
        return "skip"
    return "cancel"
