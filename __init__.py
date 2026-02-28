"""
Card Generator — Anki addon entry point.

Registers a "Card Generator" item in the Tools menu that opens the
generation dialog. Initialization is deferred to the `profile_did_open`
hook so that mw.col (the collection) is available by the time the user
interacts with the addon.
"""

from __future__ import annotations

from aqt import gui_hooks, mw
from aqt.qt import QAction, qconnect


def _open_generator() -> None:
    """Lazily import and open the generator dialog."""
    # Lazy import keeps Anki startup fast and avoids importing Qt widgets
    # before the profile (and thus the collection) is ready.
    from .ui.generator_dialog import GeneratorDialog
    dialog = GeneratorDialog(mw)
    dialog.exec()


def _on_profile_loaded() -> None:
    """Called once per profile load. Adds the Tools menu item."""
    action = QAction("Card Generator", mw)
    qconnect(action.triggered, _open_generator)
    mw.form.menuTools.addAction(action)

    # Allow users to open the config dialog from Add-ons manager
    mw.addonManager.setConfigAction(__name__, _open_config)


def _open_config() -> None:
    """Open the built-in JSON config editor."""
    # The default Anki config editor is triggered automatically when no
    # custom action is set. Here we override it so we can potentially
    # show a custom settings dialog in a future phase.  For now, fall
    # back to the default behaviour.
    mw.addonManager.setConfigAction(__name__, None)  # reset to default
    # Re-trigger the default config editor
    mw.addonManager.onAddonConfig(__name__)


gui_hooks.profile_did_open.append(_on_profile_loaded)
