"""受限 CLI 必须由原 ERP Session 确认；成功重放不重复核验或入账。"""

import pytest
from django.test import Client
from tests.test_cli_auth import pair, post
from tests.test_salary_closing import prep
from tests.test_salary_closing import prepared_case as prepared_case

from modules.iam.models import PermissionScope
from modules.payroll.models import PayrollCloseVersion

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


def test_authorized_session_and_current_receipt(prepared_case, client, settings):
    actor, _, _, events = prepared_case
    args = prep(actor)
    key = str(args["idempotency_key"])
    args.update(idempotency_key=key, approval_ref="synthetic-terminal")
    events[args["approval_ref"]] = {"digest": args["digest"]}
    machine = Client()
    settings.MMOS_CLI_INSTANCE_ID = "test-cli-close"
    _, tokens = pair(machine, client, ["payroll:closing:lock"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    root = "/api/v1/assistant"
    cmd = "payroll.closing.lock"
    response = post(
        machine,
        f"{root}/commands/{cmd}/invoke",
        {"params": args, "operation_revision": "1", "idempotency_key": key},
        **headers,
    )
    assert (
        response.status_code == 409 and response.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    )
    plan = post(
        machine,
        root + "/plans",
        {"command_id": cmd, "operation_revision": "1", "params": args},
        **headers,
    )
    assert plan.status_code == 200, plan.content
    path = f"{root}/plans/{plan.json()['data']['id']}"
    assert not PayrollCloseVersion.objects.exists()
    assert post(client, path + "/confirmation", {}).status_code == 200
    for _ in range(2):
        resp = post(machine, path + "/execute", {"idempotency_key": key}, **headers)
        assert resp.status_code == 200, resp.content
        assert set(resp.json()["data"]) == {"receipt_id", "month", "action", "reference"}
        assert resp.json()["data"]["action"] == "LOCK"
        events.clear()  # 成功重放不依赖原审批网络重读。
    assert PayrollCloseVersion.objects.count() == 1
    PermissionScope.objects.filter(permission__codename="lock_monthly_salary").delete()
    assert post(machine, path + "/execute", {"idempotency_key": key}, **headers).status_code == 403
