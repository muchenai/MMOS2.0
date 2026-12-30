"""旧 CLI 入口提供办理指引，授权、计划与执行回执仍归属各自命令。"""

from dataclasses import replace

import pytest
from tests.test_cli_auth import pair, post

from modules.assistant import registry, services
from modules.assistant.models import CommandExecution, CommandPlan

pytest_plugins = ["tests.test_cli_auth"]
ROOT = "/api/v1/assistant"


def test_only_retired_business_entries_declare_available_targets():
    specs = services.command_specs()
    mapped = [spec for spec in specs.values() if spec.replacement_commands]
    assert len(mapped) == 15
    creation = specs["project.create"]
    assert "application.unified" in creation.reason
    assert {"application.unified", "requirement.claim", "subproject.application.save"} <= set(
        creation.replacement_commands
    )
    assert all(spec.availability == "not_enabled" for spec in mapped)
    assert all(
        specs[target].availability == "available"
        for spec in mapped
        for target in spec.manifest()["replacement_commands"]
    )
    disabled_without_targets = {
        spec.command_id
        for spec in specs.values()
        if spec.availability == "not_enabled" and "replacement_commands" not in spec.manifest()
    }
    assert disabled_without_targets == {
        "project.manual-close",
        "acceptance.batch-approve.preview",
        "acceptance.batch-approve",
        "settlement.receipt.reverse",
        "settlement.allocation.reverse",
        "hr.candidate.confirmations.list",
        "hr.candidate.confirmations.confirm",
        "hr.candidate.copy-supplement",
        "hr.onboarding.registration-options",
        "hr.onboarding.register",
        "integration.feishu.outing-approvals.preview",
        "integration.feishu.outing-approvals.local-submissions.create",
    }
    registry.validate_registry_integrity()


@pytest.mark.parametrize(
    "source,targets",
    [
        ("project.create", ("not.a.command",)),
        ("project.create", ("settlement.receipt.reverse",)),
        ("project.create", ("project.list", "project.list")),
        ("project.list", ("project.get",)),
    ],
)
def test_registry_rejects_unusable_or_ambiguous_migration_metadata(monkeypatch, source, targets):
    specs = services.command_specs().copy()
    specs[source] = replace(specs[source], replacement_commands=targets)
    monkeypatch.setattr(registry, "all_command_specs", lambda: specs)
    with pytest.raises(ValueError, match="replacement"):
        registry.validate_registry_integrity()


@pytest.mark.django_db
def test_retired_invocations_and_plans_return_guidance_without_writing(client, employee):
    _, browser = employee
    migrated = [spec for spec in services.command_specs().values() if spec.replacement_commands]
    _, tokens = pair(client, browser, sorted({spec.scope for spec in migrated}))
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    for spec in migrated:
        body = {"params": {}, "operation_revision": spec.operation_revision}
        for path, extra in (
            (f"commands/{spec.command_id}/invoke", {"idempotency_key": "original-key"}),
            ("plans", {"command_id": spec.command_id}),
        ):
            response = post(client, f"{ROOT}/{path}", body | extra, **headers)
            assert response.status_code == 409, spec.command_id
            error = response.json()["error"]
            assert error["code"] == "COMMAND_NOT_ENABLED"
            assert all(target in error["hint"] for target in spec.replacement_commands)
    assert not CommandPlan.objects.exists()
    assert not CommandExecution.objects.exists()


@pytest.mark.django_db
def test_old_receipt_scope_and_lookup_remain_bound_to_the_original_command(client, employee):
    actor, browser = employee
    old = services.command_specs()["settlement.receipt.create"]
    target = services.command_specs()["settlement.income.create"]
    _, tokens = pair(client, browser, [old.scope])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    planned = post(
        client,
        f"{ROOT}/plans",
        {
            "command_id": target.command_id,
            "params": {},
            "operation_revision": target.operation_revision,
        },
        **headers,
    )
    assert planned.status_code == 403
    assert planned.json()["error"]["code"] == "SCOPE_DENIED"
    assert not CommandPlan.objects.exists()

    # 同一操作者在另一命令下已有同键回执，旧命令的查询不能取到它。
    CommandExecution.objects.create(
        actor=actor,
        grant_id=tokens["grant_id"],
        command_id=target.command_id,
        operation_revision=target.operation_revision,
        idempotency_key="original-key",
        digest="a" * 64,
    )
    lookup = post(
        client,
        f"{ROOT}/executions/lookup",
        {"command_id": old.command_id, "idempotency_key": "original-key"},
        **headers,
    )
    assert lookup.status_code == 200
    assert lookup.json()["data"] == {"status": "NOT_OBSERVED"}
