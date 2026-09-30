"""Contracts for the additive commercial foundation; no V2 workflow is activated."""

import os

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from modules.annotation.models import (
    Customer,
    Project,
    ProjectQuote,
    ProjectTrial,
    ProjectTrialResultRevision,
)
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db


def test_isolated_database():
    assert connection.settings_dict["NAME"] != os.getenv("POSTGRES_DB", "enterprise_erp")


def test_legacy_defaults_preserved_and_new_quote_requires_links():
    row = ProjectQuote.objects.create(details={"old": 1})
    assert row.status == "ACTIVE"
    assert row.is_legacy is True
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.create(is_legacy=False, status="DRAFT")


def test_ready_file_requires_structured_links():
    assert FileObject.objects.create().status == "ACTIVE"
    with pytest.raises(IntegrityError), transaction.atomic():
        FileObject.objects.create(status="READY")


def test_monthly_sequence_has_six_digit_limit():
    model = apps.get_model("annotation", "AcceptanceNumberSequence")
    model.objects.create(month_key="202609", value=999999)
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.create(month_key="202610", value=1000000)


def commercial_rows():
    actor = get_user_model().objects.create(username="foundation")
    customer = Customer.objects.create(customer_code="C1", customer_name="客户")
    project = Project.objects.create(project_code="P1", project_name="项目", customer=customer)
    trial = ProjectTrial.objects.create(project=project)
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
    )
    return actor, project, revision


def test_quote_round_active_uniqueness_and_positive_submitted_price():
    actor, project, revision = commercial_rows()
    data = dict(project=project, trial_result_revision=revision, created_by=actor, is_legacy=False)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.create(**data, status="DRAFT")
    quote = ProjectQuote.objects.create(**data, round=1, status="DRAFT")
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.create(**data, round=2, status="SUBMITTED", unit_price=1)
    quote.status = "RETURNED"
    quote.unit_price = 1
    quote.submitted_by = actor
    quote.submitted_at = timezone.now()
    quote.pricing_method = "计件"
    quote.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.create(**data, round=1, status="DRAFT")
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.create(**data, round=2, status="SUBMITTED", unit_price=0)


def test_v1_positive_and_v2_zero_amount_and_version_limit():
    actor, project, _revision = commercial_rows()
    model = apps.get_model("annotation", "AcceptanceBatch")
    data = dict(
        project=project,
        recorded_by=actor,
        sequence=1,
        title="阶段",
        delivery_scope="范围",
        amount=0,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.create(**data)
    model.objects.create(**data, workflow_version=2)
    data["sequence"] = 2
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.create(**data, workflow_version=3)


def test_quote_event_cannot_be_changed_or_deleted():
    actor, _project, _revision = commercial_rows()
    quote = ProjectQuote.objects.create()
    model = apps.get_model("annotation", "ProjectQuoteEvent")
    event = model.objects.create(quote=quote, actor=actor, action="CREATED")
    for operation in [
        lambda: event.save(),
        lambda: event.delete(),
        lambda: model.objects.filter(pk=event.pk).update(reason="changed"),
        lambda: model.objects.filter(pk=event.pk).delete(),
        lambda: model.objects.bulk_update([event], ["reason"]),
    ]:
        with pytest.raises(ValueError):
            operation()


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "UNKNOWN"},
        {"status": "WITHDRAWN", "unit_price": 1},
        {"currency": "USD"},
        {"unit_price": -1},
        {"status": "SUBMITTED", "unit_price": 1},
        {"status": "SUBMITTED", "unit_price": 1, "submitted_by": None},
    ],
)
def test_new_quote_cannot_bypass_structured_validity(changes):
    actor, project, revision = commercial_rows()
    data = dict(
        project=project,
        trial_result_revision=revision,
        created_by=actor,
        is_legacy=False,
        round=1,
        status="DRAFT",
    )
    data.update(changes)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.create(**data)


@pytest.mark.parametrize("status", ["RETURNED", "SUCCEEDED"])
def test_quote_supports_review_outcomes(status):
    actor, project, revision = commercial_rows()
    quote = ProjectQuote.objects.create(
        project=project,
        trial_result_revision=revision,
        created_by=actor,
        is_legacy=False,
        round=1,
        status=status,
        unit_price=1,
        pricing_method="计件",
        submitted_by=actor,
        submitted_at=timezone.now(),
    )
    assert quote.status == status
