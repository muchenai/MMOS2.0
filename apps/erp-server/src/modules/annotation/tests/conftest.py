from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import models, services
from modules.annotation.models import Customer, Project
from modules.annotation.project_status import ProjectStatus
from modules.annotation.use_cases import output_access, output_sources
from modules.annotation.use_cases import output_sources as domain
from modules.iam.models import BusinessPermissionCutover
from modules.integration.dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableRow,
    ProjectTableSnapshot,
)

# Output permissions a PM holds for their own projects, with their migration display names.
OUTPUT_PM_PERMISSIONS = {
    domain.MANAGE: "维护产出配置",
    output_access.VIEW: "查看项目产出",
    output_access.SYNC: "同步项目产出",
}


@pytest.fixture
def output_fixture(db, monkeypatch, settings):
    actor, person = create_ready_actor(settings, suffix="output-pm")
    actor.user_permissions.add(
        Permission.objects.get(codename="change_project", content_type__app_label="annotation")
    )
    # GRANULAR equivalent of the LEGACY change_project grant above: as PM the actor manages,
    # reads and syncs the output of their own projects. GRANULAR ignores the Django permission.
    # Granted only when the test runs in GRANULAR (the root conftest sets the mode first):
    # LEGACY also reads PermissionScope rows, and LEGACY tests clear the Django permissions to
    # prove output access ends. Tests that switch to GRANULAR themselves still grant what they
    # need. Review/bypass stay ungranted, as in LEGACY (no manage_all_projects).
    if BusinessPermissionCutover.objects.filter(pk=1, mode="GRANULAR").exists():
        project_type = ContentType.objects.get_for_model(Project)
        for code, name in OUTPUT_PM_PERMISSIONS.items():
            # A transactional flush drops rows written by data migrations (iam.0014/0019 put
            # these on annotation.project); restore them before granting.
            Permission.objects.get_or_create(
                content_type=project_type, codename=code.split(".")[1], defaults={"name": name}
            )
            grant_operation(person, code, "self")
    # Explicitly non-trial: the model default is TRIAL, whose output scope only
    # admits "试标" rows. Trial-scope tests set TRIAL themselves.
    project = Project.objects.create(
        project_code="OUT-1",
        project_name="Output",
        customer=Customer.objects.create(customer_name="Output"),
        pm=person,
        status=ProjectStatus.OPERATING,
    )
    monkeypatch.setattr(
        domain,
        "business_authorization_summary",
        lambda actor: {
            "scopes": {
                c: domain.business_permission_scope(actor, c) for c in (domain.VIEW, domain.MANAGE)
            }
        },
    )
    locator = SimpleNamespace(kind="SHEETS", document_id="doc1", table_id="tab1", view_id="")
    monkeypatch.setattr(domain.integration, "resolve_project_output_source", lambda url: locator)
    monkeypatch.setattr(
        domain.integration,
        "read_project_table_source",
        lambda locator, **kw: SimpleNamespace(
            headers=tuple(OUTPUT_COLUMNS),
            missing_columns=(),
            complete=True,
            errors=(),
        ),
    )

    def configure(version=0, **extra):
        return domain.save_output_source(
            actor,
            project.pk,
            dict(
                version=version,
                table_url="https://tenant.feishu.cn/sheets/doc1?sheet=tab1",
                **extra,
            ),
        )

    return SimpleNamespace(actor=actor, project=project, person=person, configure=configure)


@pytest.fixture
def sync_fixture(output_fixture, monkeypatch):
    from tests.output_person_type_fixtures import ensure_output_person_type_seeds

    ensure_output_person_type_seeds()
    f = output_fixture
    f.configure()
    config = models.ProjectOutputConfiguration.objects.get(project=f.project)

    def job():
        return models.ProjectOutputSyncJob.objects.create(
            project=f.project,
            actor=f.actor,
            trigger="MANUAL",
            source_version=config.version,
            logical_source_id=config.logical_source_id,
            frozen_source=output_sources._state(config),
            date_from=date(2026, 10, 1),
            date_to=date(2026, 10, 14),
        )

    def sync(rows, *, complete=True, headers=None, scope="SOURCE"):
        if headers is None:
            headers = tuple(OUTPUT_COLUMNS)
        snapshot = ProjectTableSnapshot(
            tuple(headers), tuple(rows), complete, scope, (), deletion_verified=True
        )
        monkeypatch.setattr(
            output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
        )
        j = job()
        services.execute_output_sync(j.pk)
        j.refresh_from_db()
        return j

    f.job = job
    f.sync = sync
    f.config = config
    f.row = lambda **extra: ProjectTableRow(
        "",
        {
            "项目名称": f.project.project_name,
            "工号": f.person.employee_no,
            "姓名": f.person.name,
            "人员类型": "内部",
            "日期": "2026-10-10",
            "工作类型": "标注",
            "出勤工时": "8",
            "产出量": "10",
            **extra,
        },
    )
    return f
