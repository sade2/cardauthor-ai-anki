"""
SettingsDialog — Configuration UI for the Card Generator addon.

Replaces the raw JSON editor with a proper two-tab dialog:
  - Connection tab: provider selection, API key, URLs, timeouts, Test Connection
  - Defaults tab: generation defaults and developer options

All reads/writes go through ConfigManager so the source of truth stays
in meta.json (never in the synced collection conf).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import List, Optional

from aqt.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    Qt,
    qconnect,
)
from aqt.operations import QueryOp
from aqt.utils import showInfo, showWarning

from ..core.config_manager import ConfigManager


class SettingsDialog(QDialog):
    """Two-tab settings dialog for the Card Generator addon."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Card Generator — Settings")
        self.setMinimumWidth(500)
        self._cfg = ConfigManager()
        self._build_ui()
        self._load_values()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        tabs = QTabWidget()
        tabs.addTab(self._build_connection_tab(), "Connection")
        tabs.addTab(self._build_defaults_tab(), "Defaults")
        root.addWidget(tabs)

        root.addLayout(self._build_button_row())

    def _build_connection_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)

        # Provider selection
        provider_group = QGroupBox("Provider")
        provider_layout = QHBoxLayout(provider_group)
        self._hosted_radio = QRadioButton("Hosted (cloud API)")
        self._local_radio = QRadioButton("Local (Ollama / LM Studio)")
        provider_layout.addWidget(self._hosted_radio)
        provider_layout.addWidget(self._local_radio)
        provider_layout.addStretch()
        qconnect(self._hosted_radio.toggled, self._on_provider_toggled)
        layout.addWidget(provider_group)

        # Hosted settings
        self._hosted_group = QGroupBox("Hosted API Settings")
        hosted_form = QFormLayout(self._hosted_group)

        self._api_key_edit = QLineEdit()
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_edit.setPlaceholderText("Leave blank if no key required")
        key_row = QHBoxLayout()
        key_row.addWidget(self._api_key_edit, stretch=1)
        self._show_key_btn = QPushButton("Show")
        self._show_key_btn.setCheckable(True)
        self._show_key_btn.setMaximumWidth(52)
        qconnect(self._show_key_btn.toggled, self._toggle_key_visibility)
        key_row.addWidget(self._show_key_btn)
        hosted_form.addRow("API Key:", key_row)

        key_note = QLabel(
            "<i>Stored locally in meta.json — never synced to AnkiWeb.</i>"
        )
        key_note.setWordWrap(True)
        hosted_form.addRow("", key_note)

        self._api_url_edit = QLineEdit()
        self._api_url_edit.setPlaceholderText("http://localhost:8000")
        hosted_form.addRow("API URL:", self._api_url_edit)

        self._api_timeout_spin = QSpinBox()
        self._api_timeout_spin.setRange(5, 300)
        self._api_timeout_spin.setSuffix(" s")
        hosted_form.addRow("Timeout:", self._api_timeout_spin)

        self._test_hosted_btn = QPushButton("Test Connection")
        qconnect(self._test_hosted_btn.clicked, self._test_hosted_connection)
        hosted_form.addRow("", self._test_hosted_btn)
        layout.addWidget(self._hosted_group)

        # Local settings
        self._local_group = QGroupBox("Local Model Settings")
        local_form = QFormLayout(self._local_group)

        self._local_url_edit = QLineEdit()
        self._local_url_edit.setPlaceholderText("http://localhost:11434/v1")
        local_form.addRow("Base URL:", self._local_url_edit)

        model_row = QHBoxLayout()
        self._local_model_combo = QComboBox()
        self._local_model_combo.setEditable(True)
        self._local_model_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        fetch_btn = QPushButton("Fetch Models")
        fetch_btn.setMinimumWidth(100)
        qconnect(fetch_btn.clicked, self._fetch_local_models)
        model_row.addWidget(self._local_model_combo, stretch=1)
        model_row.addWidget(fetch_btn)
        local_form.addRow("Model:", model_row)

        self._local_timeout_spin = QSpinBox()
        self._local_timeout_spin.setRange(10, 600)
        self._local_timeout_spin.setSuffix(" s")
        local_form.addRow("Timeout:", self._local_timeout_spin)

        self._test_local_btn = QPushButton("Test Connection")
        qconnect(self._test_local_btn.clicked, self._test_local_connection)
        local_form.addRow("", self._test_local_btn)
        layout.addWidget(self._local_group)

        layout.addStretch()
        return tab

    def _build_defaults_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        self._default_max_cards_spin = QSpinBox()
        self._default_max_cards_spin.setRange(1, 25)
        form.addRow("Default max cards:", self._default_max_cards_spin)

        self._default_difficulty_combo = QComboBox()
        self._default_difficulty_combo.addItems(["easy", "standard", "hard"])
        form.addRow("Default difficulty:", self._default_difficulty_combo)

        types_row = QHBoxLayout()
        self._default_basic_cb = QCheckBox("Basic")
        self._default_cloze_cb = QCheckBox("Cloze")
        types_row.addWidget(self._default_basic_cb)
        types_row.addWidget(self._default_cloze_cb)
        types_row.addStretch()
        form.addRow("Default card types:", types_row)

        self._smoke_cb = QCheckBox(
            "Enable smoke mode (mock API — for development only)"
        )
        form.addRow("Developer:", self._smoke_cb)

        return tab

    def _build_button_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch()
        cancel_btn = QPushButton("Cancel")
        qconnect(cancel_btn.clicked, self.reject)
        save_btn = QPushButton("Save")
        save_btn.setDefault(True)
        qconnect(save_btn.clicked, self._on_save)
        row.addWidget(cancel_btn)
        row.addWidget(save_btn)
        return row

    # ------------------------------------------------------------------
    # Load / save
    # ------------------------------------------------------------------

    def _load_values(self) -> None:
        cfg = self._cfg

        is_local = cfg.is_local()
        self._local_radio.setChecked(is_local)
        self._hosted_radio.setChecked(not is_local)
        self._update_provider_groups(is_local)

        self._api_key_edit.setText(str(cfg.get("api_key", "")))
        self._api_url_edit.setText(str(cfg.get("api_base_url", "http://localhost:8000")))
        self._api_timeout_spin.setValue(int(cfg.get("api_timeout_seconds", 30)))

        self._local_url_edit.setText(
            str(cfg.get("local_base_url", "http://localhost:11434/v1"))
        )
        current_model = str(cfg.get("local_model", "llama3"))
        self._local_model_combo.addItem(current_model)
        self._local_model_combo.setCurrentText(current_model)
        self._local_timeout_spin.setValue(int(cfg.get("local_timeout_seconds", 120)))

        self._default_max_cards_spin.setValue(int(cfg.get("default_max_cards", 10)))
        self._default_difficulty_combo.setCurrentText(
            str(cfg.get("default_difficulty", "standard"))
        )
        default_types: List[str] = list(
            cfg.get("default_card_types", ["basic", "cloze"])
        )
        self._default_basic_cb.setChecked("basic" in default_types)
        self._default_cloze_cb.setChecked("cloze" in default_types)

        self._smoke_cb.setChecked(bool(cfg.get("smoke_mode", False)))

    def _on_save(self) -> None:
        default_types = []
        if self._default_basic_cb.isChecked():
            default_types.append("basic")
        if self._default_cloze_cb.isChecked():
            default_types.append("cloze")

        self._cfg.update({
            "provider": "local" if self._local_radio.isChecked() else "hosted",
            "api_key": self._api_key_edit.text().strip(),
            "api_base_url": self._api_url_edit.text().strip(),
            "api_timeout_seconds": self._api_timeout_spin.value(),
            "local_base_url": self._local_url_edit.text().strip(),
            "local_model": self._local_model_combo.currentText().strip(),
            "local_timeout_seconds": self._local_timeout_spin.value(),
            "default_max_cards": self._default_max_cards_spin.value(),
            "default_difficulty": self._default_difficulty_combo.currentText(),
            "default_card_types": default_types,
            "smoke_mode": self._smoke_cb.isChecked(),
        })
        self.accept()

    # ------------------------------------------------------------------
    # Provider toggle
    # ------------------------------------------------------------------

    def _on_provider_toggled(self, checked: bool) -> None:
        self._update_provider_groups(self._local_radio.isChecked())

    def _update_provider_groups(self, is_local: bool) -> None:
        self._hosted_group.setVisible(not is_local)
        self._local_group.setVisible(is_local)

    def _toggle_key_visibility(self, checked: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        self._api_key_edit.setEchoMode(mode)
        self._show_key_btn.setText("Hide" if checked else "Show")

    # ------------------------------------------------------------------
    # Test Connection
    # ------------------------------------------------------------------

    def _test_hosted_connection(self) -> None:
        base_url = self._api_url_edit.text().strip()
        url = base_url.rstrip("/") + "/v1/health"

        def do_check(_col=None):
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read())

        def on_success(data: dict) -> None:
            status = data.get("status", "unknown")
            version = data.get("version", "")
            msg = f"Connection successful!\nStatus: {status}"
            if version:
                msg += f"\nVersion: {version}"
            showInfo(msg, parent=self)

        def on_failure(exc: Exception) -> None:
            showWarning(f"Connection failed:\n{exc}", parent=self)

        self._test_hosted_btn.setEnabled(False)
        self._test_hosted_btn.setText("Testing…")

        def wrapped_success(data):
            self._test_hosted_btn.setEnabled(True)
            self._test_hosted_btn.setText("Test Connection")
            on_success(data)

        def wrapped_failure(exc):
            self._test_hosted_btn.setEnabled(True)
            self._test_hosted_btn.setText("Test Connection")
            on_failure(exc)

        QueryOp(parent=self, op=lambda col: do_check(), success=wrapped_success).failure(
            wrapped_failure
        ).with_progress("Testing connection…").run_in_background()

    def _test_local_connection(self) -> None:
        base_url = self._local_url_edit.text().strip()
        url = base_url.rstrip("/") + "/models"

        def do_check(_col=None):
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read())

        def on_success(data: dict) -> None:
            models = [m["id"] for m in data.get("data", []) if "id" in m]
            if models:
                showInfo(
                    f"Connection successful!\nAvailable models:\n"
                    + "\n".join(f"  • {m}" for m in models[:10]),
                    parent=self,
                )
            else:
                showInfo("Connection successful! (No models listed)", parent=self)

        def on_failure(exc: Exception) -> None:
            showWarning(f"Connection failed:\n{exc}", parent=self)

        self._test_local_btn.setEnabled(False)
        self._test_local_btn.setText("Testing…")

        def wrapped_success(data):
            self._test_local_btn.setEnabled(True)
            self._test_local_btn.setText("Test Connection")
            on_success(data)

        def wrapped_failure(exc):
            self._test_local_btn.setEnabled(True)
            self._test_local_btn.setText("Test Connection")
            on_failure(exc)

        QueryOp(parent=self, op=lambda col: do_check(), success=wrapped_success).failure(
            wrapped_failure
        ).with_progress("Testing connection…").run_in_background()

    def _fetch_local_models(self) -> None:
        base_url = self._local_url_edit.text().strip()

        def do_fetch(_col=None):
            from ..core import local_client
            return local_client.list_models(base_url, timeout=10)

        def on_success(models: list) -> None:
            if not models:
                showWarning(
                    "No models returned. Check that the local server is running "
                    "and the Base URL is correct.",
                    parent=self,
                )
                return
            current = self._local_model_combo.currentText()
            self._local_model_combo.clear()
            for m in models:
                self._local_model_combo.addItem(m)
            if current in models:
                self._local_model_combo.setCurrentText(current)

        def on_failure(exc: Exception) -> None:
            showWarning(f"Could not fetch models:\n{exc}", parent=self)

        QueryOp(parent=self, op=do_fetch, success=on_success).failure(
            on_failure
        ).with_progress("Fetching models…").run_in_background()
