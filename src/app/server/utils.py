"""Shared utilities for UGreenLedPilot."""

import json
import os
import tempfile


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f'Load failed: {path} — {e}')
    return default


def save_json(path, data):
    """Replace a complete JSON file atomically; keep the old file on failure."""
    temp_path = None
    try:
        dirname = os.path.dirname(os.path.abspath(path))
        os.makedirs(dirname, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                         dir=dirname, prefix='.pilot-', delete=False) as f:
            temp_path = f.name
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
        temp_path = None
        return True
    except Exception as e:
        print(f'Save FAILED: {path} - {e}')
        return False
    finally:
        if temp_path is not None:
            try:
                os.remove(temp_path)
            except OSError:
                pass


def remove_file(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except IOError as e:
        return str(e)
    return None
