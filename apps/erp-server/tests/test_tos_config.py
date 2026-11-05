import json
import os
import subprocess
import sys

import pytest
from django.core.exceptions import ImproperlyConfigured


def config():
    return {
        "version": "test-v1",
        "TOS_ENDPOINT": "test-endpoint",
        "TOS_REGION": "test-region",
        "TOS_BUCKET_NAME": "test-bucket",
        "TOS_ACCESS_KEY": "fake-access",
        "TOS_SECRET_KEY": "fake-secret",
        "TOS_KEY_PREFIX": "test-prefix",
    }


def load(path):
    from erp_server.settings.tos import load_tos_config

    return load_tos_config(str(path))


def test_shared_config_valid_and_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config()))
    parsed = load(path)
    assert parsed["version"] == "test-v1"
    assert parsed["TOS_ENABLED"] is True
    assert parsed["TOS_SIGNED_URL_EXPIRE_SECONDS"] == 3600


@pytest.mark.parametrize(
    "change",
    [
        {"TOS_SECRET_KEY": ""},
        {"TOS_ENABLED": "true"},
        {"TOS_SIGNED_URL_EXPIRE_SECONDS": True},
        {"TOS_SIGNED_URL_EXPIRE_SECONDS": 59},
        {"TOS_SIGNED_URL_EXPIRE_SECONDS": 3601},
        {"DATABASES": "secret-value"},
        {"TOS_REGION": None},
        {"TOS_KEY_PREFIX": "../escape"},
    ],
)
def test_shared_config_rejects_invalid_values_without_secrets(tmp_path, change):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({**config(), **change}))
    with pytest.raises(ImproperlyConfigured, match="^tos_config_invalid$"):
        load(path)


@pytest.mark.parametrize("body", ["[]", "{bad", '{"version":"secret","version":"duplicate"}'])
def test_shared_config_rejects_invalid_json(tmp_path, body):
    path = tmp_path / "config.json"
    path.write_text(body)
    with pytest.raises(ImproperlyConfigured, match="^tos_config_invalid$"):
        load(path)


def test_shared_config_missing_file_fails_closed(tmp_path):
    with pytest.raises(ImproperlyConfigured, match="^tos_config_invalid$"):
        load(tmp_path / "missing")


def test_base_settings_uses_explicit_shared_file_over_environment(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config()))
    environment = {
        **os.environ,
        "TOS_CONFIG_FILE": str(path),
        "TOS_ENABLED": "false",
        "TOS_BUCKET_NAME": "old-env-bucket",
        "FEISHU_PROJECT_APP_CONFIG_FILE": "",
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from erp_server.settings import base; "
                "print(base.TOS_CONFIG_VERSION,base.TOS_BUCKET_NAME,base.TOS_ENABLED,"
                "base.STORAGES['default']['BACKEND'])"
            ),
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    assert (
        result.stdout.strip() == "test-v1 test-bucket True modules.integration.storage.TOSStorage"
    )
