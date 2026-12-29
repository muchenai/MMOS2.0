"""Bridge authorized HR training facts to payroll's single payable."""

from django.db import DatabaseError, transaction
from django.db.models.fields.json import KeyTextTransform
from ninja.errors import HttpError

from modules.iam import services as iam
from modules.payroll import services as payroll

from ..models import PendingOnboarding
from .onboarding_access import has_global_onboarding_case_scope, permits_onboarding_action


def subsidy_fact(details):
    training = details.get("local_training", {})
    second = training.get("day_2")
    latest = second or training.get("day_1", {})
    if latest.get("outcome") == "eliminated":
        basis = (
            "project_elimination"
            if latest.get("flow") == "project_v1"
            else (
                "corrected"
                if latest.get("subsidy_correction_reason")
                else (
                    "day_three"
                    if latest.get("training_day") == 3
                    else ("day_two" if second else "day_one")
                )
            )
        )
        return basis, latest
    return None


def confirmed_exit_subsidy(case, details):
    second = details.get("local_training", {}).get("day_2", {})
    result = case.details.get("local_exit", {})
    if (
        second.get("onboarding_id") == case.pk
        and second.get("outcome") == "passed"
        and case.status == "TERMINATED"
        and result.get("state") == "terminated"
        and result.get("subsidy_amount") == 160
        and not case.details.get("training_terminated_at")
    ):
        return "confirmed_exit", result
    return None


def publish_subsidy(actor, candidate_id, fact):
    basis, evidence = fact
    days = (
        2
        if basis == "confirmed_exit"
        else payroll.parse_training_subsidy_days(
            evidence.get("subsidy_days"),
            maximum=evidence.get("locked_days", 2),
            decimal_places=8 if basis == "project_elimination" else 1,
        )
    )
    if days is None:
        raise HttpError(409, "请先按实际培训天数核对补贴依据")
    try:
        with transaction.atomic():
            applied = payroll.record_training_subsidy(
                candidate_id,
                basis=basis,
                days=days,
                actor_id=actor.pk,
                reason=evidence.get("subsidy_correction_reason", ""),
                maximum=evidence.get("locked_days", 2),
            )
    except DatabaseError:
        evidence["subsidy_generation"] = "failed"
    else:
        if applied:
            evidence.pop("subsidy_generation", None)
        else:
            evidence["subsidy_generation"] = "downstream_locked"


def can_view_amount(actor):
    return permits_onboarding_action(actor, "hr.view_training_subsidy_amount")


def redact_exit(actor, result, *, show_amount=None):
    allowed = can_view_amount(actor) if show_amount is None else show_amount
    return {
        "state": result["state"],
        "account_cleanup": result["account_cleanup"],
        "requested_at": result["requested_at"],
        "subsidy_amount": result.get("subsidy_amount") if allowed else None,
    }


def subsidy_projections(actor, candidates):
    """Candidates must already be authorized by the owning view."""
    cases = {}
    facts = {}
    for candidate_id, details in candidates.items():
        fact = subsidy_fact(details)
        if fact:
            facts[candidate_id] = fact
        else:
            second = details.get("local_training", {}).get("day_2", {})
            review = second.get("subsidy_review")
            if second.get("outcome") == "passed" and review:
                facts[candidate_id] = review["basis"], {**review, "review_required": True}
                continue
            case_id = second.get("onboarding_id")
            if type(case_id) is int:
                cases[case_id] = candidate_id
    if cases:
        for case in PendingOnboarding.objects.filter(pk__in=cases).annotate(
            candidate_key=KeyTextTransform("local_training_candidate_id", "details"),
        ):
            candidate_id = cases[case.pk]
            if case.candidate_key == str(candidate_id):
                fact = confirmed_exit_subsidy(case, candidates[candidate_id])
                if fact:
                    facts[candidate_id] = fact
    if not facts:
        return {}
    show_amount = can_view_amount(actor)
    records = payroll.read_training_subsidies(facts, include_amount=show_amount)
    actor_ids = {
        rev["actor_id"]
        for rec in records.values()
        if rec
        for rev in (rec.get("revisions") or [])
        if isinstance(rev.get("actor_id"), int)
    }
    actor_names = iam.user_display_names(actor_ids) if actor_ids else {}
    may_retry = permits_onboarding_action(actor, "hr.change_candidate")
    may_correct = permits_onboarding_action(actor, "hr.correct_candidate_training")
    projections = {}
    for candidate_id, (basis, evidence) in facts.items():
        record = records.get(candidate_id)
        days = (
            payroll.parse_training_subsidy_days(
                evidence.get("subsidy_days"),
                maximum=evidence.get("locked_days", 2),
                decimal_places=8 if basis == "project_elimination" else 1,
            )
            if basis != "confirmed_exit"
            else 2
        )
        error = evidence.get("subsidy_generation")
        if evidence.get("review_required"):
            status = "review_required"
        elif days is None:
            status = "missing_days"
        elif error in {"failed", "downstream_locked"}:
            status = error
        elif record and record["basis"] == basis:
            status = "generated"
        else:
            status = "not_generated"
        projections[candidate_id] = {
            "state": status,
            "basis": basis,
            "updated_at": record["updated_at"]
            if record and status in {"generated", "review_required"}
            else None,
            "can_retry": status in {"failed", "not_generated"}
            and (
                has_global_onboarding_case_scope(actor)
                and permits_onboarding_action(actor, "hr.change_pendingonboarding")
                and permits_onboarding_action(actor, "hr.view_pendingonboarding")
                if basis == "confirmed_exit"
                else may_retry and (basis != "corrected" or may_correct)
            ),
            "money": {
                "days": format(record["days"].normalize(), "f")
                if basis == "project_elimination"
                else format(record["days"], ".1f"),
                "unit_rate": 80,
                "amount": record["amount"],
                "history": [
                    {
                        **rev,
                        "actor_name": actor_names.get(rev.get("actor_id"), ""),
                    }
                    for rev in (record["revisions"] or [])
                ],
            }
            if show_amount and record
            else None,
        }
    return projections
