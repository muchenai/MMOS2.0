import hashlib
import json
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.services import (
    business_permissions_enabled,
    project_direct_eligibility,
)
from modules.organization.services import lock_structure_mutation

from ..flow_revision import new_flow_revision, ordinary_review_required
from ..models import (
    Customer,
    Project,
    ProjectCodeSequence,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectQuoteEvent,
    ProjectRequirement,
    ProjectStatusHistory,
    ProjectTrial,
)
from ..project_roles import MULTI_ROLES, role_ids, write_assignments
from ..project_status import ProjectStatus
from ..schemas import ProjectCreate, RequirementInput
from .access import check_dates, check_url, project_result, project_snapshot, require_pmo
from .application_people import role_snapshots
from .feishu_project_master_sync import schedule_project_feishu_master_sync
from .project_names import project_name_write, validate_project_name


def valid_pm(person_id, *, lock=True, no_key=False):
    person = get_object_or_404(
        (Person.objects.select_for_update(no_key=no_key) if lock else Person.objects), pk=person_id
    )
    if person.status != "ACTIVE" or person.person_type != "INTERNAL" or not person.employee_no:
        raise HttpError(422, "PM 须为有效且有员工编号的内部人员")
    return person


def next_code(prefix):
    day = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    # get_or_create uses a unique constraint/savepoint for concurrent first use.
    sequence, _ = ProjectCodeSequence.objects.get_or_create(prefix=prefix, business_date=day)
    sequence = ProjectCodeSequence.objects.select_for_update().get(pk=sequence.pk)
    # Old/imported codes may predate the counter. Advance the locked counter past
    # occupied numbers; never derive the sequence via max(project_code) + 1.
    while True:
        sequence.value += 1
        code = f"{prefix}{day:%Y%m%d}{sequence.value:04d}"
        if not Project.objects.filter(project_code=code).exists():
            break
    sequence.save(update_fields=["value"])
    return code


def create_project_from_application(actor, application, *, trial_started_at, direct=False):
    """Create the project represented by a locked, approved application."""
    if application.project_type != "ORDINARY":
        raise HttpError(409, "子项目须使用专用立项流程")
    from .applications import application_operation, application_review_allowed

    if direct and ordinary_review_required(application):
        raise PermissionDenied
    if direct:
        if (
            not application_operation(actor, application, "direct_create_project")
            or application.actor_id != actor.pk
            or not project_direct_eligibility(actor)
        ):
            raise PermissionDenied
    elif not application_review_allowed(actor, application, "approve_application"):
        raise PermissionDenied
    if application.project_id:
        raise HttpError(409, "申请已经创建项目")
    if application.status != "SUBMITTED":
        raise HttpError(409, "只有已提交申请可以审核通过")
    requirement = ProjectRequirement.objects.select_for_update().get(pk=application.requirement_id)
    if requirement.is_legacy or requirement.status != "CLAIMING":
        raise HttpError(409, "需求已不在可审核状态")
    snapshot = application.snapshot
    role_snapshots(snapshot, existing=snapshot)
    customer = get_object_or_404(
        Customer.objects.select_for_update(),
        pk=snapshot.get("customer_id", requirement.customer_id),
    )
    from .company_history import require_current_customer

    require_current_customer(customer.pk)
    if not customer.project_prefix:
        raise HttpError(409, "客户须已配置项目编号前缀")
    return materialize_application(actor, application, customer, trial_started_at, direct=direct)


def materialize_application(actor, application, customer, at, *, direct):
    """Write a fully authorized, locked effective application exactly once."""
    snapshot = application.snapshot
    requirement = application.requirement or application.source_requirement
    pm = valid_pm(application.responsible_pm_id)
    unified = bool(application.initiation_source)
    trial = snapshot["requires_trial"] if unified else True
    timing = snapshot["quotation_timing"] if unified else ""
    status = (
        ProjectStatus.TRIAL
        if trial
        else ProjectStatus.WAITING_START
        if application.quotation or timing == "DEFERRED_BEFORE_ACCEPTANCE"
        else ProjectStatus.WAITING_QUOTE
    )
    name = validate_project_name(snapshot.get("project_name", snapshot.get("name", "")))
    with project_name_write():
        project = Project.objects.create(
            project_name=name,
            flow_revision=application.flow_revision,
            purpose=snapshot.get("purpose") or "",
            requirement=requirement,
            customer=customer,
            pm=pm,
            project_code=next_code(customer.project_prefix),
            status=status,
            project_type=application.project_type,
            parent_id=application.parent_id,
            requires_trial=trial if unified else None,
            quotation_timing=timing,
            execution_plan=snapshot.get("execution_plan") or "",
            is_legacy=False,
            commercial_workflow_version=2,
            business_type=snapshot.get("task_type")
            or (requirement.business_type if requirement else ""),
            confidentiality_level=snapshot.get("security_level") or "",
            risk_level=snapshot.get("risk_level") or None,
            started_on=snapshot.get("start_date"),
            terminal=snapshot.get("terminal") or "",
            project_tag=snapshot.get("project_tag") or "",
            deputy_pm_id=snapshot.get("deputy_pm_id"),
            mentor_pm_id=snapshot.get("mentor_pm_id"),
        )
    from ..services import ensure_project_signing

    ensure_project_signing(project)
    from .customer_contacts import initialize_project_customer_information

    initialize_project_customer_information(actor, project, application)
    write_assignments(
        project,
        {f"{role}_ids": role_ids(snapshot, role) for role in MULTI_ROLES},
        actor,
        retained=snapshot,
    )
    application.project = project
    application.status = "APPROVED"
    application.version += 1
    application.save(update_fields=["project", "status", "version", "updated_at"])
    if application.requirement_id:
        requirement.status = "CLAIMED"
        requirement.version += 1
        requirement.save(update_fields=["status", "version", "updated_at"])
        record_business_operation(
            actor=actor,
            action="requirement.claim_completed",
            object_type="requirement",
            object_id=requirement.pk,
            before={"status": "CLAIMING", "version": requirement.version - 1},
            after={
                "status": "CLAIMED",
                "version": requirement.version,
                "application_id": application.pk,
                "project_id": project.pk,
            },
        )
    ProjectStatusHistory.objects.create(
        project=project,
        to_status=status,
        changed_by_id=actor.pk,
        reason=("PMO直接立项" if direct else "PMO审核通过") + ("并进入试标" if trial else ""),
    )
    if trial:
        from .trial_output import ensure_trial_output_work

        ensure_trial_output_work(
            ProjectTrial.objects.create(
                project=project,
                status="IN_PROGRESS",
                started_at=at,
            )
        )
    else:
        from ..services import sync_project_quotation_work
        from .project_startup import evaluate_project_startup
        from .quotation_queries import source_for_project

        if application.quotation:
            quote = ProjectQuote.objects.create(
                project=project,
                source_application=application,
                source="SUBPROJECT" if application.parent_id else "INITIATION",
                status="SUCCEEDED",
                round=1,
                is_legacy=False,
                created_by=actor,
                submitted_by=actor,
                updated_by=actor,
                submitted_at=at,
                project_plan=project.execution_plan,
                details={"source": source_for_project(project)},
                **application.quotation,
            )
            application.details["confirmed_quote_id"] = quote.pk
            ProjectQuoteEvent.objects.create(
                quote=quote,
                actor=actor,
                action="INITIATION",
                after={"source_application_id": application.pk, **application.quotation},
            )
        sync_project_quotation_work(project)
        if status == ProjectStatus.WAITING_START:
            evaluate_project_startup(project.pk)
    record_business_operation(
        actor=actor,
        action="project.created_from_application",
        object_type="project",
        object_id=project.pk,
        after=project_snapshot(project),
    )
    schedule_project_feishu_master_sync(project.pk)
    return project


@transaction.atomic
def create_project(actor, data):
    lock_structure_mutation()
    if business_permissions_enabled():
        raise HttpError(409, "请使用承接申请及直接立项入口")
    require_pmo(actor)
    basis = project_direct_eligibility(actor)
    if not basis:
        raise PermissionDenied
    data = validated(ProjectCreate, data)
    check_dates(data["started_on"], data["ended_on"])
    check_url(data["management_document_url"])
    canonical = json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    lock_key = int.from_bytes(
        hashlib.sha256(f"project-create:{actor.pk}:{data['idempotency_key']}".encode()).digest()[
            :8
        ],
        signed=True,
    )
    # Transaction advisory lock covers the absent idempotency-row race on PostgreSQL.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
    # Read the requirement before honoring an idempotent replay.  Otherwise a
    # previously successful legacy request could return 200 for a different
    # requirement payload without checking the staged intake boundary.
    requirement = get_object_or_404(ProjectRequirement, pk=data["requirement_id"])
    previous = ProjectInitiationRequest.objects.filter(
        actor=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if previous:
        # Recheck under the row lock so a concurrent claim/submit cannot race
        # an idempotent replay and make the old endpoint appear successful.
        requirement = ProjectRequirement.objects.select_for_update().get(pk=requirement.pk)
        if requirement.is_legacy or requirement.status != "ACTIVE":
            raise HttpError(409, "需求必须通过承接和审核流程")
        if previous.request_hash != fingerprint:
            raise HttpError(409, "幂等键已用于不同申请")
        return project_result(actor, previous.project)
    if new_flow_revision() >= 7 or requirement.is_legacy or requirement.status != "ACTIVE":
        raise HttpError(409, "需求必须通过承接和审核流程")
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=requirement.customer_id)
    requirement = ProjectRequirement.objects.select_for_update().get(pk=requirement.pk)
    from .requirement_lifecycle import deadline_reached

    if deadline_reached(requirement):
        raise HttpError(409, "需求截止时间已到，不可发起新的立项")
    if (
        requirement.customer_id != customer.pk
        or requirement.is_legacy
        or requirement.status != "ACTIVE"
    ):
        raise HttpError(409, "需求已变更或不可用，请刷新后重试")
    from .company_history import require_current_customer

    require_current_customer(customer.pk)
    if not customer.project_prefix:
        raise HttpError(409, "客户须已配置项目编号前缀")
    pm = valid_pm(data["pm_id"])
    parent = None
    if data["parent_id"]:
        parent = get_object_or_404(Project.objects.select_for_update(), pk=data["parent_id"])
        if parent.is_legacy or parent.status in {
            ProjectStatus.VOIDED,
            ProjectStatus.CANCELLED,
            ProjectStatus.CLOSED,
            ProjectStatus.ENDED,
        }:
            raise HttpError(409, "父项目无效")
        if parent.parent_id:
            raise HttpError(422, "项目仅允许两级父子关系")
    payload = {
        k: v
        for k, v in data.items()
        if k not in {"idempotency_key", "requirement_id", "pm_id", "parent_id"}
    }
    payload["project_name"] = validate_project_name(payload["project_name"])
    with project_name_write():
        project = Project.objects.create(
            **payload,
            requirement=requirement,
            customer=customer,
            pm=pm,
            parent=parent,
            project_code=next_code(customer.project_prefix),
            status=ProjectStatus.TRIAL,
            is_legacy=False,
            commercial_workflow_version=2,
            business_type=requirement.business_type,
            confidentiality_level=requirement.confidentiality_level,
        )
    from ..services import ensure_project_signing

    ensure_project_signing(project)
    request_snapshot = json.loads(canonical)
    request_snapshot.pop("idempotency_key")
    request_snapshot["requirement"] = {
        key: getattr(requirement, key)
        for key in (*RequirementInput.model_fields, "id", "version", "status")
    }
    request_snapshot = json.loads(json.dumps(request_snapshot, cls=DjangoJSONEncoder))
    ProjectInitiationRequest.objects.create(
        project=project,
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=fingerprint,
        details={
            "initiation": {
                "method": "DIRECT",
                "actor_id": actor.pk,
                "basis": basis,
                "snapshot": request_snapshot,
                "at": timezone.now().isoformat(),
            }
        },
        snapshot=request_snapshot,
        status="CREATED",
    )
    ProjectStatusHistory.objects.create(
        project=project,
        to_status=ProjectStatus.TRIAL,
        changed_by_id=actor.pk,
        reason="直接创建项目",
    )
    ProjectTrial.objects.create(
        project=project,
        status="IN_PROGRESS",
        started_at=timezone.now(),
    )
    record_business_operation(
        actor=actor,
        action="project.created",
        object_type="project",
        object_id=project.pk,
        after=project_snapshot(project),
    )
    schedule_project_feishu_master_sync(project.pk)
    return project_result(actor, project)
