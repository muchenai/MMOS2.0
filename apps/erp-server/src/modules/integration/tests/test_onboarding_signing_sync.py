import json
import runpy
from types import SimpleNamespace

import httpx
import pytest

from erp_server.celery import app
from erp_server.settings import base
from modules.hr import services as hr
from modules.hr.models import OnboardingSigningReceipt
from modules.hr.tests.test_formal_onboarding_registration import formal_case as formal_case
from modules.hr.tests.test_formal_onboarding_registration import register_facts
from modules.integration import services
from modules.integration.feishu.contract_client import ContractClientError
from modules.integration.use_cases import onboarding_signing_sync as sync


def test_signing_beat_entry_dispatches_registered_public_service(monkeypatch, settings, mocker):
    monkeypatch.setenv("HR_ONBOARDING_ENABLED", "true")
    monkeypatch.setenv("FEISHU_ONBOARDING_SIGNING_SOURCE", '{"table_id":"testtable"}')
    configured = runpy.run_path(base.__file__, run_name="erp_server.settings._signing_test")
    task_name = configured["CELERY_BEAT_SCHEDULE"]["sync-onboarding-signatures"]["task"]
    app.loader.import_default_modules()
    settings.FEISHU_ONBOARDING_SIGNING_SOURCE = {}
    public_sync = mocker.spy(services, "sync_onboarding_signatures")
    assert app.tasks[task_name].run() == {"state": "unconfigured"}
    public_sync.assert_called_once_with()


@pytest.fixture
def signing_view(formal_case, settings, monkeypatch):
    hr_user, row, candidate, _ = formal_case
    settings.FEISHU_HR_APP_ID = "qa-signing-app"
    settings.FEISHU_HR_APP_SECRET = "qa-isolated"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["isolated"]
    config = {
        "tenant_key": "isolated",
        "base_id": "testbase",
        "table_id": "testtable",
        "view_id": "testview",
        "fields": {
            "task_id": {"id": "fldTask", "type": 1},
            "flow_status": {"id": "fldState", "type": 3},
            "recruitment_number": {"id": "fldNumber", "type": 19},
            "employee_no": {"id": "fldMCE", "type": 1},
        },
    }
    settings.FEISHU_ONBOARDING_SIGNING_SOURCE = config
    candidate_config = SimpleNamespace(
        source=candidate.formal_source.source, table={"tenant_key": "isolated"}, digest="test"
    )
    monkeypatch.setattr(sync, "current_candidate_sync_config", lambda: candidate_config)
    fields = [
        {"field_name": name, "type": v["type"], "field_id": v["id"]}
        for name, v in zip(
            ["沐晨法大大任务ID", "沐晨流程状态", "招聘编号 lookup", "员工编号"],
            config["fields"].values(),
            strict=True,
        )
    ]
    values = {
        "沐晨法大大任务ID": "qa-muchen-task",
        "沐晨流程状态": "已完成",
        "招聘编号 lookup": {"type": 1, "value": [row.details["recruitment_number"]]},
        "员工编号": candidate.details["employee_no"],
    }
    state = {
        "rows": [{"record_id": "rec1", "fields": values}],
        "extra": [],
        "fail_second": False,
        "tenant": "isolated",
    }

    def fake(request):
        path = request.url.path
        if path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "qa-only"})
        if path.endswith("/tenant/query"):
            data = {"tenant": {"tenant_key": state["tenant"]}}
        elif path.endswith("/fields"):
            assert request.url.params["view_id"] == "testview"
            data = {"items": fields, "has_more": False}
        else:
            assert path.endswith("/testtable/records/search")
            body = json.loads(request.content)
            assert body["view_id"] == "testview" and len(body["field_names"]) == 4
            second = "page_token" in request.url.params
            if second and state["fail_second"]:
                return httpx.Response(503)
            data = {
                "items": state["extra"] if second else state["rows"],
                "has_more": not second,
                "page_token": "next",
            }
        return httpx.Response(200, json={"code": 0, "data": data})

    transport = httpx.MockTransport(fake)

    def run(**kwargs):
        return services.sync_onboarding_signatures(transport=transport, **kwargs)

    return run, state, fields, values


@pytest.mark.django_db
def test_full_signing_view_through_registration_and_checklist(signing_view, formal_case):
    run, state, _, values = signing_view
    assert (
        run(check_only=True)["state"] == "validated"
        and not OnboardingSigningReceipt.objects.exists()
    )
    assert run()["results"] == {"signed": 1}
    register_facts(formal_case)
    hr_user, row, _, _ = formal_case
    assert row.person.employment_status == "EMPLOYED"
    del values["招聘编号 lookup"]
    assert run()["missing_recruitment_lookup"] == 1
    visible = hr.list_local_onboarding_accounts(hr_user)[0]
    assert visible["contract_status"] == "signed" and visible["signing_table_lookup_missing"]
    values["沐晨流程状态"] = "个人填写"
    assert run()["results"] == {"unknown": 1}
    state["fail_second"] = True
    with pytest.raises(ContractClientError):
        run()
    assert OnboardingSigningReceipt.objects.get().state == "signed"


@pytest.mark.django_db
def test_no_publication_from_partial_or_conflicting_pages(signing_view):
    run, state, _, values = signing_view
    state["fail_second"] = True
    with pytest.raises(ContractClientError):
        run()
    assert not OnboardingSigningReceipt.objects.exists()
    state["fail_second"] = False
    state["extra"] = [{"record_id": "rec2", "fields": {**values, "沐晨法大大任务ID": "other-task"}}]
    assert run()["results"] == {"review": 2}
    assert not OnboardingSigningReceipt.objects.exists()
    state["extra"] = [
        {"record_id": "rec2", "fields": {**values, "招聘编号 lookup": "", "员工编号": ""}}
    ]
    assert run()["results"] == {"review": 2}
    assert not OnboardingSigningReceipt.objects.exists()


@pytest.mark.django_db
def test_personal_status_column_or_wrong_tenant_cannot_authorize_completion(signing_view):
    run, state, fields, _ = signing_view
    fields[1]["field_name"] = "个人流程状态"
    with pytest.raises(ContractClientError, match="employer_fields"):
        run()
    fields[1]["field_name"] = "沐晨流程状态"
    state["tenant"] = "wrong"
    with pytest.raises(ContractClientError, match="tenant"):
        run()
    assert not OnboardingSigningReceipt.objects.exists()
