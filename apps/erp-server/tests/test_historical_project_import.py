"""Historical intake uses real sessions, authority, persistence and transactions."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from django.core import signing
from django.db import IntegrityError, close_old_connections, connections, transaction
from ninja.errors import HttpError
from tests.test_pmo_project_initiation import case as initiation_case
from tests.test_pmo_project_initiation import grant, ok, post

from modules.annotation.models import Project, ProjectInitiationRequest, ProjectRequirement
from modules.audit.models import BusinessOperation


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def case(settings, request, monkeypatch):
    actors = initiation_case.__wrapped__(settings, request, monkeypatch)
    grant(actors.pmo.user, actors.pmo.person, "edit_project_basics")
    grant(actors.pmo.user, actors.pmo.person, "change_project")
    return actors


def row(case, **changes):
    return {
        "row_key": "source-row-1",
        "project_code": "HISTORY-001",
        "project_name": "合成历史项目",
        "pm_id": case.pm.person.pk,
        "source_url": "https://example.test/sheets/history",
        "source_label": "合成历史清单",
        "hold_reason": "",
        "selected": True,
        **changes,
    }


def preview(case, rows=None, actor=None):
    return post(
        (actor or case.pmo).client,
        "historical-project-import/preview",
        {"customer_id": case.requirement.customer_id, "rows": rows or [row(case)]},
    )


def confirm(case, token, key="history-key", actor=None):
    return post(
        (actor or case.pmo).client,
        "historical-project-import/confirm",
        {"confirmation_token": token, "idempotency_key": key},
    )


@pytest.mark.django_db
def test_permissions_and_preview_do_not_write(case):
    assert preview(case, actor=case.pm).status_code == 403
    result = ok(preview(case))
    assert result["confirmation_token"]
    assert result["ready_count"] == result["selected_count"] == 1
    assert result["blocked_count"] == 0
    assert not Project.objects.filter(project_code="HISTORY-001").exists()


@pytest.mark.django_db
def test_confirm_preserves_code_with_real_initial_state_and_no_fabricated_workflow(case, settings):
    settings.PROJECT_FLOW_REVISION = 7
    original_requirements = ProjectRequirement.objects.count()
    original_applications = ProjectInitiationRequest.objects.count()
    result = ok(confirm(case, ok(preview(case))["confirmation_token"]))
    assert result["created_count"] == 1 and result["replayed"] is False
    project = Project.objects.get(pk=result["items"][0]["project_id"])
    assert project.project_code == "HISTORY-001"
    assert project.pm_id == case.pm.person.pk
    assert project.requirement_id is None and project.parent_id is None
    assert not project.is_legacy and project.commercial_workflow_version == 2
    assert project.project_origin == "HISTORICAL_IMPORT"
    assert project.historical_import_metadata["row_key"] == "source-row-1"
    assert project.status == "OPERATING" and project.started_on is None
    assert project.flow_revision == 1 and project.first_started_at is None
    from modules.annotation.models import ProjectFlowEvent, ProjectStartupLink, ProjectWorkItem

    assert not ProjectStartupLink.objects.filter(project=project).exists()
    assert not ProjectFlowEvent.objects.filter(project=project).exists()
    assert not ProjectWorkItem.objects.filter(project=project).exists()
    assert list(project.status_history.values_list("from_status", "to_status")) == [
        ("", "OPERATING")
    ]
    assert ProjectRequirement.objects.count() == original_requirements
    assert ProjectInitiationRequest.objects.count() == original_applications
    assert not project.projectquote_set.exists()
    assert BusinessOperation.objects.filter(
        action="project.historical_imported", object_id=project.pk
    ).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"pm_id": None},
        {"hold_reason": "来源编号待核实"},
        {"project_code": "=A1"},
        {"project_code": "#REF!"},
        {"project_name": ""},
    ],
)
def test_selected_invalid_row_blocks_entire_confirmation(case, changes):
    invalid = row(
        case,
        **{
            "row_key": "row-2",
            "project_code": "HISTORY-002",
            "project_name": "其他历史项目",
            **changes,
        },
    )
    result = ok(preview(case, [row(case), invalid]))
    assert result["selected_count"] == 2
    assert result["blocked_count"] == 1
    assert result["ready_count"] == 1
    assert result["rows"][0]["issues"] == []
    assert result["confirmation_token"] is None


@pytest.mark.django_db
def test_unselected_candidates_participate_in_name_and_code_duplicate_checks(case):
    result = ok(preview(case, [row(case), row(case, row_key="row-2", selected=False)]))
    assert result["confirmation_token"] is None
    assert all(item["issues"] for item in result["rows"])


@pytest.mark.django_db
def test_actor_binding_tampering_and_replay_are_enforced(case):
    token = ok(preview(case))["confirmation_token"]
    assert confirm(case, token, actor=case.pm).status_code == 403
    assert confirm(case, token + "tamper").status_code == 409
    first = ok(confirm(case, token))
    replay = ok(confirm(case, token))
    assert replay == {**first, "replayed": True}
    assert Project.objects.filter(project_code="HISTORY-001").count() == 1
    another = ok(
        preview(case, [row(case, project_code="HISTORY-002", project_name="其他历史项目")])
    )
    assert confirm(case, another["confirmation_token"]).status_code == 409


@pytest.mark.django_db
def test_confirm_rechecks_pm_and_customer_facts(case):
    token = ok(preview(case))["confirmation_token"]
    case.pm.person.employee_no = ""
    case.pm.person.save(update_fields=["employee_no"])
    assert confirm(case, token).status_code == 409
    assert not Project.objects.filter(project_code="HISTORY-001").exists()


@pytest.mark.django_db
def test_dto_rejects_extra_fields_duplicate_row_keys_and_coerced_ids(case):
    assert preview(case, [row(case, salary="private")]).status_code == 422
    assert preview(case, [row(case), row(case)]).status_code == 422
    assert preview(case, [row(case, pm_id=str(case.pm.person.pk))]).status_code == 422


@pytest.mark.django_db
def test_audit_failure_rolls_back_projects_and_batch(case, monkeypatch):
    from modules.annotation.models import HistoricalProjectImportBatch
    from modules.annotation.use_cases import historical_imports

    token = ok(preview(case))["confirmation_token"]

    def fail(**kwargs):
        raise RuntimeError("audit storage unavailable")

    monkeypatch.setattr(historical_imports, "record_business_operation", fail)
    with pytest.raises(RuntimeError, match="audit storage"):
        confirm(case, token)
    assert not Project.objects.filter(project_code="HISTORY-001").exists()
    assert not HistoricalProjectImportBatch.objects.exists()


@pytest.mark.django_db
def test_expired_token_is_rejected(case, monkeypatch):
    token = ok(preview(case))["confirmation_token"]
    now = signing.time.time()
    monkeypatch.setattr(signing.time, "time", lambda: now + 901)
    assert confirm(case, token).status_code == 409


@pytest.mark.django_db
def test_customer_change_and_database_name_conflict_invalidate_preview(case):
    token = ok(preview(case))["confirmation_token"]
    customer = case.requirement.customer
    customer.status = "INACTIVE"
    customer.save(update_fields=["status"])
    assert confirm(case, token).status_code == 409
    customer.status = "ACTIVE"
    customer.save(update_fields=["status"])
    Project.objects.create(
        project_code="CONFLICT-CODE", project_name="  合成历史项目\u3000", customer=customer
    )
    assert confirm(case, token).status_code == 409
    assert not Project.objects.filter(project_code="HISTORY-001").exists()


@pytest.mark.django_db
def test_confirm_and_replay_recheck_revoked_maintenance_authority(case):
    from modules.iam.models import PermissionScope

    token = ok(preview(case))["confirmation_token"]
    ok(confirm(case, token))
    case.pmo.user.user_permissions.remove(
        *case.pmo.user.user_permissions.filter(
            codename__in=["edit_project_basics", "change_project", "manage_all_projects"]
        )
    )
    PermissionScope.objects.filter(
        person=case.pmo.person,
        permission__codename__in=["edit_project_basics", "change_project", "manage_all_projects"],
    ).delete()
    assert confirm(case, token).status_code == 403


@pytest.mark.django_db
def test_authorized_other_actor_cannot_consume_preview(case):
    for code in (
        "view_project",
        "change_project",
        "edit_project_basics",
        "manage_all_projects",
        "view_application",
        "edit_application",
        "direct_create_project",
        "assign_application_pm",
    ):
        grant(case.other.user, case.other.person, code)
    token = ok(preview(case))["confirmation_token"]
    assert confirm(case, token, actor=case.other).status_code == 409


@pytest.mark.django_db
@pytest.mark.parametrize(
    "field,value", [("employee_no", ""), ("status", "INACTIVE"), ("employment_status", "LEFT")]
)
def test_preview_blocks_ineligible_pm_without_defaulting_to_actor(case, field, value):
    setattr(case.pm.person, field, value)
    case.pm.person.save(update_fields=[field])
    result = ok(preview(case))
    assert result["confirmation_token"] is None
    assert result["rows"][0]["pm_id"] == case.pm.person.pk
    assert result["rows"][0]["pm_label"] == ""


@pytest.mark.django_db
def test_native_required_links_and_historical_pm_constraints_remain_enforced(case):
    values = {
        "project_code": "CONSTRAINT-1",
        "project_name": "约束测试项目",
        "customer": case.requirement.customer,
        "is_legacy": False,
    }
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.create(**values, pm=case.pm.person)
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.create(**values, project_origin="HISTORICAL_IMPORT")


@pytest.mark.django_db
def test_ordinary_edit_cannot_change_source_code_or_evidence(case):
    from tests.test_pmo_project_initiation import BASE

    result = ok(confirm(case, ok(preview(case))["confirmation_token"]))
    project = Project.objects.get(pk=result["items"][0]["project_id"])
    for changes in (
        {"project_origin": "NATIVE"},
        {"project_code": "REPLACED"},
        {"historical_import_metadata": {}},
    ):
        response = case.pmo.client.patch(
            BASE + f"projects/{project.pk}",
            {"version": project.version, **changes},
            content_type="application/json",
        )
        assert response.status_code == 422
    project.refresh_from_db()
    assert project.project_origin == "HISTORICAL_IMPORT"
    assert project.project_code == "HISTORY-001"
    assert project.historical_import_metadata["original_project_code"] == "HISTORY-001"


@pytest.mark.django_db
@pytest.mark.parametrize("conflict", ["code", "name"])
def test_database_uniqueness_race_returns_conflict_and_rolls_back_batch(
    case, monkeypatch, conflict
):
    from modules.annotation.models import HistoricalProjectImportBatch
    from modules.annotation.use_cases import historical_imports

    token = ok(preview(case))["confirmation_token"]
    inspect = historical_imports.inspect_rows

    def raced_inspection(data):
        result = inspect(data)
        Project.objects.create(
            project_code="HISTORY-001" if conflict == "code" else "RACED-CODE",
            project_name="合成历史项目" if conflict == "name" else "并发创建其他项目",
            customer=case.requirement.customer,
        )
        return result

    monkeypatch.setattr(historical_imports, "inspect_rows", raced_inspection)
    assert confirm(case, token).status_code == 409
    assert not HistoricalProjectImportBatch.objects.exists()
    assert not Project.objects.filter(project_code="HISTORY-001").exists()


@pytest.mark.django_db
def test_capabilities_require_full_project_maintenance(case):
    from tests.test_pmo_project_initiation import BASE

    path = BASE + "historical-project-import/capabilities"
    assert ok(case.pmo.client.get(path)) == {"allowed": True}
    assert ok(case.pm.client.get(path)) == {"allowed": False}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "code",
    ["VLOOKUP(A1,B:C,2,0)", " HISTORY-001", "HISTORY-001 ", "HISTORY\n001", "HISTORY\u200b001"],
)
def test_preview_blocks_formula_text_and_unmodified_unsafe_original_codes(case, code):
    result = ok(preview(case, [row(case, project_code=code)]))
    assert result["confirmation_token"] is None
    assert result["rows"][0]["project_code"] == code


@pytest.mark.django_db
def test_preview_checks_139_rows_with_bounded_project_queries(case):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as small:
        ok(preview(case))
    rows = [
        row(
            case,
            row_key=f"row-{i}",
            project_code=f"HISTORY-{i:03d}",
            project_name=f"合成历史候选{i}",
        )
        for i in range(139)
    ]
    with CaptureQueriesContext(connection) as large:
        result = ok(preview(case, rows))
    assert len(result["rows"]) == result["ready_count"] == 139
    assert len(large) <= len(small) + 3


@pytest.mark.django_db
@pytest.mark.parametrize(
    "field",
    [
        "project_code",
        "project_name",
        "row_key",
        "source_url",
        "source_label",
        "hold_reason",
    ],
)
@pytest.mark.parametrize("unsafe", ["\x00", "\ud800", "\udfff"])
def test_preview_rejects_serialization_unsafe_text_before_sql_or_token(case, field, unsafe):
    from modules.annotation.models import HistoricalProjectImportBatch

    project_count = Project.objects.count()
    result = preview(case, [row(case, **{field: "unsafe" + unsafe + "text"})])
    assert result.status_code == 422
    assert Project.objects.count() == project_count
    assert not HistoricalProjectImportBatch.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("unsafe", ["\x00", "\ud800", "\udfff"])
def test_confirm_rejects_serialization_unsafe_idempotency_key_before_sql(case, unsafe):
    from modules.annotation.models import HistoricalProjectImportBatch

    token = ok(preview(case))["confirmation_token"]
    assert confirm(case, token, key="unsafe" + unsafe + "key").status_code == 422
    assert not Project.objects.filter(project_code="HISTORY-001").exists()
    assert not HistoricalProjectImportBatch.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("unsafe", ["\x00", "\ud800", "\udfff"])
def test_confirm_revalidates_unsafe_rows_in_existing_signed_preview(case, unsafe):
    from modules.annotation.models import HistoricalProjectImportBatch
    from modules.annotation.use_cases.historical_imports import SALT

    token = ok(preview(case))["confirmation_token"]
    snapshot = signing.loads(token, salt=SALT)
    snapshot["rows"][0]["row_key"] = "unsafe" + unsafe + "row"
    existing_token = signing.dumps(snapshot, salt=SALT, compress=True)
    assert confirm(case, existing_token).status_code == 422
    assert not Project.objects.filter(project_code="HISTORY-001").exists()
    assert not HistoricalProjectImportBatch.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_confirm_is_atomic_and_idempotent(case, same_key):
    from modules.annotation import services
    from modules.annotation.models import HistoricalProjectImportBatch
    from modules.iam.models import User

    token = ok(preview(case))["confirmation_token"]
    actor_id = case.pmo.user.pk

    def consume(key):
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            return 200, services.historical_project_import_confirm(
                actor, {"confirmation_token": token, "idempotency_key": key}
            )
        except HttpError as exc:
            return exc.status_code, None
        finally:
            connections.close_all()

    keys = ["parallel", "parallel" if same_key else "parallel-other"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(consume, keys))
    assert sorted(status for status, _ in results) == ([200, 200] if same_key else [200, 409])
    assert Project.objects.filter(project_code="HISTORY-001").count() == 1
    assert HistoricalProjectImportBatch.objects.count() == 1
    if same_key:
        assert sorted(result["replayed"] for _, result in results) == [False, True]
