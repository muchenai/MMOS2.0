"""Settlement permission registration stays idempotent and grants nothing."""

from importlib import import_module

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db
def test_registration_is_idempotent_invalidates_previews_and_does_not_grant():
    from django.contrib.auth.models import Permission

    from modules.iam.models import AuthorizationBinding, AuthorizationRevision, PermissionScope

    module_name = "modules.iam.migrations.0011_register_settlement_permissions"
    from importlib import util

    assert util.find_spec(module_name) is not None, "Missing append-only settlement registration"
    executor = MigrationExecutor(connection)
    apps = executor.loader.project_state(executor.loader.graph.leaf_nodes()).apps
    old_ids = dict(Permission.objects.values_list("pk", "codename"))
    before = AuthorizationRevision.objects.get_or_create(pk=1)[0].version
    with connection.schema_editor(atomic=False) as editor:
        register = import_module(module_name).register_permissions
        register(apps, editor)
        register(apps, editor)
    assert dict(Permission.objects.values_list("pk", "codename")) == old_ids
    assert AuthorizationRevision.objects.get(pk=1).version == before + 2
    assert AuthorizationBinding.objects.count() == PermissionScope.objects.count() == 0
