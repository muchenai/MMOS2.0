"""Navigation capabilities match the independent cash-journal authorization."""

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from finance_test_helpers import grant_finance
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity

pytestmark = pytest.mark.django_db
VIEW = "annotation.view_cash_journal"
MANAGE = "annotation.manage_cash_journal"


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize(
    "codes,scope,read,write",
    [
        ((), "all", False, False),
        ((VIEW,), "all", True, False),
        ((MANAGE,), "all", False, False),
        ((VIEW, MANAGE), "all", True, True),
        (
            (
                "annotation.view_project",
                "annotation.view_settlement",
                "annotation.manage_settlement",
                "annotation.record_receipt",
            ),
            "all",
            False,
            False,
        ),
        ((VIEW, MANAGE), "self", False, False),
    ],
)
def test_general_cash_capabilities_match_real_permission(
    settings, client, mode, codes, scope, read, write
):
    activate_granular_permissions()
    BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
    actor, person = create_ready_actor(settings, suffix="cash-capability")
    if mode == "GRANULAR":
        grant_finance(person, "cash", "cash_overview")
        codes = tuple(c for c in codes if c != MANAGE) + (
            ("annotation.create_cash_entry", "annotation.allocate_cash_entry")
            if MANAGE in codes
            else ()
        )
    for code in codes:
        grant_operation(person, code, scope)
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.get("/api/v1/annotation-projects/capabilities")
    assert response.status_code == 200, response.content
    operations = response.json()["operations"]
    assert operations[VIEW] is read
    assert operations[MANAGE] is write
    operating = services.operating_capabilities(actor)
    assert operating["can_view_cash"] is read
    assert operating["can_manage_cash"] is write
    if read:
        assert services.cash_entries(actor)["total"] == 0
    else:
        with pytest.raises(PermissionDenied):
            services.cash_entries(actor)
    with pytest.raises(HttpError if write else PermissionDenied):
        services.cash_create_entry(actor, {})
