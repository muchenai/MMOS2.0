"""Cash actor labels resolve explicit identities without rewriting historical facts."""

import pytest
from tests.test_cash_journal import legacy

from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalRevision
from modules.hr.models import Person
from modules.iam.models import LoginGrant, User, UserPersonLink

pytestmark = pytest.mark.django_db


def test_cash_list_and_detail_resolve_linked_person_and_preserve_saved_snapshot():
    actor = User.objects.create_superuser(username="feishu_technical")
    person = Person.objects.create(employee_no="CASH-NAME", name="真实姓名")
    UserPersonLink.objects.create(user=actor, person=person, created_by=actor)
    row = legacy(actor)
    snapshot = dict(
        recorded_actor=actor.pk,
        recorded_actor_name=actor.username,
        allocations=[],
        income="0.00",
        expense="100.00",
    )
    revision = CashJournalRevision.objects.create(
        entry=row, version=1, actor=actor, action="created", snapshot=snapshot
    )
    assert services.cash_entries(actor)["items"][0]["recorded_actor_name"] == "真实姓名"
    detail = services.cash_entry(actor, row.pk)
    assert detail["recorded_actor_name"] == "真实姓名"
    assert detail["history"][0]["snapshot"]["recorded_actor_name"] == "真实姓名"
    revision.refresh_from_db()
    assert revision.snapshot == snapshot


@pytest.mark.parametrize("name,expected", [("授权姓名", "授权姓名"), ("", "姓名未维护")])
def test_cash_names_use_login_grant_and_never_technical_username(name, expected):
    actor = User.objects.create_superuser(username="feishu_hidden")
    if name:
        LoginGrant.objects.create(
            user=actor, tenant_key="test", employee_no="GRANT1", display_name=name
        )
    row = legacy(actor)
    assert services.cash_entry(actor, row.pk)["recorded_actor_name"] == expected


def test_cash_real_names_remain_hidden_when_actor_field_is_denied(settings):
    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    owner = User.objects.create_superuser(username="feishu_owner", first_name="真实操作人")
    row = legacy(owner)
    activate_granular_permissions()
    viewer, person = create_ready_actor(settings, suffix="cash-name-denied")
    grant_finance(person, "cash")
    grant_operation(person, "annotation.view_cash_journal")
    grant_operation(person, "iam.fin_cash_recorded_actor_view", effect="deny")
    assert services.cash_entries(viewer)["items"][0]["recorded_actor_name"] is None
    assert services.cash_entry(viewer, row.pk)["recorded_actor_name"] is None
