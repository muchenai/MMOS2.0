"""Every operation offered for granting must exist as a real Permission after migrate."""

import pytest
from django.contrib.auth.models import Permission

from modules.iam.permission_catalog import PERMISSION_CATALOG

pytestmark = pytest.mark.django_db


def test_every_offered_permission_code_has_a_permission_row():
    existing = {
        f"{app}.{codename}"
        for app, codename in Permission.objects.values_list("content_type__app_label", "codename")
    }

    missing = sorted(
        code
        for code, item in PERMISSION_CATALOG.items()
        if not item.deprecated and code not in existing
    )

    assert missing == []


def test_people_dashboard_permission_belongs_to_person():
    permission = Permission.objects.get(
        content_type__app_label="hr", codename="view_people_dashboard"
    )

    assert permission.content_type.model == "person"
    assert permission.name == "查看人事看板"
