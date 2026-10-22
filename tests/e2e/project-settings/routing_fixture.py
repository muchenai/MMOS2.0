"""Explicit approval grants restricted to the runner-owned synthetic database."""

import json
import os


def seed(fixtures):
    from django.conf import settings
    from django.contrib.auth.models import Permission
    from modules.iam.models import PermissionScope
    from subproject_fixture import validate_fixture

    validate_fixture(settings.DATABASES["default"]["NAME"], fixtures)
    output = json.loads(fixtures.read_text(encoding="utf-8"))
    grants = {
        "routing_config": [("approval.configure_project_approval", "all")],
        "routing_reassign": [("approval.reassign_project_approval", "all")],
        "routing_reviewer": [
            (f"annotation.{operation}_application", "assigned")
            for operation in ("view", "approve", "return")
        ],
        "routing_replacement": [
            (f"annotation.{operation}_application", "assigned")
            for operation in ("view", "approve", "return")
        ],
    }
    for role, operations in grants.items():
        for code, scope in operations:
            app, codename = code.split(".")
            PermissionScope.objects.create(
                permission=Permission.objects.get(content_type__app_label=app, codename=codename),
                person_id=output[role]["person_id"],
                scope=scope,
                effect="allow",
                reason="隔离路由验收明确逐项授权",
            )
    if os.environ.get("PROJECT_E2E_BROWSER_PARTITION") == "routing":
        # Genuine historical PM task: it predates quotation policy markers and
        # is frozen before this browser spec publishes the newer route.
        from modules.annotation.models import Project, ProjectInitiationRequest
        from modules.annotation.subproject_queries import inheritance
        from modules.approval import services as approval_services

        parent = Project.objects.get(pk=output["subproject_parents"]["own"]["id"])
        inherited = inheritance(parent)
        snapshot = {
            **inherited["snapshot"],
            "project_type": "SUBPROJECT",
            "project_name": "历史冻结路由子项目",
            "pm_id": output["subproject_pm"]["person_id"],
        }
        quotation = {
            "pricing_method": "计件",
            "unit_price": "0.125678",
            "currency": "CNY",
        }
        row = ProjectInitiationRequest.objects.create(
            actor_id=output["subproject_pm"]["user_id"],
            responsible_pm_id=output["subproject_pm"]["person_id"],
            project_type="SUBPROJECT",
            parent=parent,
            parent_version=parent.version,
            snapshot=snapshot,
            inheritance_snapshot=inherited,
            quotation=quotation,
            status="SUBMITTED",
            version=2,
            idempotency_key="historical-routing-child",
            details={
                "entry_source": "CREATE",
                "initiation_entry": "PM",
                "submissions": [
                    {
                        "round": 1,
                        "snapshot": snapshot,
                        "quotation": quotation,
                        "inheritance_snapshot": inherited,
                    }
                ],
            },
        )
        approval_services.open_project_task(
            application_id=row.pk,
            initiator_id=row.actor_id,
            round=1,
            snapshot={**snapshot, "quotation": quotation, "application_id": row.pk},
        )
        task = approval_services.current_project_task(row.pk)
        output["historical_routing_child"] = {
            "id": row.pk,
            "todo_id": task.pk,
            "version": row.version,
        }
        fixtures.write_text(json.dumps(output), encoding="utf-8")
