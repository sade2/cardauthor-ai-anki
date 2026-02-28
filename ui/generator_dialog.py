"""
GeneratorDialog — Step 1 of the card generation workflow.

Presents the user with:
  - Text input (paste or file upload)
  - Generation options (card types, tags, max cards, difficulty)
  - A "Generate" button that fires the API call in the background

Deck selection happens on the next screen (ReviewDialog).
"""

from __future__ import annotations

from typing import List, Optional

from aqt import mw
from aqt.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    Qt,
    qconnect,
)
from aqt.operations import QueryOp
from aqt.utils import showWarning

from ..core.models import GenerateRequest, ApiResponse
from ..core import api_client
from ..core.api_client import ApiError, NetworkError, MalformedResponseError


class GeneratorDialog(QDialog):
    """Main card-generation dialog (Step 1)."""

    # Character limits enforced by the backend schema
    TEXT_MIN = 50
    TEXT_MAX = 15_000

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Card Generator")
        self.setMinimumWidth(560)
        self.setMinimumHeight(480)
        self._file_path: Optional[str] = None

        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        root.addWidget(self._build_input_group())
        root.addWidget(self._build_options_group())
        root.addLayout(self._build_button_row())

    def _build_input_group(self) -> QGroupBox:
        group = QGroupBox("Input")
        layout = QVBoxLayout(group)

        self._tabs = QTabWidget()

        # Tab 1: paste text
        text_tab = QWidget()
        text_layout = QVBoxLayout(text_tab)
        self._text_edit = QTextEdit()
        self._text_edit.setPlaceholderText(
            "Paste your study material here (50–15,000 characters)…"
        )
        self._text_edit.setAcceptRichText(False)
        self._char_counter = QLabel("0 / 15,000 characters")
        self._char_counter.setAlignment(Qt.AlignmentFlag.AlignRight)
        qconnect(self._text_edit.textChanged, self._on_text_changed)
        text_layout.addWidget(self._text_edit)
        text_layout.addWidget(self._char_counter)
        self._tabs.addTab(text_tab, "Paste Text")

        # Tab 2: file upload
        file_tab = QWidget()
        file_layout = QVBoxLayout(file_tab)
        file_row = QHBoxLayout()
        self._file_label = QLabel("No file selected")
        self._file_label.setWordWrap(True)
        browse_btn = QPushButton("Browse…")
        qconnect(browse_btn.clicked, self._on_browse)
        file_row.addWidget(self._file_label, stretch=1)
        file_row.addWidget(browse_btn)
        file_layout.addLayout(file_row)
        file_layout.addStretch()
        file_layout.addWidget(
            QLabel(
                "Supported formats: .txt, .md\n"
                "File contents will be read as plain text."
            )
        )
        self._tabs.addTab(file_tab, "Upload File")

        layout.addWidget(self._tabs)
        return group

    def _build_options_group(self) -> QGroupBox:
        group = QGroupBox("Options")
        form = QFormLayout(group)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        # Card types
        type_row = QHBoxLayout()
        self._basic_cb = QCheckBox("Basic")
        self._basic_cb.setChecked(True)
        self._cloze_cb = QCheckBox("Cloze")
        self._cloze_cb.setChecked(True)
        type_row.addWidget(self._basic_cb)
        type_row.addWidget(self._cloze_cb)
        type_row.addStretch()
        form.addRow("Card Types:", type_row)

        # Tags
        self._tags_edit = QLineEdit()
        self._tags_edit.setPlaceholderText("e.g. history, chapter3  (comma-separated)")
        form.addRow("Tags:", self._tags_edit)

        # Max cards + difficulty on the same row
        max_diff_row = QHBoxLayout()
        self._max_cards_spin = QSpinBox()
        self._max_cards_spin.setRange(1, 25)
        self._max_cards_spin.setValue(10)
        self._difficulty_combo = QComboBox()
        self._difficulty_combo.addItems(["easy", "standard", "hard"])
        self._difficulty_combo.setCurrentText("standard")
        max_diff_row.addWidget(QLabel("Max cards:"))
        max_diff_row.addWidget(self._max_cards_spin)
        max_diff_row.addSpacing(24)
        max_diff_row.addWidget(QLabel("Difficulty:"))
        max_diff_row.addWidget(self._difficulty_combo)
        max_diff_row.addStretch()
        form.addRow("", max_diff_row)

        return group

    def _build_button_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch()
        cancel_btn = QPushButton("Cancel")
        qconnect(cancel_btn.clicked, self.reject)
        self._generate_btn = QPushButton("Generate")
        self._generate_btn.setDefault(True)
        qconnect(self._generate_btn.clicked, self._on_generate)
        row.addWidget(cancel_btn)
        row.addWidget(self._generate_btn)
        return row

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_text_changed(self) -> None:
        count = len(self._text_edit.toPlainText())
        self._char_counter.setText(f"{count:,} / {self.TEXT_MAX:,} characters")
        if count > self.TEXT_MAX:
            self._char_counter.setStyleSheet("color: red;")
        else:
            self._char_counter.setStyleSheet("")

    def _on_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open text file",
            "",
            "Text files (*.txt *.md);;All files (*.*)",
        )
        if path:
            self._file_path = path
            self._file_label.setText(path)

    def _on_generate(self) -> None:
        request = self._build_request()
        if request is None:
            return  # validation failed; error already shown

        config = mw.addonManager.getConfig(__name__)
        cfg = config or {}
        base_url: str = cfg.get("api_base_url", "http://localhost:8000")
        timeout: int = cfg.get("api_timeout_seconds", 30)
        smoke: bool = cfg.get("smoke_mode", False)

        self._generate_btn.setEnabled(False)

        if smoke:
            from ..core import smoke as smoke_mod
            op_fn = lambda col: smoke_mod.generate_mock_response(request)
            label = "[SMOKE] Generating mock cards…"
        else:
            op_fn = lambda col: api_client.generate(base_url, request, timeout)
            label = "Generating cards…"

        op = QueryOp(
            parent=self,
            op=op_fn,
            success=self._on_generate_success,
        )
        op.failure(self._on_generate_failure)
        op.with_progress(label).run_in_background()

    # ------------------------------------------------------------------
    # Validation & request assembly
    # ------------------------------------------------------------------

    def _get_input_text(self) -> Optional[str]:
        """Return the text to send, or None if there's a problem."""
        if self._tabs.currentIndex() == 0:
            return self._text_edit.toPlainText()
        else:
            # File tab
            if not self._file_path:
                showWarning("Please select a file first.", parent=self)
                return None
            try:
                with open(self._file_path, "r", encoding="utf-8") as fh:
                    return fh.read()
            except OSError as exc:
                showWarning(f"Could not read file:\n{exc}", parent=self)
                return None

    def _get_tags(self) -> List[str]:
        raw = self._tags_edit.text()
        return [t.strip() for t in raw.split(",") if t.strip()]

    def _build_request(self) -> Optional[GenerateRequest]:
        text = self._get_input_text()
        if text is None:
            return None

        text = text.strip()
        if len(text) < self.TEXT_MIN:
            showWarning(
                f"Input text must be at least {self.TEXT_MIN} characters long.\n"
                f"Currently: {len(text)} characters.",
                parent=self,
            )
            return None
        if len(text) > self.TEXT_MAX:
            showWarning(
                f"Input text must not exceed {self.TEXT_MAX:,} characters.\n"
                f"Currently: {len(text):,} characters.",
                parent=self,
            )
            return None

        card_types: List[str] = []
        if self._basic_cb.isChecked():
            card_types.append("basic")
        if self._cloze_cb.isChecked():
            card_types.append("cloze")
        if not card_types:
            showWarning("Please select at least one card type.", parent=self)
            return None

        return GenerateRequest(
            text=text,
            card_types=card_types,  # type: ignore[arg-type]
            max_cards=self._max_cards_spin.value(),
            difficulty=self._difficulty_combo.currentText(),  # type: ignore[arg-type]
            tags=self._get_tags(),
        )

    # ------------------------------------------------------------------
    # Background op callbacks
    # ------------------------------------------------------------------

    def _on_generate_success(self, response: ApiResponse) -> None:
        self._generate_btn.setEnabled(True)
        if not response.cards:
            showWarning("The API returned no cards. Try adjusting your input.", parent=self)
            return

        from .review_dialog import ReviewDialog
        review = ReviewDialog(
            parent=mw,
            response=response,
            extra_tags=self._get_tags(),
        )
        review.exec()
        self.accept()

    def _on_generate_failure(self, exc: Exception) -> None:
        self._generate_btn.setEnabled(True)
        if isinstance(exc, ApiError):
            showWarning(
                f"The server returned an error (HTTP {exc.status_code}):\n{exc.detail}",
                parent=self,
            )
        elif isinstance(exc, NetworkError):
            showWarning(
                f"Could not reach the backend:\n{exc}\n\n"
                "Check that the API server is running and that the URL in "
                "Tools > Add-ons > Card Generator > Config is correct.",
                parent=self,
            )
        elif isinstance(exc, MalformedResponseError):
            showWarning(
                f"The server returned an unexpected response:\n{exc}",
                parent=self,
            )
        else:
            showWarning(f"An unexpected error occurred:\n{exc}", parent=self)
