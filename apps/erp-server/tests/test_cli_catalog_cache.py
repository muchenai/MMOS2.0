import json
from pathlib import Path

import pytest
from tests.test_cli_auth import pair, post

from erp_server.command_contracts import OperationSpec
from modules.assistant.services import command_manifest, command_schema

pytest_plugins = ["tests.test_cli_auth"]
SNAPSHOT = Path(__file__).resolve().parents[3] / "contracts/cli/manifest.json"


def test_discovery_matches_offline_contract_for_domain_group_and_unknown_filter():
    contract = json.loads(SNAPSHOT.read_bytes())
    for key in (None, "", "annotation", "file", "unknown-domain"):
        expected = [
            spec
            for spec in contract["commands"]
            if not key or key in (spec["domain"], spec["group"])
        ]
        assert command_manifest(domain=key) == {**contract, "commands": expected}


def test_warm_schema_and_filtered_catalog_share_only_immutable_data(monkeypatch):
    from modules.assistant import catalog

    catalog._documents.cache_clear()
    catalog._metadata.cache_clear()
    built = []
    make_manifest = OperationSpec.manifest

    def count_build(spec):
        built.append(spec.command_id)
        return make_manifest(spec)

    monkeypatch.setattr(OperationSpec, "manifest", count_build)
    assert command_manifest(domain="unknown-domain")["commands"] == []
    assert built == []
    expected = next(
        item
        for item in json.loads(SNAPSHOT.read_bytes())["commands"]
        if item["command_id"] == "file.upload"
    )
    assert command_schema("file.upload") == expected
    assert built == ["file.upload"]
    page = command_manifest(domain="file")
    wanted = sorted(item["command_id"] for item in page["commands"])
    assert sorted(built) == wanted
    upload = next(item for item in page["commands"] if item["command_id"] == "file.upload")
    assert upload == expected
    upload["input_schema"].clear()
    upload["binary_spec"].clear()
    page["domains"].clear()
    page["scopes"][0]["commands"].clear()
    page["scope_presets"][0]["scopes"].clear()
    assert command_schema("file.upload") == expected
    fresh = command_manifest(domain="file")
    assert (
        fresh["domains"] and fresh["scopes"][0]["commands"] and fresh["scope_presets"][0]["scopes"]
    )
    assert next(row for row in fresh["commands"] if row["command_id"] == "file.upload") == expected
    assert sorted(built) == wanted


@pytest.fixture(autouse=True)
def _private_catalog_test_cache(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "cli-catalog-cache-tests",
        }
    }


@pytest.mark.django_db
def test_warm_catalog_still_requires_current_grant(client, employee):
    actor, browser = employee
    _, tokens = pair(client, browser, scopes=["project:read"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    url = "/api/v1/assistant/commands"
    first = client.get(url, {"domain": "file"}, **headers)
    second = client.get(url, {"domain": "file"}, **headers)
    assert first.status_code == second.status_code == 200
    assert first.json()["data"] == second.json()["data"]
    assert first.json()["meta"]["request_id"] != second.json()["meta"]["request_id"]
    denied = post(
        client, url + "/quotation.context/invoke", {"params": {"project_id": 1}}, **headers
    )
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "SCOPE_DENIED"
    _, other = pair(client, browser, scopes=["project:read"])
    other_headers = {"HTTP_AUTHORIZATION": "Bearer " + other["access_token"]}
    revoked = post(browser, f"/api/v1/iam/cli/grants/{tokens['grant_id']}/revoke", {})
    assert revoked.status_code == 200
    assert client.get(url, {"domain": "file"}, **headers).status_code == 401
    assert client.get(url + "/file.upload/schema", **other_headers).status_code == 200
    actor.auth_version += 1
    actor.save(update_fields=["auth_version"])
    assert client.get(url, {"domain": "file"}, **other_headers).status_code == 401
    assert client.get(url + "/file.upload/schema", **other_headers).status_code == 401
