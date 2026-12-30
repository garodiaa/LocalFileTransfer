"""
Configuration management for Local File Transfer.
Loads and saves settings from config.json with sensible defaults.
"""

import json
import os
import sys
import threading

def _get_config_path():
    if getattr(sys, "frozen", False):
        app_dir = os.path.dirname(sys.executable)
        cfg_path = os.path.join(app_dir, "config.json")
        try:
            # Check if directory is writable
            test_path = os.path.join(app_dir, ".write_test")
            with open(test_path, "w") as f:
                f.write("test")
            os.remove(test_path)
            return cfg_path
        except OSError:
            appdata = os.getenv("APPDATA", os.path.expanduser("~"))
            target_dir = os.path.join(appdata, "LocalFileTransfer")
            os.makedirs(target_dir, exist_ok=True)
            return os.path.join(target_dir, "config.json")
    else:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

CONFIG_FILE = _get_config_path()

DEFAULT_CONFIG = {
    "upload_folder": "",
    "port": 8000,
    "host": "0.0.0.0",
    "pin": "",
    "max_upload_size_mb": 8192,
    "thumbnail_size": 200,
    "concurrent_uploads": 3,
    "overwrite_existing": False,
}

# Allowed range for each integer setting
_INT_RANGES = {
    "port": (1, 65535),
    "max_upload_size_mb": (1, 1024 * 1024),
    "thumbnail_size": (16, 2048),
    "concurrent_uploads": (1, 10),
}

_lock = threading.Lock()
_config = None


def validate_updates(updates):
    """Return an error message for the first invalid setting, or None if all are valid."""
    for key, value in updates.items():
        if key in _INT_RANGES:
            low, high = _INT_RANGES[key]
            # bool is a subclass of int, so exclude it explicitly
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                return f"{key} must be a whole number from {low} to {high}."
        elif key in DEFAULT_CONFIG and type(value) is not type(DEFAULT_CONFIG[key]):
            expected = "true or false" if isinstance(DEFAULT_CONFIG[key], bool) else "text"
            return f"{key} must be {expected}."
    return None


def load_config():
    """Load configuration from disk, merging with defaults."""
    global _config
    with _lock:
        _config = dict(DEFAULT_CONFIG)
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    # Keep the default for any saved value that is invalid
                    _config.update({
                        k: v for k, v in saved.items() if validate_updates({k: v}) is None
                    })
            except (json.JSONDecodeError, OSError):
                pass  # Use defaults on corrupted file
        return dict(_config)


def save_config(cfg=None):
    """Save configuration to disk."""
    global _config
    with _lock:
        if cfg is not None:
            _config = dict(cfg)
        to_save = dict(_config) if _config else dict(DEFAULT_CONFIG)
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(to_save, f, indent=4, ensure_ascii=False)
        except OSError as e:
            print(f"[Config] Failed to save: {e}")


def get_config():
    """Get current configuration (read-only copy)."""
    with _lock:
        if _config is None:
            load_config()
        return dict(_config)


def update_config(updates: dict):
    """Update specific config keys and save."""
    global _config
    with _lock:
        if _config is None:
            _config = dict(DEFAULT_CONFIG)
        _config.update(updates)
    save_config()
    return get_config()
