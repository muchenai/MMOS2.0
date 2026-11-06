"""Quoting can be delegated independently of project initiation in granular mode."""

import pytest
from django.core.exceptions import PermissionDenied
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from tests.test_quotations import setup_quote

from modules.annotation import services
from modules.annotation.models import ProjectQuote
from modules.annotation.use_cases.pmo_initiation import pmo_initiation_allowed
from modules.annotation.use_cases.quotation_queries import rev7_quote_manager
from modules.hr.models import EmploymentAssignment
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def quoting(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    _, _, project, _, payload = setup_quote()
    project.flow_revision = 7
    project.save(update_fields=["flow_revision"])
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="dedicated-quoter")
    attach_company_fixture(person)
    for code in ("view_project", "view_quotation", "change_quotation"):
        grant_operation(person, "annotation." + code)
    return actor, person, project, payload


def test_dedicated_quoter_can_quote_without_initiation_permissions(quoting):
    actor, person, project, payload = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    assert not pmo_initiation_allowed(actor)
    assert rev7_quote_manager(actor)
    assert services.quotation_context(actor, project.pk)["capabilities"]["can_create"]
    result = services.quotation_create(actor, {**payload, "submit": False})
    assert result["status"] == "DRAFT"
    assert ProjectQuote.objects.filter(project=project).count() == 1


def test_old_initiation_qualification_no_longer_grants_quotation(quoting):
    actor, person, project, payload = quoting
    for code in (
        "direct_create_project",
        "assign_application_pm",
        "view_application",
        "edit_application",
    ):
        grant_operation(person, "annotation." + code)
    assert pmo_initiation_allowed(actor)
    assert not rev7_quote_manager(actor)
    assert not services.quotation_context(actor, project.pk)["capabilities"]["can_create"]
    with pytest.raises(PermissionDenied):
        services.quotation_create(actor, payload)
    assert not ProjectQuote.objects.filter(project=project).exists()


@pytest.mark.parametrize("revoke", ["deny", "assignment", "account"])
def test_quotation_operator_rechecks_live_eligibility(quoting, revoke):
    actor, person, project, payload = quoting
    grant_operation(person, "annotation.perform_project_quotation")
    assert rev7_quote_manager(actor)
    if revoke == "deny":
        grant_operation(person, "annotation.perform_project_quotation", effect="deny")
    elif revoke == "assignment":
        EmploymentAssignment.objects.filter(person=person).delete()
    else:
        User.objects.filter(pk=actor.pk).update(is_active=False)
    assert not rev7_quote_manager(actor)
    with pytest.raises(PermissionDenied):
        services.quotation_create(actor, payload)
    assert not ProjectQuote.objects.filter(project=project).exists()
