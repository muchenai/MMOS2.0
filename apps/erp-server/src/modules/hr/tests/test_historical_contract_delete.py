from hashlib import sha256
from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from ninja.errors import HttpError
from pypdf import PdfWriter
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.historical_contract_schemas import HistoricalContractUpdateInput
from modules.hr.models import EmploymentContract, PendingOnboarding

pytestmark = pytest.mark.django_db


def test_historical_contract_can_be_deleted_hidden_and_restored(settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="historical-delete")
    grant_operation(person, "hr.view_people")
    grant_operation(person, "hr.view_employmentcontract")
    grant_operation(person, "hr.change_employmentcontract")
    contract = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "employee_no": person.employee_no,
            "contract_type": "劳动合同",
        }
    )

    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 1
    contract.details["historical_revision"] = 1
    contract.save(update_fields=["details"])
    with pytest.raises(HttpError, match="合同记录已更新"):
        services.set_historical_contract_deleted(
            actor, contract.pk, deleted=True, reason="旧页面", expected_revision=0
        )
    services.set_historical_contract_deleted(
        actor, contract.pk, deleted=True, reason="重复补录，保留正确合同", expected_revision=1
    )
    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 0
    deleted = services.list_historical_contracts(actor, search="", offset=0, include_deleted=True)
    assert deleted["items"][0]["deleted"]
    assert deleted["items"][0]["can_restore"]
    assert deleted["items"][0]["revision"] == 2

    services.set_historical_contract_deleted(
        actor, contract.pk, deleted=False, reason="已核对来源，恢复正确合同", expected_revision=2
    )
    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 1
    history = services.list_historical_contract_changes(actor, contract.pk, offset=0)
    assert history["count"] == 2
    assert [event["revision"] for event in history["items"]] == [3, 2]
    assert history["items"][0]["changes"] == [
        {"field": "status", "before": "DELETED", "after": "ACTIVE"}
    ]
    assert history["items"][1]["changes"] == [
        {"field": "status", "before": "ACTIVE", "after": "DELETED"}
    ]

    grant_operation(person, "hr.change_employmentcontract", effect="deny")
    with pytest.raises(PermissionDenied):
        services.set_historical_contract_deleted(
            actor, contract.pk, deleted=True, reason="无权", expected_revision=3
        )


def test_signed_direct_ledger_versions_keep_provider_evidence(settings, tmp_path):
    settings.HR_ONBOARDING_ENABLED = True
    settings.MEDIA_ROOT = tmp_path
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="automatic-contract-ledger")
    for code in (
        "hr.view_people",
        "hr.view_employmentcontract",
        "hr.change_employmentcontract",
        "hr.view_employmentcontract_original",
        "hr.export_employmentcontracts",
    ):
        grant_operation(person, code)
    onboarding = PendingOnboarding.objects.create(
        person=person, details={"formal_candidate_source": "verified"}
    )
    signed_at = timezone.now().isoformat()
    source = {
        "source": "fadada_direct",
        "person_id": person.pk,
        "onboarding_id": onboarding.pk,
        "task_id": "provider-original",
        "contract_number": "SIGNED-NO",
        "signed_at": signed_at,
        "formal_task_completed": True,
        "terms": {
            "term_type": "fixed",
            "starts_on": "2025-01-01",
            "ends_on": "2025-12-31",
            "replacement_effective_on": "2025-10-01",
        },
    }
    contract = EmploymentContract.objects.create(details=source)
    onboarding.details = {**onboarding.details, "direct_contract_id": contract.pk}
    onboarding.save(update_fields=["details"])

    def pdf(width):
        buffer = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=width, height=100)
        writer.write(buffer)
        return buffer.getvalue()

    original = pdf(100)
    old_digest = sha256(original).hexdigest()
    original_path = default_storage.save(
        f"hr/direct-contracts/{contract.pk}/{old_digest}.pdf", ContentFile(original)
    )
    contract.details = {**source, "pdf_path": original_path}
    contract.save(update_fields=["details"])
    assert services.list_historical_contracts(actor, search="", offset=0)["items"][0][
        "provider_managed"
    ]
    corrected_pdf = pdf(150)
    changed = HistoricalContractUpdateInput(
        expected_revision=0,
        contract_type="劳动合同",
        contract_number="CORRECTED-NO",
        contract_form="电子",
        affiliation="",
        term_type="fixed",
        starts_on="2025-01-01",
        ends_on="2026-12-31",
        reason="按原件核对台账",
    )
    services.update_historical_contract(
        actor,
        contract.pk,
        changed,
        SimpleUploadedFile("checked.pdf", corrected_pdf, content_type="application/pdf"),
    )
    contract.refresh_from_db()
    assert {key: contract.details[key] for key in source} == source
    assert contract.details["pdf_path"] == original_path
    item = services.list_historical_contracts(actor, search="CORRECTED-NO", offset=0)["items"][0]
    assert item["revision"] == 1 and str(item["contractual_ends_on"]) == "2026-12-31"
    assert item["execution"]["state"] == "superseded"
    services.set_historical_contract_deleted(
        actor,
        contract.pk,
        deleted=True,
        expected_revision=1,
        reason="隐藏台账测试",
    )
    contract.refresh_from_db()
    assert contract.status == "ACTIVE" and contract.details["task_id"] == "provider-original"
    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 0
    assert services.list_historical_contracts(actor, search="", offset=0, include_deleted=True)[
        "items"
    ][0]["can_restore"]
    with pytest.raises(HttpError, match="合同记录已更新"):
        services.set_historical_contract_deleted(
            actor,
            contract.pk,
            deleted=False,
            expected_revision=1,
            reason="旧画面",
        )
    services.set_historical_contract_deleted(
        actor,
        contract.pk,
        deleted=False,
        expected_revision=2,
        reason="恢复台账",
    )
    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 1
    current = services.view_historical_contract_pdf(actor, contract.pk, download=False)
    old = services.view_historical_contract_pdf(
        actor, contract.pk, download=False, version=old_digest
    )
    try:
        assert b"".join(current.streaming_content) == corrected_pdf
        assert b"".join(old.streaming_content) == original
    finally:
        current.close()
        old.close()
