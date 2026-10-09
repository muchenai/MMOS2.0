"""Capability projections reuse one fresh evaluation, never a session cache."""

from datetime import timedelta
from time import perf_counter

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.services import capabilities
from modules.iam.services import audit_permission_scope

pytestmark = pytest.mark.django_db


def measured(actor):
    started = perf_counter()
    with CaptureQueriesContext(connection) as queries:
        result = capabilities(actor)
    print(f"Capability evaluation: {len(queries)} queries, {perf_counter() - started:.3f}s")
    return result, len(queries)


def test_granular_capability_budget_and_next_call_revocation(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="capability-budget")
    view = grant_operation(person, "annotation.view_project", "all")
    result, count = measured(actor)
    assert result["can_view_projects"]
    assert result["operations"]["annotation.view_project"]
    assert count <= 35
    view.is_active = False
    view.save(update_fields=["is_active"])
    revoked, count = measured(actor)
    assert not revoked["can_view_projects"]
    assert not revoked["operations"]["annotation.view_project"]
    assert count <= 35


def test_capability_audit_union_denies_and_exact_time_boundary(settings, monkeypatch):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="capability-audit")
    boundary = timezone.now() + timedelta(minutes=1)
    grant_operation(person, "audit.view_auditevent", "self", valid_until=boundary)
    full = grant_operation(person, "audit.view_all_audit_events", "all", valid_until=boundary)
    deny = grant_operation(person, "audit.view_auditevent", "self", effect="deny")
    assert audit_permission_scope(actor) == "all_except_self"
    assert all(
        capabilities(actor)["operations"][code]
        for code in ("audit.view_auditevent", "audit.view_all_audit_events")
    )
    full.is_active = False
    full.save(update_fields=["is_active"])
    assert audit_permission_scope(actor) == "none"
    assert not capabilities(actor)["operations"]["audit.view_auditevent"]
    deny.is_active = False
    deny.save(update_fields=["is_active"])
    assert audit_permission_scope(actor) == "self"
    assert capabilities(actor)["operations"]["audit.view_auditevent"]
    monkeypatch.setattr(timezone, "now", lambda: boundary)
    assert audit_permission_scope(actor) == "none"
    assert not any(
        capabilities(actor)["operations"][code]
        for code in ("audit.view_auditevent", "audit.view_all_audit_events")
    )
