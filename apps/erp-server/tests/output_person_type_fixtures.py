"""Restore migration-owned data for registry consumers after TransactionTestCase flush."""

from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.db import connection


def ensure_output_person_type_seeds():
    from django.contrib.auth.models import Permission

    from modules.annotation.models import OutputPersonTypeRegistry

    editor = SimpleNamespace(connection=connection)
    if not OutputPersonTypeRegistry.objects.exists():
        migration = import_module("modules.annotation.migrations.0106_output_person_types")
        migration.seed_registry(apps, editor)
    if not Permission.objects.filter(
        content_type__app_label="annotation", codename="view_project_output"
    ).exists():
        import_module("modules.iam.migrations.0019_register_output_permissions").register(
            apps, editor
        )
