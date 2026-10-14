from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from tests.granular_helpers import create_ready_actor

from modules.annotation.models import Customer, Project
from modules.annotation.use_cases import output_sources as domain


@pytest.fixture
def output_fixture(db, monkeypatch, settings):
    actor, person = create_ready_actor(settings, suffix="output-pm")
    actor.user_permissions.add(
        Permission.objects.get(codename="change_project", content_type__app_label="annotation")
    )
    project = Project.objects.create(
        project_code="OUT-1",
        project_name="Output",
        customer=Customer.objects.create(customer_name="Output"),
        pm=person,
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
    monkeypatch.setattr(domain.integration, "resolve_project_table_source", lambda url: locator)
    monkeypatch.setattr(
        domain.integration,
        "read_project_table_source",
        lambda locator, **kw: SimpleNamespace(
            headers=("工号", "日期", "姓名", "产出量"),
            missing_columns=("有效产出量",),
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
