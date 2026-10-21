"""Explicit approval grants restricted to the runner-owned synthetic database."""

import json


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
