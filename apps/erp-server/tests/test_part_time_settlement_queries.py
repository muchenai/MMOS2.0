import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied

import test_finance_approval_records as fixtures
from modules.annotation import services
from test_part_time_settlement_identity import identity_keys as identity_keys
from test_part_time_settlement_import import prepare

config = fixtures.config
configure = fixtures.configure
pytestmark = pytest.mark.django_db


def test_module_queries_are_scoped_masked_and_paginated(config, monkeypatch, identity_keys):
    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    actor = get_user_model().objects.create_user(username="query-hr")
    with pytest.raises(PermissionDenied):
        services.part_time_settlements(actor)
    actor.user_permissions.add(Permission.objects.get(codename="view_part_time_settlements_all"))
    page = services.part_time_settlements(actor, search=record.source_instance_code, limit=1)
    assert page["total"] == 1
    assert page["items"][0]["id"] == record.pk
    assert services.part_time_settlements(actor, offset=1, limit=1)["items"] == []
    assert services.part_time_settlements(actor, search="not-present")["total"] == 0
    detail = services.part_time_settlement_detail(actor, record.pk)
    assert detail["can_retry"] is False
    assert detail["approved_amount"] == "1200.00"
    lines = services.part_time_settlement_lines(actor, record_id=record.pk)
    assert lines["total"] == 1
    assert lines["items"][0]["identity_mask"]
    assert "000000000000000000" not in repr(lines)
    assert (
        not {"identity_ciphertext", "identity_digest", "identity_key_version"}
        & lines["items"][0].keys()
    )
    actor.is_active = False
    actor.save()
    with pytest.raises(PermissionDenied):
        services.part_time_settlement_detail(actor, record.pk)


def test_attachment_failure_filter_is_independent_of_source_read(
    config, monkeypatch, identity_keys
):
    record = prepare(config, monkeypatch, copies=1)
    archive = record.part_time_archives.get()
    archive.state = "FAILED"
    archive.error_code = "part_time_archive_failed"
    archive.save()
    actor = get_user_model().objects.create_superuser(username="filter-admin")
    assert record.read_status == "READ"
    page = services.part_time_settlements(actor, read_status="READ", attachment_status="FAILED")
    assert page["total"] == 1
    assert page["items"][0]["attachment_read_status"] == "FAILED"
    assert services.part_time_settlements(actor, attachment_status="READ")["total"] == 0


def test_project_payment_searches_visible_fields_on_each_payment_detail(config, monkeypatch):
    record = prepare(config, monkeypatch, copies=1)
    record.application.update(
        reason="总事由验收",
        serial_number="SN-LEGACY-42",
        payment_details=[
            {"reason": "第一行"},
            {"project_name": "第二项目", "project_code": "Proj[42]", "reason": "尾款结清"},
            {"reason": {"unreviewed": "非法嵌套"}},
        ],
    )
    record.save(update_fields=["application"])
    actor = get_user_model().objects.create_superuser(username="search-project-payments")
    terms = ("总事由", "legacy-42", "第二项目", "proj[42]", "尾款", record.source_approval_code)
    for term in terms:
        page = services.part_time_settlements(actor, search=term)
        assert [row["id"] for row in page["items"]] == [record.pk], term
    for term in ("proj42", "非法嵌套", "project_name"):
        assert services.part_time_settlements(actor, search=term)["total"] == 0


def test_payment_status_filter_only_includes_approved_records(config, monkeypatch):
    from modules.integration.models import FinanceApprovalRecord

    record = prepare(config, monkeypatch, copies=1)
    actor = get_user_model().objects.create_superuser(username="effective-payables")
    for conclusion in ("PENDING", "REJECTED", "REVERTED"):
        clone = FinanceApprovalRecord.objects.get(pk=record.pk)
        clone.pk = None
        clone.source_instance_code = f"not-effective-{conclusion}"
        clone.conclusion = conclusion
        clone.save()
    assert services.part_time_settlements(actor)["total"] == 4
    page = services.part_time_settlements(actor, payment_status="UNPAID", limit=1)
    assert page["total"] == 1
    assert page["items"][0]["id"] == record.pk


def test_connection_failure_visible_to_finance_on_empty_page_and_hidden_from_hr(config):
    from ninja.testing import TestClient

    from modules.annotation.part_time_settlement_api import router

    config.approval_enabled = False
    config.save()
    api = TestClient(router)
    for permission, expected in (
        ("view_part_time_settlements_all", None),
        ("view_finance_approval", "NOT_CONFIGURED"),
    ):
        actor = get_user_model().objects.create_user(username=permission)
        actor.user_permissions.add(Permission.objects.get(codename=permission))
        response = api.get("/part-time-settlements", auth=actor)
        assert response.status_code == 200
        page = response.json()
        assert page["total"] == 0
        assert (page["connection"] and page["connection"]["state"]) == expected


def test_hr_api_reveal_download_and_write_denials(config, monkeypatch, identity_keys):
    from ninja.testing import TestClient

    from modules.annotation.part_time_settlement_api import router
    from modules.integration import services as integration

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    actor = get_user_model().objects.create_user(username="api-hr")
    actor.user_permissions.add(Permission.objects.get(codename="view_part_time_settlements_all"))
    actor.user_permissions.add(Permission.objects.get(codename="reveal_part_time_identity"))
    api = TestClient(router)
    page = api.get("/part-time-settlements", auth=actor)
    assert page.status_code == 200
    assert api.get(f"/part-time-settlements/{record.pk}", auth=actor).status_code == 200
    line = services.part_time_settlement_rows(actor).get()
    reveal = api.get(f"/part-time-settlement-lines/{line.pk}/identity", auth=actor)
    assert reveal.status_code == 200
    assert reveal["Cache-Control"] == "no-store, private"
    assert reveal.json()["identity_number"] == "000000000000000000"
    monkeypatch.setattr(
        integration, "read_part_time_attachment", lambda *args, **kwargs: b"protected-original"
    )
    download = integration.part_time_settlement_attachment(actor, record.pk, 0)
    assert download["Cache-Control"] == "no-store, private"
    assert b"".join(download.streaming_content) == b"protected-original"
    with pytest.raises(PermissionDenied):
        integration.start_part_time_history_sync(actor, idempotency_key="hr-refresh")
    with pytest.raises(PermissionDenied):
        integration.retry_part_time_processing(actor, record.pk, version=record.version)
    with pytest.raises(PermissionDenied):
        services.link_part_time_settlement_person(actor, line.pk, {})


def test_hr_payment_history_filters_revision_snapshots(config, monkeypatch):
    from datetime import date

    from modules.annotation.models import (
        CashJournalAllocation,
        CashJournalEntry,
        CashJournalRevision,
    )

    record = prepare(config, monkeypatch, copies=1)
    actor = get_user_model().objects.create_superuser(username="revision-admin")
    entry = CashJournalEntry.objects.create(
        business_date=date(2026, 1, 1),
        summary="related",
        expense=100,
        inclusion_state="POSTED",
        created_by=actor,
        idempotency_key="revision",
        request_hash="r",
    )
    allocation = CashJournalAllocation.objects.create(
        entry=entry, finance_approval=record, amount=40
    )
    CashJournalRevision.objects.create(
        entry=entry,
        actor=actor,
        version=1,
        action="ALLOCATE",
        snapshot={
            "business_date": "2026-01-01",
            "summary": "old-related",
            "account_label": "银行",
            "allocations": [
                {"id": str(allocation.pk), "finance_approval_id": record.pk, "amount": "20.00"},
                {"id": "unrelated", "finance_approval_id": record.pk + 100, "amount": "99999.00"},
            ],
        },
    )
    detail = services.part_time_settlement_detail(actor, record.pk)
    assert detail["payments"][0]["amount"] == "40.00"
    assert detail["payment_history"][0]["amount"] == "20.00"
    assert "99999" not in repr(detail)
    assert "snapshot" not in repr(detail)


def test_granular_module_read_does_not_grant_workspace_and_finance_fields_stay_masked(
    config, monkeypatch, settings
):
    from tests.granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
        grant_operation,
    )

    from finance_test_helpers import grant_finance
    from modules.iam.services import finance_workspace_allowed

    record = prepare(config, monkeypatch, copies=1)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="settlement-hr")
    attach_company_fixture(person)
    settings.FEISHU_ALLOWED_TENANT_KEYS = [fixtures.TENANT, "test-tenant"]
    grant_operation(person, "annotation.view_part_time_settlements_all")
    assert not finance_workspace_allowed(actor)
    assert services.part_time_settlements(actor)["total"] == 1
    with pytest.raises(PermissionDenied):
        services.part_time_settlement_candidates(actor, 1)
    grant_finance(person, "finance_approval")
    grant_operation(person, "integration.view_finance_approval")
    from modules.iam.models import PermissionScope

    PermissionScope.objects.filter(
        person=person, permission__codename="fin_finance_approval_approved_amount_view"
    ).delete()
    assert services.part_time_settlement_detail(actor, record.pk)["approved_amount"] == "1200.00"

    PermissionScope.objects.filter(
        person=person, permission__codename="view_part_time_settlements_all"
    ).delete()
    detail = services.part_time_settlement_detail(actor, record.pk)
    assert detail["approved_amount"] is None
    assert detail["field_access"]["approved_amount"]["read"] == "hidden"
    assert services.part_time_settlements(actor)["total"] == 1
    record.application.update(
        reason="隐藏的总事由",
        payment_details=[{"reason": "隐藏的行事由", "project_name": "可见行项目"}],
    )
    record.save(update_fields=["application"])
    PermissionScope.objects.filter(
        person=person, permission__codename="fin_finance_approval_reason_view"
    ).delete()
    assert services.part_time_settlements(actor, search="总事由")["total"] == 0
    assert services.part_time_settlements(actor, search="行事由")["total"] == 0
    assert services.part_time_settlements(actor, search="行项目")["total"] == 1
    grant_operation(person, "iam.fin_finance_approval_approved_amount_view")
    PermissionScope.objects.filter(
        person=person, permission__codename="fin_finance_approval_conclusion_view"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.part_time_settlements(actor, payment_status="UNPAID")
    PermissionScope.objects.filter(
        person=person, permission__codename="fin_finance_approval_attachments_view"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.part_time_settlement_lines(
            actor, record_id=record.pk, attachment_occurrence=f"{record.pk}:attachment:1"
        )
    grant_operation(person, "annotation.view_part_time_settlements_all")
    from modules.organization.models import Organization

    foreign_company = Organization.objects.create(
        organization_code="OTHER-SOURCE", organization_name="另一公司", organization_type="COMPANY"
    )
    config.company = foreign_company
    config.save()
    union = services.part_time_settlements(actor)
    assert union["total"] == 1
    assert union["items"][0]["approved_amount"] == "1200.00"
    assert not union["items"][0]["can_link_payment"]
    assert not union["items"][0]["can_retry"]
    PermissionScope.objects.filter(
        person=person, permission__codename="view_part_time_settlements_all"
    ).delete()
    assert services.part_time_settlements(actor)["total"] == 0
    assert services.part_time_settlements(actor, search="行项目")["total"] == 0


def test_no_finance_grants_are_inferred_from_pmo_permissions(config, monkeypatch):
    prepare(config, monkeypatch, copies=1)
    actor = get_user_model().objects.create_user(username="pmo-queries")
    actor.user_permissions.add(Permission.objects.get(codename="manage_all_projects"))
    with pytest.raises(PermissionDenied):
        services.part_time_settlements(actor)


def test_query_projection_batches_sources_costs_and_cash(config, monkeypatch):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.integration.models import FinanceApprovalRecord

    record = prepare(config, monkeypatch, copies=1)
    actor = get_user_model().objects.create_superuser(username="batch-query")
    with CaptureQueriesContext(connection) as one:
        services.part_time_settlements(actor)
    for number in range(20):
        clone = FinanceApprovalRecord.objects.get(pk=record.pk)
        clone.pk = None
        clone.source_instance_code = f"batch-source-{number}"
        clone.save()
    with CaptureQueriesContext(connection) as many:
        page = services.part_time_settlements(actor, limit=10)
    assert page["total"] == 21
    assert len(page["items"]) == 10
    assert len(many) <= len(one) + 2
    assert any(
        "LIMIT 10" in query["sql"] and "source_instance_code" in query["sql"]
        for query in many.captured_queries
    )


def test_protected_confirmation_is_explicit_and_ordinary_history_stays_masked(
    config, monkeypatch, identity_keys
):
    from ninja.testing import TestClient

    from modules.annotation.part_time_settlement_api import router

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    actor = get_user_model().objects.create_superuser(username="confirmation-api")
    line = services.part_time_settlement_rows(actor).get()
    api = TestClient(router)
    result = api.post(
        f"/part-time-settlement-lines/{line.pk}/link",
        auth=actor,
        json={
            "subject_id": line.subject_id,
            "confirmed": True,
            "confirmation_result": "确认000000000000000000",
            "version": line.version,
            "idempotency_key": "confirmation-api",
        },
    )
    assert result.status_code == 200
    detail = api.get(f"/part-time-settlements/{record.pk}", auth=actor)
    assert detail.status_code == 200
    assert "000000000000000000" not in detail.content.decode()
    link_id = detail.json()["history"][0]["id"]
    confirmation = api.get(f"/part-time-settlement-history/{link_id}/confirmation", auth=actor)
    assert confirmation.status_code == 200
    assert confirmation["Cache-Control"] == "no-store, private"
    assert confirmation.json()["confirmation_result"] == "确认000000000000000000"


def test_original_remark_requires_explicit_reveal_and_reauthorizes(
    config, monkeypatch, identity_keys
):
    from ninja.testing import TestClient

    from modules.annotation.models import PartTimeSettlementLine
    from modules.annotation.part_time_settlement_api import router

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    PartTimeSettlementLine.objects.filter(pk=line.pk).update(remark="原备注000000000000000000")
    actor = get_user_model().objects.create_user(username="remark-hr")
    actor.user_permissions.add(Permission.objects.get(codename="view_part_time_settlements_all"))
    page = services.part_time_settlement_lines(actor)
    assert page["items"][0]["remark_available"]
    assert "原备注000000000000000000" not in repr(page)
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_remark(actor, line.pk)
    actor.user_permissions.add(Permission.objects.get(codename="reveal_part_time_identity"))
    response = TestClient(router).get(f"/part-time-settlement-lines/{line.pk}/remark", auth=actor)
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store, private"
    assert response.json() == {"id": line.pk, "remark": "原备注000000000000000000"}
    actor.is_active = False
    actor.save()
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_remark(actor, line.pk)


@pytest.mark.parametrize("module_only", [False, True])
def test_detail_preserves_failed_then_successful_source_jobs_without_list_history(
    config, monkeypatch, module_only
):
    from modules.integration.models import FinanceApprovalReadJob

    record = prepare(config, monkeypatch, copies=1)
    first = FinanceApprovalReadJob.objects.get(record=record)
    first.state = "FAILED"
    first.error_code = "finance_approval_read_unavailable"
    first.attempt_count = 2
    first.result_snapshot = {"protected-unrelated-payload": "never-return-this"}
    first.save()
    second = FinanceApprovalReadJob.objects.create(
        record=record,
        generation=first.generation + 1,
        request_key="later-success",
        request_hash="synthetic",
        trigger="MANUAL",
        config_version=config.version,
        state="SUCCEEDED",
        attempt_count=1,
    )
    actor = get_user_model().objects.create_user(username=f"history-{module_only}")
    if module_only:
        actor.user_permissions.add(
            Permission.objects.get(codename="view_part_time_settlements_all")
        )
    else:
        actor.user_permissions.add(Permission.objects.get(codename="view_finance_approval"))
    detail = services.part_time_settlement_detail(actor, record.pk)
    assert [(job["id"], job["state"], job["attempt_count"]) for job in detail["jobs"]] == [
        (second.pk, "SUCCEEDED", 1),
        (first.pk, "FAILED", 2),
    ]
    assert "never-return-this" not in repr(detail)
    assert services.part_time_settlements(actor)["items"][0]["jobs"] == []


def test_attachment_occurrences_map_processing_people_and_downloads_by_identity(
    config, monkeypatch, identity_keys, settings
):
    from ninja.testing import TestClient

    from modules.annotation.part_time_settlement_api import router

    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {
        "PROJECT_PAYMENT": {
            "approval_code": fixtures.DEFINITIONS["PROJECT_PAYMENT"],
            "amount_widget_id": "amount",
            "attachment_widget_ids": ["field"],
        }
    }
    record = prepare(config, monkeypatch, copies=12)
    record.application["fields"] = [{"id": "amount", "type": "amount", "value": "1200.00"}]
    record.save(update_fields=["application"])
    actor = get_user_model().objects.create_superuser(username="occurrence-query")
    for ordinal in (10, 2):
        services.import_part_time_attachment(
            record.pk, f"{record.pk}:attachment:{ordinal}", generation=record.approved_generation
        )
    failed = record.part_time_archives.get(occurrence_key=f"{record.pk}:attachment:12")
    failed.state = "FAILED"
    failed.error_code = "part_time_archive_failed"
    failed.save()
    detail = services.part_time_settlement_detail(actor, record.pk)
    attachments = {item["occurrence_key"]: item for item in detail["attachments"]}
    processing = {item["occurrence_key"]: item for item in detail["processing"]}
    assert len(attachments) == 12
    assert len(processing) == 12
    for ordinal in (2, 10, 12):
        key = f"{record.pk}:attachment:{ordinal}"
        assert attachments[key]["ordinal"] == ordinal
        assert attachments[key]["attachment_index"] == ordinal - 1
        assert processing[key]["attachment_ordinal"] == ordinal
        assert processing[key]["attachment_name"] == attachments[key]["name"]
    people = services.part_time_settlement_lines(actor, record_id=record.pk)
    assert people["total"] == 2
    api = TestClient(router)
    occurrence = f"{record.pk}:attachment:10"
    response = api.get(
        f"/part-time-settlement-lines?record_id={record.pk}&attachment_occurrence={occurrence}&limit=1",
        auth=actor,
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["attachment_occurrence"] == occurrence
    missing_record = api.get(
        f"/part-time-settlement-lines?attachment_occurrence={occurrence}", auth=actor
    )
    assert missing_record.status_code == 422
    other_attachment = services.part_time_settlement_lines(
        actor, record_id=record.pk, attachment_occurrence=f"{record.pk + 1}:attachment:10"
    )
    assert other_attachment["total"] == 0
    for line in people["items"]:
        original = attachments[line["attachment_occurrence"]]
        assert line["attachment_ordinal"] == original["ordinal"]
        assert line["attachment_name"] == original["name"]
        assert line["sheet_name"] == "打款明细（请在此表填写）"
        assert line["row_number"] == 2


def test_attachment_pages_follow_sheet_rows_and_global_history_stays_newest_first(
    config, monkeypatch, identity_keys
):
    from test_part_time_settlement_parser import workbook

    record = prepare(config, monkeypatch, copies=1)
    occurrence = record.part_time_archives.get().occurrence_key
    data = workbook(
        [
            ["合成甲", "000000000000000000", "10.00", ""],
            ["合成乙", "111111111111111111", "20.00", ""],
            ["合成丙", "222222222222222222", "30.00", ""],
        ]
    )
    monkeypatch.setattr(
        "modules.integration.services.read_part_time_attachment", lambda *a, **k: data
    )
    services.import_part_time_attachment(
        record.pk, occurrence, generation=record.approved_generation
    )
    actor = get_user_model().objects.create_superuser(username="sheet-order")
    query = {"record_id": record.pk, "attachment_occurrence": occurrence, "limit": 2}
    first = services.part_time_settlement_lines(actor, **query)
    second = services.part_time_settlement_lines(actor, **query, offset=2)
    assert [row["row_number"] for row in first["items"]] == [2, 3]
    assert [row["row_number"] for row in second["items"]] == [4]
    history = services.part_time_settlement_lines(actor)
    assert [row["row_number"] for row in history["items"]] == [4, 3, 2]
