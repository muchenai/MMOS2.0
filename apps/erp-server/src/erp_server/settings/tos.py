"""Load only the explicitly supported shared TOS configuration keys."""

import json
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

REQUIRED = {
    "version",
    "TOS_ENDPOINT",
    "TOS_REGION",
    "TOS_BUCKET_NAME",
    "TOS_ACCESS_KEY",
    "TOS_SECRET_KEY",
    "TOS_KEY_PREFIX",
}
OPTIONAL = {
    "TOS_ENABLED",
    "TOS_SECURITY_TOKEN",
    "TOS_CUSTOM_DOMAIN",
    "TOS_SIGNED_URL_EXPIRE_SECONDS",
}


def load_tos_config(path: str) -> dict:
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate")
            result[key] = value
        return result

    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
        if not isinstance(value, dict) or not value.keys() >= REQUIRED:
            raise ValueError("keys")
        if value.keys() - REQUIRED - OPTIONAL:
            raise ValueError("keys")
        if any(not isinstance(value[key], str) or not value[key].strip() for key in REQUIRED):
            raise ValueError("string")
        for key in ("TOS_SECURITY_TOKEN", "TOS_CUSTOM_DOMAIN"):
            if key in value and not isinstance(value[key], str):
                raise ValueError("string")
        value.setdefault("TOS_ENABLED", True)
        value.setdefault("TOS_SECURITY_TOKEN", "")
        value.setdefault("TOS_CUSTOM_DOMAIN", "")
        value.setdefault("TOS_SIGNED_URL_EXPIRE_SECONDS", 3600)
        if not isinstance(value["TOS_ENABLED"], bool):
            raise ValueError("boolean")
        expiry = value["TOS_SIGNED_URL_EXPIRE_SECONDS"]
        if type(expiry) is not int or not 60 <= expiry <= 3600:
            raise ValueError("expiry")
        prefix = value["TOS_KEY_PREFIX"].rstrip("/")
        if (
            not prefix
            or "\\" in prefix
            or ":" in prefix
            or any(part in {"", ".", ".."} for part in prefix.split("/"))
            or any(ord(char) < 32 for char in prefix)
        ):
            raise ValueError("prefix")
        return value
    except (OSError, ValueError, RecursionError):
        raise ImproperlyConfigured("tos_config_invalid") from None
