import json
from io import StringIO

import pytest
from django.core.management import call_command, get_commands
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from modules.annotation.models import (
    ProjectMember,
    ProjectTrial,
    TrialRecommendationRequest,
    TrialResourceCandidate,
    TrialSecondmentRequest,
)


@pytest.mark.django_db(transaction=True)
def test_legacy_preflight_reports_only_source_facts_in_read_only_snapshot(output_fixture):
    f = output_fixture
    trial = ProjectTrial.objects.create(project=f.project, status="IN_PROGRESS")
    member = ProjectMember.objects.create(
        project=f.project,
        member_type="INTERNAL",
        person=f.person,
        joined_at=timezone.now(),
        status="ACTIVE",
        name_snapshot="PRIVATE SNAPSHOT",
    )
    rec = TrialRecommendationRequest.objects.create(
        trial=trial,
        requested_by=f.actor,
        pool="IDLE",
        status="SUCCEEDED",
        idempotency_key="rec",
    )
    candidate = TrialResourceCandidate.objects.create(
        recommendation_request=rec,
        person=f.person,
        source_pool="IDLE",
    )
    loan = TrialSecondmentRequest.objects.create(
        candidate=candidate,
        trial=trial,
        person=f.person,
        requested_by=f.actor,
        status="PENDING",
        idempotency_key="loan",
    )
    assert "preview_personnel_scheduling" in get_commands()
    report = StringIO()
    with CaptureQueriesContext(connection) as trace:
        call_command("preview_personnel_scheduling", stdout=report)
    rows = [json.loads(line) for line in report.getvalue().splitlines()]
    records = {(r["source"], r["id"]): r for r in rows if "id" in r}
    assert records[("annotation.ProjectMember", member.pk)]["classification"] == "MEMBERSHIP_FACT"
    assert records[("annotation.TrialRecommendationRequest", rec.pk)]["pool"] == "IDLE"
    assert records[("annotation.TrialSecondmentRequest", loan.pk)]["status"] == "PENDING"
    assert "PRIVATE SNAPSHOT" not in report.getvalue()
    assert rows[-1]["record_count"] == len(records)
    sql = [entry["sql"].upper() for entry in trace.captured_queries]
    assert any("REPEATABLE READ" in stmt and "READ ONLY" in stmt for stmt in sql)
    assert not any(stmt.startswith(("UPDATE ", "INSERT ", "DELETE ")) for stmt in sql)
