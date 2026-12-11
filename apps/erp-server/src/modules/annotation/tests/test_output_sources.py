from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation import services
from modules.annotation.models import ProjectOutputConfiguration, ProjectOutputConfigurationEvent
from modules.annotation.use_cases import output_sources as domain
from modules.iam.models import User


def test_output_source_public_service_exists():
    assert callable(getattr(services, "save_output_source", None))


@pytest.mark.parametrize(
    "path",
    ["sheets/book", "wiki/sheetnode", "base/book", "base/book?table=t1", "wiki/basenode"],
)
def test_preview_and_save_reject_unselected_output_candidates(output_fixture, monkeypatch, path):
    from modules.integration.feishu.table_client import FeishuTableClient
    from modules.integration.use_cases.output_source_options import resolve_project_output_source

    f = output_fixture
    previous = f.configure()

    def get(self, path, params=None):
        if "get_node" in path:
            kind = "sheet" if params["token"] == "sheetnode" else "bitable"
            return {"node": {"obj_type": kind, "obj_token": "book"}}
        return {"sheets": [{"sheet_id": "s1"}, {"sheet_id": "s2"}]}

    def pages(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "t1"}, {"table_id": "t2"}]
        return [{"view_id": "v1"}, {"view_id": "v2"}] if "/t1/" in path else [{"view_id": "v3"}]

    monkeypatch.setattr(FeishuTableClient, "get", get)
    monkeypatch.setattr(FeishuTableClient, "pages", pages)
    monkeypatch.setattr(
        domain.integration, "resolve_project_output_source", resolve_project_output_source
    )
    data = {"version": previous["version"], "table_url": f"https://tenant.feishu.cn/{path}"}
    for action in (services.preview_output_source, services.save_output_source):
        with pytest.raises(HttpError, match="请选择子表或视图") as error:
            action(f.actor, f.project.pk, data)
        assert error.value.status_code == 422
    assert domain.output_configuration(f.actor, f.project.pk) == previous
    assert ProjectOutputConfigurationEvent.objects.count() == 1


def test_explicit_binding_persists_selection_across_reordering(output_fixture, monkeypatch):
    from modules.integration.feishu.table_client import FeishuTableClient
    from modules.integration.use_cases.output_source_options import resolve_project_output_source

    f = output_fixture
    sheets = [{"sheet_id": "s1", "index": 0}, {"sheet_id": "s2", "index": 1}]
    monkeypatch.setattr(FeishuTableClient, "get", lambda *a, **kw: {"sheets": sheets})
    monkeypatch.setattr(
        domain.integration, "resolve_project_output_source", resolve_project_output_source
    )
    saved = services.save_output_source(
        f.actor,
        f.project.pk,
        {"version": 0, "table_url": "https://tenant.feishu.cn/sheets/book?sheet=s1"},
    )
    assert saved["table_url"] == "https://tenant.feishu.cn/sheets/book?sheet=s1"
    old_identity = saved["logical_source_id"]
    sheets[:] = [{"sheet_id": "s2", "index": 0}, {"sheet_id": "s1", "index": 1}]
    saved = services.save_output_source(
        f.actor,
        f.project.pk,
        {"version": 1, "table_url": saved["table_url"]},
    )
    assert saved["table_id"] == "s1" and saved["logical_source_id"] == old_identity


def test_output_source_contract_supports_file_and_validation_state():
    from modules.annotation.output_schemas import OutputConfigurationInput, OutputConfigurationOut

    assert OutputConfigurationInput(version=0, kind="FILE", file_id=1).kind == "FILE"
    assert "sync_ready" in OutputConfigurationOut.model_fields


def test_missing_optional_column_does_not_reject_configuration(output_fixture):
    f = output_fixture
    result = f.configure()
    assert result["status"] == "CONFIGURED"
    assert result["missing_columns"] == []
    assert result["sync_ready"] is True
    assert result["version"] == 1
    assert ProjectOutputConfigurationEvent.objects.count() == 1


def test_failed_replacement_preserves_good_configuration(output_fixture, monkeypatch):
    f = output_fixture
    good = f.configure()

    def failed(url):
        raise ValueError("SECRET_EXTERNAL_BODY")

    monkeypatch.setattr(domain.integration, "resolve_project_output_source", failed)
    with pytest.raises(HttpError) as error:
        f.configure(version=1)
    assert "SECRET" not in str(error.value)
    assert domain.output_configuration(f.actor, f.project.pk) == good
    assert ProjectOutputConfigurationEvent.objects.count() == 1


def test_stale_version_rejected_before_network(output_fixture, monkeypatch):
    f = output_fixture
    f.configure()

    def unexpected(url):
        pytest.fail("stale request must not perform IO")

    monkeypatch.setattr(domain.integration, "resolve_project_output_source", unexpected)
    with pytest.raises(HttpError) as error:
        f.configure(version=0)
    assert error.value.status_code == 409


def test_validation_lease_and_expired_recovery(output_fixture):
    f = output_fixture
    f.configure()
    ProjectOutputConfiguration.objects.update(
        validation_token="busy", validation_expires_at=timezone.now() + timedelta(seconds=20)
    )
    with pytest.raises(HttpError) as error:
        f.configure(version=1)
    assert error.value.status_code == 409
    ProjectOutputConfiguration.objects.update(
        validation_expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert f.configure(version=1)["version"] == 2


def test_external_validation_runs_without_atomic_lock(output_fixture, monkeypatch):
    f = output_fixture
    original = domain.integration.read_project_table_source

    def read(*args, **kwargs):
        # Pytest db adds an outer transaction; only its savepoints may remain.
        from django.db import connection

        assert len(connection.savepoint_ids) <= 1
        with pytest.raises(HttpError) as error:
            f.configure()
        assert error.value.status_code == 409
        return original(*args, **kwargs)

    monkeypatch.setattr(domain.integration, "read_project_table_source", read)
    f.configure()


def test_disable_history_and_stable_identity(output_fixture):
    f = output_fixture
    first = f.configure()
    second = f.configure(version=1)
    assert second["logical_source_id"] == first["logical_source_id"]
    disabled = domain.save_output_source(f.actor, f.project.pk, dict(version=2, table_url=""))
    assert disabled["status"] == "DISABLED" and not disabled["sync_ready"]
    event = ProjectOutputConfigurationEvent.objects.latest("pk")
    assert event.source_version == 3 and event.before_state["status"] == "CONFIGURED"


@pytest.mark.parametrize("role", ["PM", "PA"])
def test_self_scope_without_member_delegation_is_limited_to_pm(output_fixture, monkeypatch, role):
    f = output_fixture
    user = User.objects.create_user(username=role)
    monkeypatch.setattr(domain, "active_person_id", lambda actor: f.person.pk)
    if role == "PA":
        f.project.role_assignments.create(role="PA", person=f.person)
        f.project.pm = None
        f.project.save()
    monkeypatch.setattr(domain, "business_permissions_enabled", lambda: True)
    monkeypatch.setattr(
        domain,
        "business_permission_scope",
        lambda actor, code: "self" if code == domain.MANAGE else "none",
    )
    if role == "PA":
        with pytest.raises(PermissionDenied):
            domain.save_output_source(user, f.project.pk, dict(version=0, table_url=""))
        assert domain.output_sources(user)["count"] == 0
        return
    result = domain.save_output_source(user, f.project.pk, dict(version=0, table_url=""))
    assert result["can_edit"]
    assert domain.output_sources(user)["count"] == 1


def test_unauthorized_and_out_of_scope(output_fixture, monkeypatch):
    f = output_fixture
    user = User.objects.create_user(username="outsider")
    with pytest.raises(PermissionDenied):
        domain.output_configuration(user, f.project.pk)
    monkeypatch.setattr(domain, "business_permissions_enabled", lambda: True)
    monkeypatch.setattr(domain, "business_permission_scope", lambda actor, code: "self")
    with pytest.raises(PermissionDenied):
        domain.save_output_source(user, f.project.pk, dict(version=0, table_url=""))


def test_readonly_full_scope_and_permission_revoke(output_fixture, monkeypatch):
    f = output_fixture
    user = User.objects.create_user(username="pmo")
    monkeypatch.setattr(domain, "business_permissions_enabled", lambda: True)
    monkeypatch.setattr(
        domain,
        "business_permission_scope",
        lambda actor, code: "all" if code == domain.VIEW else "none",
    )
    assert domain.output_sources(user)["count"] == 1
    assert not domain.output_configuration(user, f.project.pk)["can_edit"]
    with pytest.raises(PermissionDenied):
        domain.save_output_source(user, f.project.pk, dict(version=0, table_url=""))
    monkeypatch.setattr(domain, "business_permission_scope", lambda actor, code: "none")
    with pytest.raises(PermissionDenied):
        domain.output_sources(user)


def test_permission_rechecked_after_validation(output_fixture, monkeypatch):
    f = output_fixture
    f.configure()
    original = domain.integration.read_project_table_source

    def revoke(*args, **kw):
        monkeypatch.setattr(domain, "output_allowed", lambda *args, **kw: False)
        return original(*args, **kw)

    monkeypatch.setattr(domain.integration, "read_project_table_source", revoke)
    with pytest.raises(PermissionDenied):
        f.configure(version=1)
    row = ProjectOutputConfiguration.objects.get(project=f.project)
    assert row.version == 1 and row.source_status == "CONFIGURED"


def test_file_project_or_purpose_mismatch(output_fixture):
    f = output_fixture
    with pytest.raises(HttpError) as error:
        domain.save_output_source(f.actor, f.project.pk, dict(version=0, kind="FILE", file_id=999))
    assert error.value.status_code == 422
    assert not ProjectOutputConfigurationEvent.objects.exists()


def test_legacy_explicit_output_view_without_project_permission(output_fixture):
    from django.contrib.auth.models import Permission

    f = output_fixture
    user = User.objects.create_user(username="output-reader")
    user.user_permissions.add(
        Permission.objects.get(
            codename="view_project_output_configuration", content_type__app_label="annotation"
        )
    )
    assert domain.output_sources(user)["count"] == 1
    capabilities = services.capabilities(user)
    assert capabilities["operations"][domain.VIEW]
    assert not capabilities["can_view_projects"]
    assert not domain.output_configuration(user, f.project.pk)["can_edit"]
    with pytest.raises(PermissionDenied):
        domain.save_output_source(user, f.project.pk, dict(version=0, table_url=""))


def test_version_rechecked_after_external_validation(output_fixture, monkeypatch):
    f = output_fixture
    f.configure()
    original = domain.integration.read_project_table_source

    def changed(*args, **kwargs):
        ProjectOutputConfiguration.objects.filter(project=f.project).update(version=2)
        return original(*args, **kwargs)

    monkeypatch.setattr(domain.integration, "read_project_table_source", changed)
    with pytest.raises(HttpError) as error:
        f.configure(version=1)
    assert error.value.status_code == 409
    assert ProjectOutputConfigurationEvent.objects.count() == 1


def test_old_configuration_requires_validation(output_fixture):
    f = output_fixture
    ProjectOutputConfiguration.objects.create(
        project=f.project, table_url="https://tenant.feishu.cn/base/old", updated_by=f.actor
    )
    result = domain.output_configuration(f.actor, f.project.pk)
    assert result["status"] == "NEEDS_VALIDATION" and not result["sync_ready"]


def test_output_file_access_uses_output_scope(output_fixture, monkeypatch):
    from modules.annotation import services

    f = output_fixture
    user = User.objects.create_user(username="file-pa")
    monkeypatch.setattr(domain, "active_person_id", lambda actor: f.person.pk)
    monkeypatch.setattr(domain, "_scope", lambda actor, *args, **kwargs: "self")
    assert services.project_file_access(user, f.project.pk, purpose="OUTPUT", write=True) == {
        "project_id": f.project.pk
    }


def test_legacy_explicit_manage_supports_save_and_upload_without_project_read(output_fixture):
    from django.contrib.auth.models import Permission

    from modules.annotation import services

    f = output_fixture
    user = User.objects.create_user(username="output-manager")
    user.user_permissions.add(
        Permission.objects.get(
            codename="manage_project_output_configuration", content_type__app_label="annotation"
        )
    )
    assert domain.save_output_source(user, f.project.pk, dict(version=0, table_url=""))["can_edit"]
    capabilities = services.capabilities(user)
    assert capabilities["operations"][domain.MANAGE]
    assert not capabilities["can_view_projects"]
    assert (
        services.project_file_access(user, f.project.pk, purpose="OUTPUT", write=True)["project_id"]
        == f.project.pk
    )


@pytest.mark.parametrize(
    "code,phrase",
    [
        ("source_selection_required", "子表"),
        ("worksheet_selection_required", "工作表"),
        ("permission_denied", "权限"),
        ("secret-upstream-body", "来源暂时"),
    ],
)
def test_source_error_codes_are_sanitized_and_actionable(output_fixture, monkeypatch, code, phrase):
    f = output_fixture

    def failed(url):
        raise domain.integration.ProjectTableSourceError(code)

    monkeypatch.setattr(domain.integration, "resolve_project_output_source", failed)
    with pytest.raises(HttpError) as error:
        f.configure()
    assert phrase in str(error.value)
    assert "secret-upstream-body" not in str(error.value)
    assert domain.output_sources(f.actor, state="UNCONFIGURED")["count"] == 1


def test_output_view_role_can_be_granted_through_public_iam_api(output_fixture):
    from modules.iam import services as iam
    from modules.iam.models import RoleProfile

    data = dict(
        kind="role",
        name="Output view role",
        permission_codes=[domain.VIEW],
        reason="synthetic output grant",
    )
    admin = User.objects.create_superuser(username="output-role-admin")
    preview = iam.authorization_preview(admin, data)
    saved = iam.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    assert (
        RoleProfile.objects.get(pk=saved["id"])
        .permissions.filter(codename="view_project_output_configuration")
        .exists()
    )


@pytest.mark.parametrize("wrong", ["project", "purpose"])
def test_controlled_file_mismatch_rejected_before_storage(output_fixture, monkeypatch, wrong):
    from modules.annotation.models import Project
    from modules.integration.models import FileObject

    f = output_fixture
    project = f.project
    if wrong == "project":
        project = Project.objects.create(
            project_code="OTHER-FILE", project_name="Other", customer=f.project.customer
        )
    file = FileObject.objects.create(
        status="READY",
        storage_key="output/private.csv",
        original_name="source.csv",
        content_type="text/csv",
        size=8,
        checksum="a" * 64,
        uploader=f.actor,
        project=project,
        purpose="PROFIT" if wrong == "purpose" else "OUTPUT",
    )

    def unexpected(*args, **kwargs):
        pytest.fail("unauthorized file must not be read")

    monkeypatch.setattr(domain.integration, "inspect_project_output_file", unexpected)
    with pytest.raises(HttpError) as error:
        domain.save_output_source(
            f.actor, f.project.pk, dict(version=0, kind="FILE", file_id=file.pk)
        )
    assert error.value.status_code == 422


def test_controlled_file_configuration_tracks_file_version(output_fixture, monkeypatch):
    from types import SimpleNamespace

    from modules.integration.models import FileObject

    f = output_fixture
    file = FileObject.objects.create(
        status="READY",
        storage_key="output/file.csv",
        original_name="source.csv",
        content_type="text/csv",
        size=8,
        checksum="b" * 64,
        uploader=f.actor,
        project=f.project,
        purpose="OUTPUT",
    )
    monkeypatch.setattr(
        domain.integration,
        "inspect_project_output_file",
        lambda *args, **kwargs: SimpleNamespace(
            headers=domain.integration.OUTPUT_COLUMNS,
            missing_columns=("有效产出量",),
            complete=True,
            errors=(),
        ),
    )
    result = domain.save_output_source(
        f.actor, f.project.pk, dict(version=0, kind="FILE", file_id=file.pk, sheet_name="")
    )
    assert result["file_id"] == file.pk and result["file_name"] == "source.csv"
    assert result["status"] == "CONFIGURED"
    event = ProjectOutputConfigurationEvent.objects.latest("pk")
    assert event.after_state["file_checksum"] == file.checksum
    disabled = domain.save_output_source(
        f.actor, f.project.pk, {"version": result["version"], "table_url": ""}
    )
    assert disabled["status"] == "DISABLED" and not disabled["sync_ready"]
    assert disabled["kind"] == "FILE"
    assert disabled["file_id"] == file.pk and disabled["file_name"] == "source.csv"
    assert disabled["present_columns"] == result["present_columns"]


@pytest.mark.parametrize(
    "code,phrase",
    [
        ("feishu_rejected", "应用权限、表格访问授权和应用配置"),
        ("feishu_unavailable", "稍后重试"),
        ("unsupported_source", "电子表格或多维表格"),
        ("sheet_not_found", "子表"),
        ("table_not_found", "数据表"),
        ("view_not_found", "视图"),
    ],
)
def test_actual_adapter_error_codes_give_safe_guidance(output_fixture, monkeypatch, code, phrase):
    f = output_fixture

    def fail(url):
        raise domain.integration.ProjectTableSourceError(code)

    monkeypatch.setattr(domain.integration, "resolve_project_output_source", fail)
    with pytest.raises(HttpError) as error:
        f.configure()
    assert phrase in str(error.value)
    assert code not in str(error.value)


def test_superadmin_can_configure_foreign_project(output_fixture):
    f = output_fixture
    admin = User.objects.create_superuser(username="output-superadmin")
    assert domain.save_output_source(admin, f.project.pk, dict(version=0, table_url=""))["can_edit"]


def test_new_source_view_never_expands_existing_role_automatically():
    from modules.iam.use_cases.permission_conversion import mapped_operations

    for code in (
        "annotation.view_project",
        "annotation.change_project",
        "annotation.manage_all_projects",
    ):
        assert domain.VIEW not in {
            mapped for mapped, scope in mapped_operations(code, "all", "allow")
        }


@pytest.mark.parametrize("revoked_field", ["is_superuser", "is_active"])
def test_stale_request_superadmin_revoked_during_validation_preserves_source(
    output_fixture, monkeypatch, revoked_field
):
    f = output_fixture
    admin = User.objects.create_superuser(username="stale-output-admin")
    first = domain.save_output_source(
        admin,
        f.project.pk,
        dict(version=0, table_url="https://tenant.feishu.cn/sheets/doc1?sheet=tab1"),
    )
    original = domain.integration.read_project_table_source

    def revoke(*args, **kwargs):
        User.objects.filter(pk=admin.pk).update(**{revoked_field: False})
        return original(*args, **kwargs)

    monkeypatch.setattr(domain.integration, "read_project_table_source", revoke)
    with pytest.raises(PermissionDenied):
        domain.save_output_source(
            admin,
            f.project.pk,
            dict(version=1, table_url="https://tenant.feishu.cn/sheets/doc1?sheet=tab1"),
        )
    row = ProjectOutputConfiguration.objects.get(project=f.project)
    assert row.version == first["version"] == 1
    assert row.source_status == "CONFIGURED"
    assert not row.validation_token and row.validation_expires_at is None
    assert ProjectOutputConfigurationEvent.objects.count() == 1
    assert admin.is_superuser and admin.is_active


def test_configured_output_updates_startup_evidence(output_fixture):
    from modules.annotation.models.project_flow import ProjectStartupLink

    f = output_fixture
    f.project.flow_revision = 7
    f.project.status = "WAITING_START"
    f.project.save(update_fields=["flow_revision", "status"])
    result = f.configure()
    link = ProjectStartupLink.objects.get(project=f.project, kind="OUTPUT")
    assert link.url == result["table_url"]
    assert link.submitted_by_id == f.actor.pk


def test_invalid_replacement_keeps_startup_evidence(output_fixture, monkeypatch):
    from modules.annotation.models.project_flow import ProjectStartupLink

    f = output_fixture
    f.project.flow_revision = 7
    f.project.save(update_fields=["flow_revision"])
    good = f.configure()
    monkeypatch.setattr(
        domain.integration,
        "resolve_project_output_source",
        lambda url: (_ for _ in ()).throw(ValueError()),
    )
    with pytest.raises(HttpError):
        f.configure(version=1)
    assert ProjectStartupLink.objects.get(project=f.project, kind="OUTPUT").url == good["table_url"]


def test_output_sources_and_options_ordered_newest_first(output_fixture):
    from datetime import UTC, datetime

    from modules.annotation.models import Project

    f = output_fixture
    nov = Project.objects.create(
        project_code="OS-20261110-1",
        project_name="来源列表十一月",
        customer=f.project.customer,
        pm=f.person,
    )
    dec_first = Project.objects.create(
        project_code="OS-20261201-1",
        project_name="来源列表十二月甲",
        customer=f.project.customer,
        pm=f.person,
    )
    dec_second = Project.objects.create(
        project_code="OS-20261201-2",
        project_name="来源列表十二月乙",
        customer=f.project.customer,
        pm=f.person,
    )
    older_higher_id = Project.objects.create(
        project_code="OS-20261028-1",
        project_name="来源列表十月补录",
        customer=f.project.customer,
        pm=f.person,
    )
    Project.objects.filter(pk=f.project.pk).update(
        created_at=datetime(2026, 10, 27, 8, 0, tzinfo=UTC)
    )
    Project.objects.filter(pk=older_higher_id.pk).update(
        created_at=datetime(2026, 10, 28, 8, 0, tzinfo=UTC)
    )
    Project.objects.filter(pk=nov.pk).update(created_at=datetime(2026, 11, 10, 8, 0, tzinfo=UTC))
    same_time = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    Project.objects.filter(pk__in=(dec_first.pk, dec_second.pk)).update(created_at=same_time)

    expected_ids = [dec_second.pk, dec_first.pk, nov.pk, older_higher_id.pk, f.project.pk]
    p1 = services.output_sources(f.actor, offset=0, limit=3)
    p2 = services.output_sources(f.actor, offset=3, limit=3)
    assert p1["count"] == 5
    assert [row["project_id"] for row in p1["items"] + p2["items"]] == expected_ids

    filtered = services.output_sources(f.actor, search="来源列表", offset=0, limit=20)
    assert [row["project_id"] for row in filtered["items"]] == [
        dec_second.pk,
        dec_first.pk,
        nov.pk,
        older_higher_id.pk,
    ]
    options = services.output_source_project_options(f.actor, search="来源列表")
    assert [row["project_id"] for row in options["items"]] == [
        dec_second.pk,
        dec_first.pk,
        nov.pk,
        older_higher_id.pk,
    ]
