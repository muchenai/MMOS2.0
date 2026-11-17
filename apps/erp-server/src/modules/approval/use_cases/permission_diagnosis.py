"""Approval-owned, read-only metadata for the restricted diagnosis service."""

from modules.iam.services import require_permission_diagnosis

from ..models import ApprovalTask, QuotationApprovalPolicyVersion
from .quotation_routing import quotation_task_review_allowed
from .routing import frozen_task_candidate, project_task_candidate


def project_permission_diagnosis(evaluator, subject, *, application_id, owner_person_id):
    """Return no candidate names, source lists, or submitted form snapshots.

    The caller has already selected an evaluator-visible application. The independent
    diagnosis guard also protects direct calls to this module's public service.
    """
    require_permission_diagnosis(evaluator)
    task = (
        ApprovalTask.objects.filter(
            instance__approval_type="PROJECT_INITIATION", instance__object_id=application_id
        )
        .select_related("instance", "routing_version", "quotation_policy_version")
        .order_by("-round")
        .first()
    )
    result = {
        "exists": task is not None,
        "pending": False,
        "round": None,
        "current_round": None,
        "object_matches": False,
        "frozen_candidate": None,
        "current_candidate": None,
        "assigned": False,
        "quotation_policy": False,
        "versions": [],
    }
    if task is None:
        return result
    result.update(
        pending=task.status == "PENDING",
        round=task.round,
        current_round=task.instance.current_round,
        object_matches=task.instance.object_type == "project_initiation_request",
        quotation_policy=bool(task.quotation_policy_version_id),
    )
    versions = result["versions"]
    versions.append({"kind": "approval_task", "id": task.pk, "version": task.round})
    versions.append(
        {
            "kind": "approval_instance",
            "id": task.instance_id,
            "version": task.instance.current_round,
        }
    )
    for relation, kind in (
        ("routing_version", "approval_policy"),
        ("quotation_policy_version", "quotation_policy"),
    ):
        version = getattr(task, relation)
        if version:
            versions.append({"kind": kind, "id": version.pk, "version": version.version})
    if task.routing_version_id or task.quotation_policy_version_id:
        assignment = task.assignments.filter(version=task.assignment_version).first()
        if assignment:
            versions.append(
                {"kind": "approval_assignment", "id": assignment.pk, "version": assignment.version}
            )
        result["frozen_candidate"] = bool(
            subject
            and assignment
            and any(row.get("user_id") == subject.pk for row in assignment.candidates)
        )
        result["current_candidate"] = bool(subject and frozen_task_candidate(subject, task))
        if subject:
            candidate = (
                quotation_task_review_allowed(subject, task, owner_person_id=owner_person_id)
                or quotation_task_review_allowed(
                    subject, task, owner_person_id=owner_person_id, decision="RETURN"
                )
                if task.quotation_policy_version_id
                else project_task_candidate(subject, task)
            )
            result["assigned"] = bool(task.status == "PENDING" and candidate)
    return result


def quotation_permission_diagnosis_versions(evaluator, *, policy_version_ids):
    require_permission_diagnosis(evaluator)
    return [
        {"kind": "quotation_policy", "id": row.pk, "version": row.version}
        for row in QuotationApprovalPolicyVersion.objects.filter(pk__in=policy_version_ids)
        .only("id", "version")
        .order_by("pk")
    ]
