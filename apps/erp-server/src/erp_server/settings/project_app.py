"""Strict, explicit shared project-app configuration; never load arbitrary settings."""

import json
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def load_project_app_config(path: str) -> dict[str, str]:
    def unique_pairs(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate key")
            value[key] = item
        return value

    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
        expected = {"FEISHU_PROJECT_APP_ID", "FEISHU_PROJECT_APP_SECRET", "version"}
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError("invalid keys")
        if any(not isinstance(item, str) or not item.strip() for item in value.values()):
            raise ValueError("invalid values")
        return value
    except (OSError, ValueError, RecursionError):
        raise ImproperlyConfigured("project_app_config_invalid") from None
