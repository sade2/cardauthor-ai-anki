"""
GeneratorDialog — Step 1 of the card generation workflow.

Presents the user with:
  - Text input (paste, file upload, or URL fetch)
  - Generation options (card types, tags, max cards, difficulty)
  - Collapsible Advanced Options (style, language, focus topics, context)
  - Saved presets for quick re-use of favourite settings
  - A "Generate" button that dispatches to smoke / local / hosted provider
"""

from __future__ import annotations

from html.parser import HTMLParser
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
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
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

from ..core.config_manager import ConfigManager
from ..core.models import GenerateRequest, ApiResponse
from ..core import api_client
from ..core.api_client import ApiError, NetworkError, MalformedResponseError


# ---------------------------------------------------------------------------
# URL text extraction helper
# ---------------------------------------------------------------------------

class _TextExtractor(HTMLParser):
    """Extract readable text from HTML, skipping scripts and styles."""

    _BLOCK = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "blockquote"}
    _SKIP = {"script", "style", "nav", "footer", "head", "header"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: List[str] = []
        self._in_block = False
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in self._BLOCK:
            self._in_block = True

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self._BLOCK:
            self._in_block = False
            if self._parts and self._parts[-1] != "\n":
                self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or not self._in_block:
            return
        stripped = data.strip()
        if stripped:
            self._parts.append(stripped + " ")

    def get_text(self) -> str:
        return "".join(self._parts).strip()


def _fetch_url_text(url: str, timeout: int = 15) -> str:
    """Fetch a URL and return its readable text content (stdlib only)."""
    import urllib.request

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; AnkiCardGenerator/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        content_type = resp.headers.get_content_type() or ""
        charset = resp.headers.get_content_charset("utf-8")
        raw = resp.read()

    if "html" in content_type:
        extractor = _TextExtractor()
        extractor.feed(raw.decode(charset, errors="replace"))
        return extractor.get_text()
    return raw.decode(charset, errors="replace")


# ---------------------------------------------------------------------------
# GeneratorDialog
# ---------------------------------------------------------------------------

class GeneratorDialog(QDialog):
    """Main card-generation dialog (Step 1)."""

    TEXT_MIN = 50
    TEXT_MAX = 15_000

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Card Generator")
        self.setMinimumWidth(580)
        self.setMinimumHeight(520)
        self._file_path: Optional[str] = None
        self._url_text: Optional[str] = None
        self._cfg = ConfigManager()

        self._build_ui()
        self._load_defaults()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.addWidget(self._build_input_group())
        root.addWidget(self._build_options_group())
        root.addWidget(self._build_advanced_group())
        root.addLayout(self._build_button_row())

    def _build_input_group(self) -> QGroupBox:
        group = QGroupBox("Input")
        layout = QVBoxLayout(group)

        self._tabs = QTabWidget()

        # Tab 0: paste text
        text_tab = QWidget()
        tl = QVBoxLayout(text_tab)
        self._text_edit = QTextEdit()
        self._text_edit.setPlaceholderText(
            "Paste your study material here (50–15,000 characters)…"
        )
        self._text_edit.setAcceptRichText(False)
        self._char_counter = QLabel("0 / 15,000 characters")
        self._char_counter.setAlignment(Qt.AlignmentFlag.AlignRight)
        qconnect(self._text_edit.textChanged, self._on_text_changed)
        tl.addWidget(self._text_edit)
        tl.addWidget(self._char_counter)
        self._tabs.addTab(text_tab, "Paste Text")

        # Tab 1: file upload
        file_tab = QWidget()
        fl = QVBoxLayout(file_tab)
        file_row = QHBoxLayout()
        self._file_label = QLabel("No file selected")
        self._file_label.setWordWrap(True)
        browse_btn = QPushButton("Browse…")
        qconnect(browse_btn.clicked, self._on_browse)
        file_row.addWidget(self._file_label, stretch=1)
        file_row.addWidget(browse_btn)
        fl.addLayout(file_row)
        fl.addStretch()
        fl.addWidget(
            QLabel(
                "Supported formats: .txt, .md\n"
                "File contents will be read as plain text."
            )
        )
        self._tabs.addTab(file_tab, "Upload File")

        # Tab 2: URL fetch
        url_tab = QWidget()
        ul = QVBoxLayout(url_tab)
        url_row = QHBoxLayout()
        self._url_edit = QLineEdit()
        self._url_edit.setPlaceholderText("https://example.com/article")
        self._fetch_btn = QPushButton("Fetch")
        self._fetch_btn.setMinimumWidth(60)
        qconnect(self._fetch_btn.clicked, self._on_fetch_url)
        url_row.addWidget(self._url_edit, stretch=1)
        url_row.addWidget(self._fetch_btn)
        ul.addLayout(url_row)
        self._url_status_label = QLabel("Enter a URL and click Fetch.")
        self._url_status_label.setWordWrap(True)
        ul.addWidget(self._url_status_label)
        ul.addStretch()
        self._tabs.addTab(url_tab, "URL")

        layout.addWidget(self._tabs)
        return group

    def _build_options_group(self) -> QGroupBox:
        group = QGroupBox("Options")
        form = QFormLayout(group)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        # Presets row
        preset_row = QHBoxLayout()
        self._preset_combo = QComboBox()
        self._preset_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._preset_combo.addItem("— No preset —")
        qconnect(self._preset_combo.currentIndexChanged, self._on_preset_selected)
        save_preset_btn = QPushButton("Save current…")
        qconnect(save_preset_btn.clicked, self._on_save_preset)
        preset_row.addWidget(self._preset_combo, stretch=1)
        preset_row.addWidget(save_preset_btn)
        form.addRow("Preset:", preset_row)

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

        # Max cards + difficulty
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

    def _build_advanced_group(self) -> QGroupBox:
        """Collapsible Advanced Options panel."""
        group = QGroupBox()
        self._advanced_toggle_btn = QPushButton("▶  Advanced Options")
        self._advanced_toggle_btn.setCheckable(True)
        self._advanced_toggle_btn.setFlat(True)
        self._advanced_toggle_btn.setStyleSheet("text-align: left; font-weight: bold;")
        qconnect(self._advanced_toggle_btn.toggled, self._toggle_advanced)

        outer = QVBoxLayout(group)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.addWidget(self._advanced_toggle_btn)

        self._advanced_widget = QWidget()
        adv_form = QFormLayout(self._advanced_widget)

        self._style_combo = QComboBox()
        self._style_combo.addItems(["concise", "detailed", "socratic"])
        adv_form.addRow("Style:", self._style_combo)

        self._language_edit = QLineEdit()
        self._language_edit.setPlaceholderText("en")
        self._language_edit.setMaximumWidth(80)
        adv_form.addRow("Language (ISO 639-1):", self._language_edit)

        self._focus_edit = QLineEdit()
        self._focus_edit.setPlaceholderText(
            "e.g. photosynthesis, ATP  (comma-separated)"
        )
        adv_form.addRow("Focus topics:", self._focus_edit)

        self._context_edit = QTextEdit()
        self._context_edit.setPlaceholderText(
            "Optional extra context or instructions for the model (max 2,000 chars)"
        )
        self._context_edit.setFixedHeight(72)
        self._context_edit.setAcceptRichText(False)
        adv_form.addRow("Context:", self._context_edit)

        self._advanced_widget.setVisible(False)
        outer.addWidget(self._advanced_widget)
        return group

    def _toggle_advanced(self, checked: bool) -> None:
        self._advanced_widget.setVisible(checked)
        self._advanced_toggle_btn.setText(
            ("▼" if checked else "▶") + "  Advanced Options"
        )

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
    # Defaults + presets
    # ------------------------------------------------------------------

    def _load_defaults(self) -> None:
        cfg = self._cfg
        self._max_cards_spin.setValue(int(cfg.get("default_max_cards", 10)))
        self._difficulty_combo.setCurrentText(
            str(cfg.get("default_difficulty", "standard"))
        )
        default_types: List[str] = list(cfg.get("default_card_types", ["basic", "cloze"]))
        self._basic_cb.setChecked("basic" in default_types)
        self._cloze_cb.setChecked("cloze" in default_types)

        last_tab = int(cfg.get("last_used_tab", 0))
        if last_tab < self._tabs.count():
            self._tabs.setCurrentIndex(last_tab)

        self._reload_presets()

    def _reload_presets(self) -> None:
        self._preset_combo.blockSignals(True)
        while self._preset_combo.count() > 1:
            self._preset_combo.removeItem(1)
        for p in self._cfg.get_presets():
            self._preset_combo.addItem(p["name"])
        self._preset_combo.blockSignals(False)

    def _on_preset_selected(self, index: int) -> None:
        if index < 1:
            return
        name = self._preset_combo.currentText()
        preset = self._cfg.get_preset(name)
        if not preset:
            return
        if "max_cards" in preset:
            self._max_cards_spin.setValue(int(preset["max_cards"]))
        if "difficulty" in preset:
            self._difficulty_combo.setCurrentText(str(preset["difficulty"]))
        if "card_types" in preset:
            types = preset["card_types"]
            self._basic_cb.setChecked("basic" in types)
            self._cloze_cb.setChecked("cloze" in types)
        if "tags" in preset:
            self._tags_edit.setText(str(preset["tags"]))
        if "style" in preset:
            self._style_combo.setCurrentText(str(preset["style"]))
        if "language" in preset:
            self._language_edit.setText(str(preset["language"]))
        if "focus_topics" in preset:
            self._focus_edit.setText(str(preset["focus_topics"]))

    def _on_save_preset(self) -> None:
        name, ok = QInputDialog.getText(
            self, "Save Preset", "Preset name:", text=""
        )
        if not ok or not name.strip():
            return
        name = name.strip()
        card_types: List[str] = []
        if self._basic_cb.isChecked():
            card_types.append("basic")
        if self._cloze_cb.isChecked():
            card_types.append("cloze")
        self._cfg.save_preset(name, {
            "max_cards": self._max_cards_spin.value(),
            "difficulty": self._difficulty_combo.currentText(),
            "card_types": card_types,
            "tags": self._tags_edit.text(),
            "style": self._style_combo.currentText(),
            "language": self._language_edit.text().strip() or "en",
            "focus_topics": self._focus_edit.text(),
        })
        self._reload_presets()
        self._preset_combo.setCurrentText(name)

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_text_changed(self) -> None:
        count = len(self._text_edit.toPlainText())
        self._char_counter.setText(f"{count:,} / {self.TEXT_MAX:,} characters")
        if count > self.TEXT_MAX:
            self._char_counter.setStyleSheet("color: red;")
        elif count >= int(self.TEXT_MAX * 0.9):
            self._char_counter.setStyleSheet("color: orange;")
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

    def _on_fetch_url(self) -> None:
        url = self._url_edit.text().strip()
        if not url:
            showWarning("Please enter a URL.", parent=self)
            return
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
            self._url_edit.setText(url)

        self._fetch_btn.setEnabled(False)
        self._url_status_label.setText("Fetching…")
        self._url_text = None

        def on_success(text: str) -> None:
            self._fetch_btn.setEnabled(True)
            self._url_text = text
            chars = len(text)
            over = chars > self.TEXT_MAX
            self._url_status_label.setText(
                f"{chars:,} characters extracted."
                + (" (exceeds 15,000 char limit — text will be truncated)" if over else "")
            )
            self._url_status_label.setStyleSheet("color: red;" if over else "")

        def on_failure(exc: Exception) -> None:
            self._fetch_btn.setEnabled(True)
            self._url_text = None
            self._url_status_label.setText(f"Error: {exc}")
            self._url_status_label.setStyleSheet("color: red;")

        QueryOp(
            parent=self,
            op=lambda col: _fetch_url_text(url),
            success=on_success,
        ).failure(on_failure).with_progress("Fetching URL…").run_in_background()

    # ------------------------------------------------------------------
    # Validation & request assembly
    # ------------------------------------------------------------------

    def _get_input_text(self) -> Optional[str]:
        tab = self._tabs.currentIndex()
        if tab == 0:
            return self._text_edit.toPlainText()
        elif tab == 1:
            if not self._file_path:
                showWarning("Please select a file first.", parent=self)
                return None
            try:
                with open(self._file_path, "r", encoding="utf-8") as fh:
                    return fh.read()
            except OSError as exc:
                showWarning(f"Could not read file:\n{exc}", parent=self)
                return None
        else:  # URL tab
            if not self._url_text:
                showWarning("Please fetch a URL first.", parent=self)
                return None
            return self._url_text

    def _get_tags(self) -> List[str]:
        raw = self._tags_edit.text()
        return [t.strip() for t in raw.split(",") if t.strip()]

    def _get_focus_topics(self) -> List[str]:
        raw = self._focus_edit.text()
        return [t.strip() for t in raw.split(",") if t.strip()]

    def _build_request(self) -> Optional[GenerateRequest]:
        text = self._get_input_text()
        if text is None:
            return None
        text = text.strip()[: self.TEXT_MAX]  # silently truncate URL-fetched text

        if len(text) < self.TEXT_MIN:
            showWarning(
                f"Input text must be at least {self.TEXT_MIN} characters long.\n"
                f"Currently: {len(text)} characters.",
                parent=self,
            )
            return None
        if len(self._get_input_text() or "") > self.TEXT_MAX and self._tabs.currentIndex() == 0:
            showWarning(
                f"Input text must not exceed {self.TEXT_MAX:,} characters.\n"
                f"Currently: {len(self._get_input_text() or ''):,} characters.",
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

        context = self._context_edit.toPlainText().strip()
        if len(context) > 2000:
            showWarning("Context must not exceed 2,000 characters.", parent=self)
            return None

        return GenerateRequest(
            text=text,
            card_types=card_types,  # type: ignore[arg-type]
            max_cards=self._max_cards_spin.value(),
            difficulty=self._difficulty_combo.currentText(),  # type: ignore[arg-type]
            tags=self._get_tags(),
            style=self._style_combo.currentText(),  # type: ignore[arg-type]
            language=self._language_edit.text().strip() or "en",
            focus_topics=self._get_focus_topics(),
            context=context,
        )

    # ------------------------------------------------------------------
    # Generate dispatch
    # ------------------------------------------------------------------

    def _on_generate(self) -> None:
        request = self._build_request()
        if request is None:
            return

        self._cfg.set("last_used_tab", self._tabs.currentIndex())
        cfg = self._cfg
        self._generate_btn.setEnabled(False)

        if cfg.is_smoke():
            from ..core import smoke as smoke_mod
            op_fn = lambda col: smoke_mod.generate_mock_response(request)
            label = "[SMOKE] Generating mock cards…"
        elif cfg.is_local():
            from ..core import local_client
            base_url = str(cfg.get("local_base_url", "http://localhost:11434/v1"))
            model = str(cfg.get("local_model", "llama3"))
            timeout = int(cfg.get("local_timeout_seconds", 120))
            op_fn = lambda col: local_client.generate(base_url, model, request, timeout)
            label = f"Generating cards via local model ({model})…"
        else:
            base_url = cfg.get_active_base_url()
            timeout = cfg.get_timeout()
            extra_headers = cfg.get_headers()
            op_fn = lambda col: api_client.generate(base_url, request, timeout, extra_headers)
            label = "Generating cards…"

        QueryOp(
            parent=self,
            op=op_fn,
            success=self._on_generate_success,
        ).failure(self._on_generate_failure).with_progress(label).run_in_background()

    def _on_generate_success(self, response: ApiResponse) -> None:
        self._generate_btn.setEnabled(True)
        if not response.cards:
            showWarning(
                "The API returned no cards. Try adjusting your input or settings.",
                parent=self,
            )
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
            if exc.status_code == 401:
                showWarning(
                    "Authentication failed (HTTP 401).\n\n"
                    "Check your API key in Tools → Card Generator → Settings.",
                    parent=self,
                )
            elif exc.status_code == 429:
                showWarning(
                    "Rate limit or quota exceeded (HTTP 429).\n\n"
                    "You may have reached your usage limit for this period.",
                    parent=self,
                )
            else:
                showWarning(
                    f"The server returned an error (HTTP {exc.status_code}):\n{exc.detail}",
                    parent=self,
                )
        elif isinstance(exc, NetworkError):
            showWarning(
                f"Could not reach the backend:\n{exc}\n\n"
                "Check that the server is running and the URL in Settings is correct.",
                parent=self,
            )
        elif isinstance(exc, MalformedResponseError):
            showWarning(
                f"The server returned an unexpected response:\n{exc}",
                parent=self,
            )
        else:
            showWarning(f"An unexpected error occurred:\n{exc}", parent=self)
