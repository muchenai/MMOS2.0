"""Detail reads must share authorization without retaining it after the call."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as granular_projects
from tests.test_quotations import setup_quote

from granular_helpers import grant_operation
from modules.annotation.services import project_detail
from modules.annotation.use_cases.access import project_result
from modules.iam.models import User

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx


def test_project_detail_has_bounded_permission_queries(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    _, pm, project, _, _ = setup_quote()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    expected = project_result(actor, project)
    with CaptureQueriesContext(connection) as queries:
        result = project_detail(actor, project.pk)
    assert result == expected
    assert result["can_view_history"] is True
    assert len(queries) <= 60


def test_project_detail_rechecks_granular_grants_between_calls(ctx):
    view = grant_operation(ctx.person, "annotation.view_project", "self")
    edit = grant_operation(ctx.person, "annotation.edit_project_basics", "self")
    assert project_detail(ctx.actor, ctx.project.pk)["can_edit_basics"] is True
    edit.delete()
    assert project_detail(ctx.actor, ctx.project.pk)["can_edit_basics"] is False
    view.delete()
    with pytest.raises(PermissionDenied):
        project_detail(ctx.actor, ctx.project.pk)
