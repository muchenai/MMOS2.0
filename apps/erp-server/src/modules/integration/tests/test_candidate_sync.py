import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from django.contrib.auth.models import Permission
from django.db import DatabaseError
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr.models import Candidate, CandidateSourceRecord
from modules.iam.models import FeishuIdentity
from modules.integration.feishu.candidate_reader import (
    CANDIDATE_TYPES,
    CandidateReader,
    candidate_snapshot,
)
from modules.integration.feishu.contract_client import ContractClientError
from modules.integration.models import CandidateSyncItem, CandidateSyncJob
from modules.integration.use_cases import candidate_sync
from modules.integration.use_cases.candidate_sync_config import current_candidate_sync_config

MIDNIGHT = datetime(2026, 11, 16, 16, tzinfo=UTC)
STAMP = int(MIDNIGHT.timestamp() * 1000)
BASE = "/api/v1/integrations/candidate-sync-jobs"


@pytest.fixture
def verified_configuration(settings, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    settings.FEISHU_CANDIDATE_SYNC_ENABLED = True
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    settings.FEISHU_HR_APP_ID = "hr-app"
    settings.FEISHU_HR_APP_SECRET = "local-test"
    settings.FEISHU_CANDIDATE_SYNC_SOURCE = {
        "tenant_key": "test-tenant",
        "base_id": "base-id",
        "table_id": "candidate-table",
        "mapping_version": 1,
        "internal_roles": ["工程师"],
        "fields": {key: f"fld-{key}" for key in CANDIDATE_TYPES},
    }
    monkeypatch.setattr(candidate_sync, "_enqueue", lambda pk: None)
    return settings


def raw_record(
    key,
    *,
    name="同名",
    number=None,
    status="培训中",
    role="工程师",
    work_location=None,
    modified=STAMP,
):
    return {
        "record_id": key,
        "last_modified_time": modified,
        "fields": {
            "name": [{"type": "text", "text": name}],
            "recruitment_number": number,
            "arrival_date": STAMP,
            "first_day_status": status,
            "role": role,
            "project": "项目一",
            "work_location": work_location,
        },
    }


@pytest.mark.django_db
def test_page_failure_preserves_partial_facts_and_fixed_day_when_resumed(
    verified_configuration, monkeypatch
):
    rows = [raw_record("recA", number="R-1"), raw_record("recB", number="R-1")]
    calls = []
    interruption = True

    class Reader:
        def __init__(self, source):
            self.source = source

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            calls.append((cursor, conditions))
            if not cursor:
                return [rows[0]], "page-2", 2
            if interruption:
                raise ContractClientError("contract_source_unavailable")
            return [rows[1]], "", 2

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    created = candidate_sync.schedule_candidate_syncs(now=MIDNIGHT + timedelta(days=1, seconds=-1))
    assert len(created) == 1
    job = CandidateSyncJob.objects.get(kind="arrival")
    assert str(job.business_date) == "2026-11-17"
    assert candidate_sync.run_candidate_sync(job.pk) == "PENDING"
    job.refresh_from_db()
    assert not job.read_complete and job.cursor == "page-2"
    summary = candidate_sync._job_summary(job)
    assert summary["cursor"] == "page-2"
    assert summary["expected_total"] == 2
    assert summary["page_count"] == 1
    assert Candidate.objects.get().details["recruitment_link"] == "incomplete"
    assert job.items.get().state == CandidateSyncItem.State.APPLIED

    interruption = False
    job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    job.save(update_fields=["next_attempt_at"])
    assert candidate_sync.run_candidate_sync(job.pk) == "PARTIAL"
    job.refresh_from_db()
    assert job.read_complete and job.page_count == 3
    assert [cursor for cursor, _ in calls] == ["", "page-2", "page-2"]
    assert all(filters == calls[0][1] for _, filters in calls)
    assert calls[0][1] == [
        {
            "field_name": "arrival_date",
            "operator": "isGreater",
            "value": ["ExactDate", str(STAMP - 7 * 86_400_000 - 1)],
        },
        {
            "field_name": "arrival_date",
            "operator": "isLess",
            "value": ["ExactDate", str(STAMP + 8 * 86_400_000)],
        },
    ]
    assert Candidate.objects.count() == 2
    assert not Candidate.objects.filter(details__recruitment_link="ready").exists()
    assert candidate_sync.run_candidate_sync(job.pk) is None


@pytest.mark.django_db
def test_scheduled_jobs_freeze_beijing_business_date_across_midnight(verified_configuration):
    before_midnight = MIDNIGHT - timedelta(seconds=1)
    after_midnight = MIDNIGHT + timedelta(seconds=1)
    candidate_sync.schedule_candidate_syncs(now=before_midnight)
    candidate_sync.schedule_candidate_syncs(now=after_midnight)
    jobs = list(CandidateSyncJob.objects.filter(kind="arrival").order_by("pk"))
    assert [str(job.business_date) for job in jobs] == ["2026-11-16", "2026-11-17"]
    assert all(job.mapping_version == 1 for job in jobs)


@pytest.mark.django_db
def test_job_http_permissions_idempotency_retry_and_changed_configuration(
    client, verified_configuration
):
    operator, _ = create_ready_actor(verified_configuration, suffix="candidate-importer")
    permissions = Permission.objects.filter(content_type__app_label="integration")
    codes = ("view_candidate_sync", "supplement_candidates", "retry_candidate_sync")
    non_operator, _ = create_ready_actor(verified_configuration, suffix="candidate-viewer")
    non_operator.user_permissions.add(permissions.get(codename="view_candidate_sync"))
    operator.user_permissions.add(*permissions.filter(codename__in=codes))
    body = {
        "kind": "supplement",
        "request_key": "request-1",
        "name": "完整姓名",
        "arrival_from": "2026-11-16",
        "arrival_through": "2026-11-17",
    }

    def authenticate(actor):
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    authenticate(non_operator)
    assert client.post(BASE, body, content_type="application/json").status_code == 403
    authenticate(operator)
    assert (
        client.post(
            BASE, {"kind": "supplement", "request_key": "invalid"}, content_type="application/json"
        ).status_code
        == 422
    )
    assert (
        client.post(
            BASE, {"kind": "regular", "request_key": "invalid"}, content_type="application/json"
        ).status_code
        == 403
    )
    accepted = client.post(BASE, body, content_type="application/json")
    assert accepted.status_code == 202
    assert accepted.json()["state"] == "PENDING"
    assert client.post(BASE, body, content_type="application/json").json() == accepted.json()
    assert (
        client.post(BASE, {**body, "name": "另一姓名"}, content_type="application/json").status_code
        == 409
    )

    job = CandidateSyncJob.objects.get()
    assert job.conditions == {
        "name": "完整姓名",
        "arrival_from": "2026-11-16",
        "arrival_through": "2026-11-17",
    }
    path = f"{BASE}/{job.public_id}/retry"
    retry = {"request_key": "retry-1"}
    assert client.get(f"{BASE}/{job.public_id}").status_code == 200
    assert client.post(path, retry, content_type="application/json").status_code == 409
    job.state = "FAILED"
    job.cursor = "expired-cursor"
    job.save(update_fields=["state", "cursor"])
    assert client.post(path, retry, content_type="application/json").status_code == 202
    assert client.post(path, retry, content_type="application/json").status_code == 202
    job.refresh_from_db()
    assert job.cursor == "" and job.read_revision == 1
    verified_configuration.FEISHU_CANDIDATE_SYNC_SOURCE = {
        **verified_configuration.FEISHU_CANDIDATE_SYNC_SOURCE,
        "mapping_version": 2,
    }
    assert candidate_sync.run_candidate_sync(job.pk) == "FAILED"
    job.refresh_from_db()
    assert job.error_code == "candidate_configuration_changed"
    assert (
        client.post(path, {"request_key": "retry-2"}, content_type="application/json").status_code
        == 409
    )


@pytest.mark.django_db
def test_failing_record_does_not_stop_page_and_expired_worker_is_recovered(
    verified_configuration, monkeypatch
):
    class Reader:
        def __init__(self, source):
            pass

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            return [raw_record("recBad"), raw_record("recGood")], "", 2

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    write = candidate_sync.hr.apply_formal_candidate_observation
    unavailable = True

    def apply(**kwargs):
        if unavailable and kwargs["record_id"] == "recBad":
            raise DatabaseError("test-only failure")
        return write(**kwargs)

    monkeypatch.setattr(candidate_sync.hr, "apply_formal_candidate_observation", apply)
    candidate_sync.schedule_candidate_syncs(now=MIDNIGHT)
    job = CandidateSyncJob.objects.get(kind="arrival")
    crashed = candidate_sync._claim(job.pk)
    assert crashed.lease_token
    assert candidate_sync.run_candidate_sync(job.pk) is None
    CandidateSyncJob.objects.filter(pk=job.pk).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    assert candidate_sync.run_candidate_sync(job.pk) == "PENDING"
    job.refresh_from_db()
    assert job.read_complete
    assert CandidateSourceRecord.objects.get().record_id == "recGood"
    with pytest.raises(candidate_sync.CandidateLeaseLost):
        candidate_sync._store_page(job.pk, crashed.lease_token, [], "", 0)
    unavailable = False
    CandidateSyncJob.objects.filter(pk=job.pk).update(next_attempt_at=timezone.now())
    assert candidate_sync.run_candidate_sync(job.pk) == "PARTIAL"
    assert set(CandidateSourceRecord.objects.values_list("record_id", flat=True)) == {
        "recBad",
        "recGood",
    }


@pytest.mark.django_db
def test_granular_sync_operators_have_independent_view_submit_and_retry(
    verified_configuration, client
):
    activate_granular_permissions()
    actor, person = create_ready_actor(verified_configuration, suffix="granular-candidate-sync")
    grant_operation(person, "integration.supplement_candidates")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    body = {"kind": "supplement", "name": "候选", "request_key": "granular-job"}
    receipt = client.post(BASE, body, content_type="application/json")
    assert receipt.status_code == 202
    detail = f"{BASE}/{receipt.json()['id']}"
    assert client.get(detail).status_code == 403
    assert (
        client.post(
            f"{detail}/retry", {"request_key": "retry"}, content_type="application/json"
        ).status_code
        == 403
    )
    grant_operation(person, "integration.view_candidate_sync")
    assert client.get(detail).status_code == 200


@pytest.mark.django_db
def test_reset_does_not_publish_unapplied_rows_from_the_old_read(
    verified_configuration, monkeypatch
):
    class Reader:
        def __init__(self, source):
            pass

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            return [], "", 0

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    candidate_sync.schedule_candidate_syncs(now=MIDNIGHT)
    job = CandidateSyncJob.objects.get(kind="arrival")
    job.items.create(
        record_id="recOld",
        observed_at=MIDNIGHT,
        snapshot={
            "name": "旧快照",
            "first_day_status": "培训中",
            "role": "工程师",
            "arrival_date": "2026-11-17",
        },
    )
    candidate_sync._restart_read(job)
    job.save()
    assert candidate_sync.run_candidate_sync(job.pk) == "SUCCEEDED"
    assert not Candidate.objects.exists()
    assert job.items.get().state == CandidateSyncItem.State.PENDING


@pytest.mark.django_db
def test_resumed_later_batch_cannot_publish_older_provider_snapshot(
    verified_configuration, monkeypatch
):
    provider_row = raw_record("recTarget", modified=STAMP, work_location="旧地点")

    class Reader:
        def __init__(self, source):
            pass

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            return [provider_row], "", 1

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    config = current_candidate_sync_config()
    candidate_sync._create_job(
        actor=None,
        kind="regular",
        request_key="earlier",
        request_scope="system:retry-test",
        config=config,
        conditions={},
        now=MIDNIGHT,
    )
    candidate_sync._create_job(
        actor=None,
        kind="regular",
        request_key="later",
        request_scope="system:retry-test",
        config=config,
        conditions={},
        now=MIDNIGHT,
    )
    earlier, later = CandidateSyncJob.objects.filter(kind="regular").order_by("pk")
    claimed = candidate_sync._claim(later.pk)
    names = {key: key for key in config.fields}
    reader = Reader(config.table)
    observations, cursor, total = candidate_sync._read_page(claimed, reader, config, names)
    candidate_sync._store_page(later.pk, claimed.lease_token, observations, cursor, total)
    CandidateSyncJob.objects.filter(pk=later.pk).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )

    provider_row = raw_record("recTarget", modified=STAMP + 1, work_location="已更正地点")
    assert candidate_sync.run_candidate_sync(earlier.pk) == "PARTIAL"
    source = CandidateSourceRecord.objects.get()
    success_at = source.last_success_at
    assert source.source_modified_ms == STAMP + 1

    assert candidate_sync.run_candidate_sync(later.pk) == "PARTIAL"
    assert later.items.get().issue == "stale_observation"
    source.refresh_from_db()
    assert source.last_batch == earlier.pk
    assert source.last_success_at == success_at
    assert source.snapshot["work_location"] == "已更正地点"
    assert source.candidate.details["work_location"] == "已更正地点"

    provider_row = raw_record("recTarget", modified=None, work_location="未核实地点")
    candidate_sync._create_job(
        actor=None,
        kind="regular",
        request_key="last",
        request_scope="system:retry-test",
        config=config,
        conditions={},
        now=MIDNIGHT,
    )
    last = CandidateSyncJob.objects.filter(kind="regular").latest("pk")
    assert candidate_sync.run_candidate_sync(last.pk) == "PARTIAL"
    assert last.items.get().state == CandidateSyncItem.State.FAILED
    assert last.items.get().issue == "source_version_unavailable"
    source.refresh_from_db()
    assert source.read_issue == "source_version_unavailable"
    assert source.source_modified_ms == STAMP + 1
    assert source.snapshot["work_location"] == "已更正地点"


def test_filter_and_known_record_http_contract(verified_configuration):
    config = current_candidate_sync_config()
    observed = []

    def endpoint(request):
        url = request.url.path
        if url.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake-token"})
        if url.endswith("/tenant/query"):
            data = {"tenant": {"tenant_key": "test-tenant"}}
        elif url.endswith("/search"):
            observed.append(json.loads(request.content))
            data = {"items": [raw_record("recA", number="R-1")], "has_more": False, "total": 1}
        else:
            assert url.endswith("/batch_get")
            assert json.loads(request.content) == {
                "record_ids": ["recA"],
                "automatic_fields": True,
            }
            data = {"records": [raw_record("recA", status="通过")]}
        return httpx.Response(200, json={"code": 0, "data": data})

    reader = CandidateReader(config.table, transport=httpx.MockTransport(endpoint))
    assert reader.number_hits("recruitment_number", "R-1") == {"recA"}
    assert observed[0]["field_names"] == ["recruitment_number"]
    assert observed[0]["filter"]["conditions"][0]["operator"] == "is"
    assert observed[0]["automatic_fields"] is False
    records, _, _ = reader.search_page(["recruitment_number"], observed[0]["filter"]["conditions"])
    assert observed[1]["automatic_fields"] is True
    assert (
        records[0]["last_modified_time"] == reader.known_records(["recA"])[0]["last_modified_time"]
    )
    assert reader.known_records(["recA"])[0]["fields"]["first_day_status"] == "通过"
    with pytest.raises(ContractClientError, match="candidate_filter_required"):
        reader.search_page(["recruitment_number"], [])


def test_candidate_snapshot_extracts_text_from_url_typed_email_field():
    # 1.0 候选人表的邮箱字段被切成 URL 类型后，段内 type 为 "url"，
    # 记录仍应按文本提取，而不是整条判为 source_record_invalid。
    names = {"name": "姓名", "email": "邮箱", "recruitment_number": "招聘入职编号"}
    row = {
        "fields": {
            "姓名": [{"type": "text", "text": "候选人"}],
            "邮箱": [
                {
                    "type": "url",
                    "link": "mailto:candidate@example.com",
                    "text": "candidate@example.com",
                }
            ],
            "招聘入职编号": [{"type": "text", "text": "ZPL000034357"}],
        }
    }
    assert candidate_snapshot(row, names) == {
        "name": "候选人",
        "email": "candidate@example.com",
        "recruitment_number": "ZPL000034357",
    }


def test_candidate_snapshot_normalizes_recruitment_field_shapes_without_urls():
    names = {
        "name": "姓名",
        "phone": "联系方式",
        "department": "部门",
        "project_owner": "项目负责人",
        "minor_language_levels": "小语种等级水平（多选）",
        "resume_attachment": "简历附件",
        "interview_registration": "面试登记",
        "arrival_date": "人员到岗日期",
        "training_result": "培训结果评定",
    }
    row = {
        "fields": {
            "姓名": [{"type": "text", "text": "候选人"}],
            "联系方式": "13800000000",
            "部门": {"type": 1, "value": ["交付部"]},
            "项目负责人": {"type": 11, "value": [{"name": "负责人", "id": "ou_test"}]},
            "小语种等级水平（多选）": ["B2", "C1"],
            "简历附件": [
                {
                    "file_token": "file_test",
                    "name": "resume.pdf",
                    "type": "pdf",
                    "size": 12,
                    "tmp_url": "secret-url",
                }
            ],
            "面试登记": {"link_record_ids": ["rec_interview"]},
            "人员到岗日期": STAMP,
            "培训结果评定": "通过",
        }
    }
    assert candidate_snapshot(row, names) == {
        "name": "候选人",
        "phone": "13800000000",
        "department": "交付部",
        "project_owner": [{"name": "负责人", "id": "ou_test"}],
        "minor_language_levels": ["B2", "C1"],
        "resume_attachment": [
            {"file_token": "file_test", "name": "resume.pdf", "type": "pdf", "size": 12}
        ],
        "interview_registration": {"linked_record_ids": ["rec_interview"]},
        "arrival_date": "2026-11-17",
        "training_result": "通过",
    }


@pytest.mark.django_db
def test_manual_arrival_interval_refreshes_a_rescheduled_known_record(
    verified_configuration, monkeypatch
):
    from datetime import date

    config = current_candidate_sync_config()
    candidate_sync.hr.apply_formal_candidate_observation(
        source=config.source,
        record_id="recMoved",
        batch_id=1,
        mapping_version=1,
        observed_at=MIDNIGHT,
        source_modified_ms=STAMP,
        snapshot={
            "name": "新人",
            "role": "工程师",
            "arrival_date": "2026-11-17",
            "first_day_status": "待确定",
        },
        is_part_time=False,
        kind="arrival",
        business_date=MIDNIGHT.date(),
        conditions={"arrival_from": "2026-11-01", "arrival_through": "2026-11-30"},
        scope_map={"projects": {}, "departments": {}},
        number_status="missing",
    )
    actor, _ = create_ready_actor(verified_configuration, suffix="arrival-manual")
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="integration", codename="sync_candidates")
    )
    looked_up = []

    class Reader:
        def __init__(self, source):
            pass

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            assert len(conditions) == 2
            assert int(conditions[0]["value"][1]) < int(
                datetime(2026, 11, 1, tzinfo=candidate_sync.BUSINESS_TZ).timestamp() * 1000
            )
            return [], "", 0

        def known_records(self, ids):
            looked_up.extend(ids)
            result = raw_record("recMoved", modified=STAMP + 1)
            result["fields"]["arrival_date"] = int(
                datetime(2026, 12, 10, tzinfo=candidate_sync.BUSINESS_TZ).timestamp() * 1000
            )
            return [result]

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    result = candidate_sync.request_candidate_sync(
        actor,
        kind="arrival",
        request_key="full-manual-range",
        arrival_from=date(2026, 11, 1),
        arrival_through=date(2026, 11, 30),
    )
    job = CandidateSyncJob.objects.get(public_id=result["id"])
    assert candidate_sync.run_candidate_sync(job.pk) == "PARTIAL"
    assert looked_up == ["recMoved"]
    assert Candidate.objects.count() == 1
    assert Candidate.objects.get().details["arrival_date"] == "2026-12-10"
    assert job.items.get().from_known_refresh
    assert (
        candidate_sync.request_candidate_sync(
            actor,
            kind="arrival",
            request_key="full-manual-range",
            arrival_from=date(2026, 11, 1),
            arrival_through=date(2026, 11, 30),
        )["id"]
        == result["id"]
    )


@pytest.mark.django_db
def test_supplement_name_filter_uses_contains_and_allows_partial_match(
    verified_configuration, monkeypatch
):
    from modules.integration.feishu.candidate_reader import source_conditions

    actor, _ = create_ready_actor(verified_configuration, suffix="supplement-partial")
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="integration",
            codename__in=["supplement_candidates", "view_candidate_sync"],
        )
    )
    recorded = []

    class Reader:
        def __init__(self, source):
            pass

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            recorded.append(conditions)
            return [raw_record("recPartial", name="【测试】MMOS测试")], "", 1

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    assert source_conditions(
        {"name": "姓名"}, "supplement", MIDNIGHT.date(), {"name": "MMOS测试"}
    ) == [{"field_name": "姓名", "operator": "contains", "value": ["MMOS测试"]}]
    receipt = candidate_sync.request_candidate_sync(
        actor,
        kind="supplement",
        request_key="partial-name-job",
        name="mmos测试",
    )
    job = CandidateSyncJob.objects.get(public_id=receipt["id"])
    assert candidate_sync.run_candidate_sync(job.pk) == "PARTIAL"
    assert recorded == [[{"field_name": "name", "operator": "contains", "value": ["mmos测试"]}]]
    assert Candidate.objects.get().details["name"] == "【测试】MMOS测试"
    assert Candidate.objects.get().details["training_flow"] == "project_v1"
    detail = candidate_sync.candidate_sync_job(actor, job.public_id, page=1, page_size=10)
    assert detail["conditions"] == {"name": "mmos测试"}
    assert detail["candidate_names"] == ["【测试】MMOS测试"]
    assert detail["total_items"] == 1
    assert detail["results"][0]["name"] == "【测试】MMOS测试"
    assert detail["results"][0]["arrival_date"] == "2026-11-17"
    jobs_page = candidate_sync.candidate_sync_jobs(actor, page=1, page_size=10)
    assert jobs_page["items"][0]["candidate_names"] == ["【测试】MMOS测试"]
    assert jobs_page["items"][0]["requester_name"] == "测试人员"


def test_personnel_type_is_preferred_for_part_time_classification():
    config = type("Config", (), {"internal_roles": frozenset({"工程师"})})()
    assert (
        candidate_sync._part_time(
            {"personnel_type": "兼职劳务", "role": "工程师"}, config, {"工程师", "兼职"}
        )
        is True
    )
    assert (
        candidate_sync._part_time(
            {"personnel_type": "全职", "role": "兼职"}, config, {"工程师", "兼职"}
        )
        is False
    )
    assert (
        candidate_sync._part_time(
            {"personnel_type": "新类型", "role": "工程师"}, config, {"工程师", "兼职"}
        )
        is None
    )


@pytest.mark.django_db
def test_preview_candidate_sync_returns_live_matches_and_sync_status(
    verified_configuration, monkeypatch
):
    actor, _ = create_ready_actor(verified_configuration, suffix="preview-sync")
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="integration", codename="supplement_candidates"
        )
    )
    config = candidate_sync.current_candidate_sync_config()
    CandidateSourceRecord.objects.create(
        source=config.source,
        record_id="recExisting",
        disposition="internal",
        snapshot={"name": "已有候选"},
        last_batch=1,
        mapping_version=1,
        source_modified_ms=1,
        last_success_at=MIDNIGHT,
    )

    class Reader:
        def __init__(self, source):
            pass

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor="", page_size=20):
            return (
                [
                    raw_record("recExisting", name="已有候选", number="ZP1"),
                    raw_record("recNew", name="蛋小黄", number="ZP2"),
                ],
                "",
                2,
            )

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    preview = candidate_sync.preview_candidate_sync(actor, name="候选")
    assert preview["total"] == 2
    assert preview["has_more"] is False
    assert [item["sync_status"] for item in preview["items"]] == ["existing", "new_internal"]
    assert preview["items"][1]["name"] == "蛋小黄"
    assert candidate_sync._part_time({"role": "工程师"}, config, {"工程师", "兼职"}) is False


@pytest.mark.django_db
def test_supplement_interval_refreshes_rescheduled_checked_out_known_record(
    verified_configuration, monkeypatch
):
    from datetime import date

    from modules.hr.models import TrainingCheckout

    config = current_candidate_sync_config()
    candidate_sync.hr.apply_formal_candidate_observation(
        source=config.source,
        record_id="recSuppMoved",
        batch_id=1,
        mapping_version=1,
        observed_at=MIDNIGHT,
        source_modified_ms=STAMP,
        snapshot={
            "name": "新人",
            "role": "工程师",
            "arrival_date": "2026-11-17",
            "first_day_status": "培训中",
        },
        is_part_time=False,
        kind="supplement",
        business_date=MIDNIGHT.date(),
        conditions={"name": "新人", "arrival_from": "2026-11-01", "arrival_through": "2026-11-30"},
        scope_map={"projects": {}, "departments": {}},
        number_status="missing",
    )
    candidate = Candidate.objects.get()
    TrainingCheckout.objects.create(
        identity_key="checked-out-supp-moved",
        identity_app_id="app",
        identity_tenant="tenant",
        identity_open_id="open-supp-moved",
        name="新人",
        phone="13800000001",
        training_location="金山大厦4108",
        intention="participate",
        business_date=MIDNIGHT.date(),
        match_state="matched",
        candidate=candidate,
    )
    actor, _ = create_ready_actor(verified_configuration, suffix="supplement-reschedule")
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="integration", codename="supplement_candidates"
        )
    )
    looked_up = []

    class Reader:
        def __init__(self, source):
            pass

        def verify_candidate_schema(self, mapping):
            return {key: key for key in mapping}, {"工程师", "兼职"}

        def search_page(self, names, conditions, *, cursor=""):
            return [], "", 0

        def known_records(self, ids):
            looked_up.extend(ids)
            result = raw_record("recSuppMoved", modified=STAMP + 1)
            result["fields"]["arrival_date"] = int(
                datetime(2026, 12, 10, tzinfo=candidate_sync.BUSINESS_TZ).timestamp() * 1000
            )
            return [result]

    monkeypatch.setattr(candidate_sync, "CandidateReader", Reader)
    result = candidate_sync.request_candidate_sync(
        actor,
        kind="supplement",
        request_key="supplement-old-range",
        name="新人",
        arrival_from=date(2026, 11, 1),
        arrival_through=date(2026, 11, 30),
    )
    job = CandidateSyncJob.objects.get(public_id=result["id"])
    assert candidate_sync.run_candidate_sync(job.pk) == "PARTIAL"
    assert looked_up == ["recSuppMoved"]
    assert Candidate.objects.get().details["arrival_date"] == "2026-12-10"
    assert job.items.get().from_known_refresh
