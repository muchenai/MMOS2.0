from io import BytesIO
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from pypdf import PdfWriter
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.models import Candidate, EmploymentContract, PendingOnboarding, Person
from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX
from modules.iam.models import FeishuIdentity, LoginGrant


@pytest.mark.django_db
def test_historical_contract_multipart_replays_and_lists_original(
    client, settings, django_user_model
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "historical-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["historical-tenant"]
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    hr = django_user_model.objects.create_superuser(username="historical-hr")
    LoginGrant.objects.create(
        user=hr, tenant_key="historical-tenant", employee_no="HR-100", display_name="HR"
    )
    identity = FeishuIdentity.objects.create(
        user=hr,
        app_id="historical-app",
        tenant_key="historical-tenant",
        open_id="ou_historical",
        employee_no="HR-100",
    )
    client.force_login(hr)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = hr.auth_version
    session.save()
    person = Person.objects.create(name="Historical sample", employee_no="MCE100")
    base = "/api/v1/hr/historical-contracts"
    data = {
        "person_id": person.pk,
        "request_key": str(uuid4()),
        "contract_type": "Labor",
        "contract_number": "ORIGINAL-1",
        "term_type": "fixed",
        "starts_on": "2025-01-01",
        "ends_on": "2025-12-31",
        "signed_at": "2025-01-01T08:30:00+08:00",
        "reason": "Original checked",
    }
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)

    def submit(values):
        file = SimpleUploadedFile("original.pdf", buffer.getvalue(), content_type="application/pdf")
        return client.post(base, {**values, "file": file})

    assert client.get(base + "/people", {"search": "MCE100"}).json()[0]["id"] == person.pk
    created = submit(data)
    assert created.status_code == 200, created.content
    contract_id = created.json()["id"]
    assert submit(data).json()["id"] == contract_id
    assert submit({**data, "request_key": str(uuid4())}).status_code == 409
    assert EmploymentContract.objects.count() == 1
    listing = client.get(base, {"search": "MCE100"}).json()
    assert listing["count"] == 1
    assert client.get(base, {"contract_type": "Labor"}).json()["count"] == 1
    assert client.get(base, {"contract_type": "不存在"}).json()["count"] == 0
    assert client.get(base, {"signing_status": "signed"}).json()["count"] == 1
    assert client.get(base, {"signing_status": "unsigned"}).json()["count"] == 0
    other = Person.objects.create(name="Other", employee_no="MCE101")
    assert client.get(base, {"person_id": person.pk}).json()["count"] == 1
    assert client.get(base, {"person_id": other.pk}).json()["count"] == 0
    assert client.get(base, {"person_id": other.pk, "search": "ORIGINAL-1"}).json()["count"] == 0
    item = listing["items"][0]
    assert item["execution"]["state"] == "expired"
    assert item["can_view_original"]
    unchanged = {
        "expected_revision": 0,
        "contract_type": "已补齐",
        "contract_number": "CORRECTED-1",
        "contract_form": "",
        "affiliation": "",
        "term_type": "fixed",
        "starts_on": "2025-01-01",
        "ends_on": "2026-01-31",
        "signed_at": "2025-01-01T08:30:00+08:00",
        "reason": "Checked missing contract type",
    }
    updated = client.post(f"{base}/{contract_id}/update", unchanged)
    assert updated.status_code == 200, updated.content
    assert updated.json()["id"] == contract_id
    assert client.post(f"{base}/{contract_id}/update", unchanged).status_code == 409
    updated_row = client.get(base, {"search": "MCE100"}).json()["items"][0]
    assert updated_row["revision"] == 1
    assert updated_row["contract_type"] == "已补齐"
    assert client.get(base, {"search": "CORRECTED-1"}).json()["items"][0]["id"] == contract_id
    writer.add_blank_page(width=110, height=110)
    replacement = BytesIO()
    writer.write(replacement)
    old_path = EmploymentContract.objects.get(pk=contract_id).details["pdf_path"]
    file = SimpleUploadedFile(
        "replacement.pdf", replacement.getvalue(), content_type="application/pdf"
    )
    assert (
        client.post(
            f"{base}/{contract_id}/update",
            {
                **unchanged,
                "expected_revision": 1,
                "file": file,
            },
        ).status_code
        == 200
    )
    facts = EmploymentContract.objects.get(pk=contract_id).details
    assert facts["historical_original_versions"] == [old_path]
    assert facts["historical_revision"] == 2
    assert EmploymentContract.objects.count() == 1
    from modules.audit.models import BusinessOperation

    assert (
        BusinessOperation.objects.filter(
            action="employment_contract.historical_updated", object_id=contract_id
        ).count()
        == 2
    )
    history_response = client.get(f"{base}/{contract_id}/changes")
    assert history_response.status_code == 200
    history = history_response.json()
    assert history["count"] == 2
    assert history["items"][1]["actor_id"] == hr.pk
    assert history["items"][1]["revision"] == 1
    assert history["items"][1]["changes"] == [
        {"field": "contract_number", "before": "ORIGINAL-1", "after": "CORRECTED-1"},
        {"field": "contract_type", "before": "Labor", "after": "已补齐"},
        {"field": "ends_on", "before": "2025-12-31", "after": "2026-01-31"},
    ]
    assert history["items"][0]["changes"][0]["field"] == "original_digest"
    assert history["items"][0]["changes"][0]["before"] != history["items"][0]["changes"][0]["after"]
    assert "pdf_path" not in history_response.content.decode()
    original = client.get(f"{base}/{contract_id}/pdf")
    assert b"".join(original.streaming_content) == replacement.getvalue()
    version = old_path.rsplit("/", 1)[-1].removesuffix(".pdf")
    previous = client.get(f"{base}/{contract_id}/pdf", {"download": "false", "version": version})
    assert previous.status_code == 200
    assert b"".join(previous.streaming_content) == buffer.getvalue()
    assert client.get(f"{base}/{contract_id}/pdf", {"version": "a" * 64}).status_code == 404

    termination_update = {**unchanged, "expected_revision": 2, "reason": "Termination amendment"}
    update_url = f"{base}/{contract_id}/update"
    assert (
        client.post(
            update_url, {**termination_update, "termination_effective_on": "2026-02-01"}
        ).status_code
        == 422
    )
    response = client.post(
        update_url, {**termination_update, "termination_effective_on": "2025-12-01"}
    )
    assert response.status_code == 200, response.content
    assert client.post(update_url, termination_update).status_code == 409
    replay = client.post(update_url, {**termination_update, "expected_revision": 3})
    assert replay.status_code == 200, replay.content
    ended = client.get(base, {"person_id": person.pk}).json()["items"][0]
    assert ended["execution"]["state"] == "terminated"
    assert ended["execution"]["termination_effective_on"] == "2025-12-01"
    assert ended["revision"] == 3
    entry = client.get(f"{base}/{contract_id}/changes").json()["items"][0]
    assert entry["reason"] == "Termination amendment"
    assert entry["changes"] == [
        {"field": "termination_effective_on", "before": None, "after": "2025-12-01"}
    ]


@pytest.mark.django_db
def test_historical_permissions_separate_list_preview_and_download(client, settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="historical-permissions")
    grant_operation(person, "hr.view_people")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    contract = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_type": "Labor",
        }
    )
    filename = default_storage.save(
        f"hr/direct-contracts/{contract.pk}/{'a' * 64}.pdf", ContentFile(b"fixture")
    )
    contract.details = {**contract.details, "pdf_path": filename}
    contract.save(update_fields=["details"])
    base = "/api/v1/hr/historical-contracts"
    original = f"{base}/{contract.pk}/pdf"
    caps = "/api/v1/annotation-projects/capabilities"

    assert client.get(base).status_code == 403
    assert not client.get(caps).json()["operations"]["hr.view_employmentcontract"]
    grant_operation(person, "hr.view_employmentcontract")
    assert client.get(caps).json()["operations"]["hr.view_employmentcontract"]
    listing = client.get(base).json()
    assert not listing["can_add"]
    assert client.get(f"{base}/{contract.pk}/changes").status_code == 403
    assert not listing["items"][0]["can_view_original"]
    assert client.get(original, {"download": "false"}).status_code == 403

    grant_operation(person, "hr.view_employmentcontract_original")
    listing = client.get(base).json()
    assert listing["items"][0]["can_view_original"]
    assert not listing["items"][0]["can_download_original"]
    preview = client.get(original, {"download": "false"})
    assert preview.status_code == 200
    assert preview["Content-Disposition"].startswith("inline")
    assert client.get(original).status_code == 403

    grant_operation(person, "hr.export_employmentcontracts")
    assert client.get(base).json()["items"][0]["can_download_original"]
    attachment = client.get(original)
    assert attachment.status_code == 200
    assert attachment["Content-Disposition"].startswith("attachment")
    assert b"".join(attachment.streaming_content) == b"fixture"


@pytest.mark.django_db
def test_signed_contract_with_renewal_salary_protects_both_original_entry_points(settings):
    settings.HR_ONBOARDING_ENABLED = True
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    activate_granular_permissions()
    actor, operator = create_ready_actor(settings, suffix="signed-contract-pay")
    for code in (
        "hr.view_people",
        "hr.view_employmentcontract",
        "hr.view_employmentcontract_original",
        "hr.export_employmentcontracts",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_candidate_scope",
        "hr.record_renewal_salary",
        "payroll.view_current_position_costs",
    ):
        grant_operation(operator, code)
    employee = Person.objects.create(name="合同测试人员", employee_no="TEST-CONTRACT-21")
    candidate = Candidate.objects.create(source_key=COPY_SOURCE_PREFIX + "test-contract-pay")
    case = PendingOnboarding.objects.create(
        person=employee, details={"local_training_candidate_id": candidate.pk}
    )
    contract = EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "person_id": employee.pk,
            "onboarding_id": case.pk,
            "task_id": "synthetic-signed",
            "signed_at": "2026-01-01T08:00:00+08:00",
            "state": "archived",
        }
    )
    case.details["direct_contract_id"] = contract.pk
    case.save(update_fields=["details"])
    contract.details["pdf_path"] = default_storage.save(
        f"hr/direct-contracts/{contract.pk}/{'a' * 64}.pdf", ContentFile(b"test-pdf")
    )
    contract.save(update_fields=["details"])

    def ledger_row():
        return services.list_historical_contracts(actor, search="", offset=0)["items"][0]

    def onboarding_row():
        return services.list_local_onboarding_contracts(actor, person_id=employee.pk)[0]

    assert ledger_row()["can_download_original"] and onboarding_row()["can_export_original"]
    ordinary_pdf = services.view_local_onboarding_contract_pdf(actor, case.pk)
    with ordinary_pdf.file_to_stream:
        assert b"".join(ordinary_pdf.streaming_content) == b"test-pdf"
    contract.details["salary_snapshot"] = {"amount": "6582.11", "unit": "元/月"}
    contract.save(update_fields=["details"])
    assert not ledger_row()["can_view_original"] and not onboarding_row()["can_view_original"]
    assert not ledger_row()["can_download_original"] and not onboarding_row()["can_export_original"]
    with pytest.raises(PermissionDenied):
        services.view_historical_contract_pdf(actor, contract.pk, download=False, version="a" * 64)
    with pytest.raises(PermissionDenied):
        services.export_historical_contracts(actor, [contract.pk])
    with pytest.raises(PermissionDenied):
        services.view_local_onboarding_contract_pdf(actor, case.pk)
    with pytest.raises(PermissionDenied):
        services.export_local_onboarding_contracts(actor, [case.pk])
    grant_operation(operator, "hr.view_person_salary")
    assert ledger_row()["can_download_original"] and onboarding_row()["can_export_original"]
    pay_pdf = services.view_historical_contract_pdf(actor, contract.pk, download=False)
    with pay_pdf.file_to_stream:
        assert b"".join(pay_pdf.streaming_content) == b"test-pdf"

    contract.details["ledger_correction"] = {"contract_type": "特殊历史协议"}
    contract.save(update_fields=["details"])
    listed_page = services.list_historical_contracts(actor, search="", offset=0)
    assert set(listed_page["contract_types"]) >= {
        "劳动合同",
        "实习生协议",
        "兼职劳务合同",
        "特殊历史协议",
    }
