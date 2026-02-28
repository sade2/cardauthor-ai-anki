#!/usr/bin/env python3
"""
deploy.py — Copy the Card Generator addon to Anki's addons21 folder.

Usage:
    python deploy.py            # normal deploy
    python deploy.py --smoke    # deploy with smoke_mode: true (mock API)

Supports Windows, macOS, and Linux. Fully replaces any existing installation.
"""

import argparse
import json
import os
import platform
import shutil
import sys
from pathlib import Path

# The folder name the addon will get inside addons21/
ADDON_NAME = "card_generator"

# Items to include in the deployment (relative to repo root)
INCLUDE = [
    "__init__.py",
    "config.json",
    "manifest.json",
    "core",
    "ui",
    "user_files",
]

# Directory names and file extensions to skip when copying
SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "env", "memory", ".context"}
SKIP_EXTENSIONS = {".pyc", ".pyo", ".pyd"}


# ---------------------------------------------------------------------------
# Platform detection
# ---------------------------------------------------------------------------

def find_addons_dir() -> Path:
    system = platform.system()

    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        if not appdata:
            _die("The %APPDATA% environment variable is not set.")
        return Path(appdata) / "Anki2" / "addons21"

    if system == "Darwin":  # macOS
        return Path.home() / "Library" / "Application Support" / "Anki2" / "addons21"

    if system == "Linux":
        # Respect XDG_DATA_HOME if set
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) if xdg else Path.home() / ".local" / "share"
        return base / "Anki2" / "addons21"

    _die(f"Unsupported platform: {system!r}")


# ---------------------------------------------------------------------------
# Copy helpers
# ---------------------------------------------------------------------------

def _copy_tree(src: Path, dst: Path, repo_root: Path) -> int:
    """
    Recursively copy src into dst, skipping excluded dirs/extensions.
    Returns the number of files copied.
    """
    count = 0
    if src.is_dir():
        if src.name in SKIP_DIRS:
            return 0
        dst.mkdir(parents=True, exist_ok=True)
        for child in sorted(src.iterdir()):
            count += _copy_tree(child, dst / child.name, repo_root)
    elif src.is_file():
        if src.suffix in SKIP_EXTENSIONS:
            return 0
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        rel = src.relative_to(repo_root)
        print(f"  {rel}")
        count += 1
    return count


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _die(msg: str) -> None:
    print(f"\nError: {msg}", file=sys.stderr)
    sys.exit(1)


def _hr(char: str = "─", width: int = 52) -> str:
    return char * width


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _patch_smoke_config(dest: Path) -> None:
    """Overwrite smoke_mode: true in the installed config.json."""
    config_path = dest / "config.json"
    with open(config_path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["smoke_mode"] = True
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=4)
    print(f"  smoke_mode set to true in installed config.json")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Deploy the Card Generator addon to Anki's addons21 folder."
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Enable smoke mode: the addon will mock API responses instead of "
             "calling the real backend. For local development only.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).parent.resolve()
    addons_dir = find_addons_dir()
    dest = addons_dir / ADDON_NAME

    print(_hr("═"))
    print("  Card Generator — local deploy")
    print(_hr("═"))
    print(f"  Platform : {platform.system()}")
    print(f"  Addons   : {addons_dir}")
    print(f"  Target   : {dest}")
    if args.smoke:
        print(f"  Mode     : SMOKE (mock API responses)")
    print(_hr())

    if not addons_dir.exists():
        _die(
            f"Anki addons folder not found:\n  {addons_dir}\n"
            "  Run Anki at least once so it creates the folder."
        )

    # Remove existing installation
    if dest.exists():
        print(f"Removing existing installation…")
        shutil.rmtree(dest)

    dest.mkdir(parents=True)

    # Copy each included item
    print("Copying files…")
    total = 0
    for name in INCLUDE:
        src = repo_root / name
        if not src.exists():
            print(f"  (skip) {name}  — not found in repo")
            continue
        total += _copy_tree(src, dest / name, repo_root)

    # Patch config after copy so the repo file is never modified
    if args.smoke:
        _patch_smoke_config(dest)

    print(_hr())
    print(f"  {total} file(s) copied to {dest}")
    print()
    if args.smoke:
        print("  [SMOKE MODE] API calls are mocked. Restart Anki to load.")
    else:
        print("  Restart Anki to load the updated addon.")
    print(_hr("═"))


if __name__ == "__main__":
    main()
