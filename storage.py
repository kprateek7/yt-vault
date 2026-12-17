"""Persistent settings and download queue storage for YT Vault."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

APP_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "YTVault"
SETTINGS_FILE = APP_DATA_DIR / "settings.json"
QUEUE_FILE = APP_DATA_DIR / "queue.json"

DEFAULT_DOWNLOAD_DIR = str(Path.home() / "Videos" / "YTVault")

DEFAULT_SETTINGS: dict[str, Any] = {
    "download_dir": DEFAULT_DOWNLOAD_DIR,
    "quality": "Best Quality (MP4)",
    "skip_existing": True,
    "embed_metadata": True,
    "watch_clipboard": False,
}


def ensure_app_dir() -> None:
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict[str, Any]:
    ensure_app_dir()
    settings = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            with SETTINGS_FILE.open("r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                settings.update(saved)
        except (OSError, json.JSONDecodeError):
            pass
    return settings


def save_settings(settings: dict[str, Any]) -> None:
    ensure_app_dir()
    try:
        with SETTINGS_FILE.open("w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
    except OSError:
        pass


def load_queue() -> list[dict[str, Any]]:
    ensure_app_dir()
    if not QUEUE_FILE.exists():
        return []
    try:
        with QUEUE_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            # Reset any stale transient states from an abrupt exit
            for item in data:
                if item.get("status") in ("downloading", "fetching", "merging"):
                    item["status"] = "queued"
                    item["progress"] = 0.0
                    item["detail"] = "Queued"
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return []


def save_queue(items: list[dict[str, Any]]) -> None:
    ensure_app_dir()
    try:
        with QUEUE_FILE.open("w", encoding="utf-8") as f:
            json.dump(items, f, indent=2)
    except OSError:
        pass
