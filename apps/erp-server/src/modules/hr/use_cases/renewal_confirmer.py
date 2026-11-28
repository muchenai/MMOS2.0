from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.approval import services as approval
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.iam.models import UserPersonLink

from ..models import Person
from .renewal_policy import lock_renewal_updates, record_person_id, record_version
from .renewal_signing import _managed


@transaction.atomic
def assign_renewal_confirmer(
    actor, renewal_id, *, person_id, expected_round, expected_version, reason
):
    lock_renewal_updates()
    record = _managed(actor, renewal_id, expected_round, expected_version)
    if (
        record.details.get("stage") != "待PM确认"
        or record.details.get("employee_decision") != "同意续签"
    ):
        raise HttpError(409, "当前阶段不能指定确认人")
    person = Person.objects.get(pk=record_person_id(record.details))
    target = (
        Person.objects.filter(pk=person_id, status="ACTIVE", person_type="INTERNAL")
        .exclude(employment_status__in=["LEFT", "LEAVING"])
        .first()
    )
    if target is None or target.pk == person.pk:
        raise HttpError(422, "请选择有效的独立确认人")
    links = list(
        UserPersonLink.objects.select_related("user").filter(
            person=target, user__is_active=True, user__is_integration_principal=False
        )[:2]
    )
    if len(links) != 1 or iam.active_person_id(links[0].user) != target.pk:
        raise HttpError(422, "确认人没有有效的业务账号")
    from .contract_renewals import _visible_people

    if not _visible_people(actor).filter(pk=target.pk).exists():
        raise HttpError(404, "确认人不在当前可读取范围")
    record.details = {
        **record.details,
        "assigned_confirmer": {
            "person_id": target.pk,
            "round_no": expected_round,
            "manager_id_at_assignment": person.manager_id,
            "actor_id": actor.pk,
            "assigned_at": timezone.now().isoformat(),
            "reason": reason.strip(),
        },
        "record_version": record_version(record.details) + 1,
        "assignee_name": target.name,
        "assignee_kind": "PM",
    }
    record.save(update_fields=["details", "updated_at"])
    snapshot = {
        "person_id": person.pk,
        "person_name": person.name,
        "employee_no": person.employee_no,
        "manager_person_id": target.pk,
        "manager_name": target.name,
        "renewal_version": record_version(record.details),
    }
    task = approval.current_business_task(
        approval_type="HR_CONTRACT_RENEWAL", object_id=record.pk, lock=True
    )
    if task and task.status == "PENDING" and task.round == expected_round:
        approval.reassign_business_task(
            approval_type="HR_CONTRACT_RENEWAL", object_id=record.pk, snapshot=snapshot
        )
    else:
        approval.open_business_task(
            approval_type="HR_CONTRACT_RENEWAL",
            object_type="contract_renewal",
            object_id=record.pk,
            initiator_id=record.details.get("employee_decided_by") or actor.pk,
            round=expected_round,
            snapshot=snapshot,
        )
    record_business_operation(
        actor=actor,
        action="contract_renewal.confirmer_assigned",
        object_type="contract_renewal",
        object_id=record.pk,
        after={"pm_person_id": target.pk, "round_no": expected_round, "stage": "待PM确认"},
        reason=reason.strip(),
    )
    from .renewal_notifications import schedule_renewal_event

    schedule_renewal_event(record, "employee_agreed")
    return {"queued": True}
