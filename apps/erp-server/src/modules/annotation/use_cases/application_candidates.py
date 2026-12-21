"""可承接需求与本人待完善申请的只读统一分页查询。"""

from django.db.models import CharField, F, Value

from ..models import ProjectInitiationRequest, ProjectRequirement
from .access import scoped_rows
from .applications import visible_applications
from .catalog import visible_available_requirements
from .project_read_authorization import ProjectReadAuthorization


def application_candidates(actor, *, search="", offset=0, limit=50):
    # Apply the existing permission scope before combining either source.
    authorization = ProjectReadAuthorization(actor)
    granular = authorization.granular
    permitted = authorization.has_permission
    drafts = (
        visible_applications(actor, search=search, stage="ACTIONABLE", authorization=authorization)
        if not granular or permitted(actor, "annotation.view_application")
        else ProjectInitiationRequest.objects.none()
    ).filter(project__isnull=True)
    if granular:
        drafts = scoped_rows(
            actor,
            drafts,
            "annotation.edit_application",
            "responsible_pm_id",
            authorization=authorization,
        )
    can_claim = bool(authorization.person_id)
    pool_visible = not granular or any(
        permitted(actor, "annotation." + op)
        for op in ("view_available_requirements", "view_all_requirements")
    )
    if granular:
        can_claim = (
            can_claim
            and pool_visible
            and permitted(
                actor, "annotation.claim_requirement", owner_person_id=authorization.person_id
            )
            and permitted(
                actor, "annotation.view_application", owner_person_id=authorization.person_id
            )
        )
    requirements = (
        visible_available_requirements(actor, search=search, authorization=authorization)
        if (pool_visible if granular else can_claim)
        else ProjectRequirement.objects.none()
    )
    requirement_keys = (
        requirements.order_by()
        .annotate(entry_id=F("id"), kind=Value("REQUIREMENT", output_field=CharField()))
        .values("entry_id", "kind", "updated_at")
    )
    draft_keys = (
        drafts.order_by()
        .annotate(entry_id=F("id"), kind=Value("APPLICATION", output_field=CharField()))
        .values("entry_id", "kind", "updated_at")
    )
    combined = requirement_keys.union(draft_keys, all=True).order_by(
        "-updated_at", "-entry_id", "kind"
    )
    count = combined.count()
    page = list(combined[offset : offset + limit])
    requirement_ids = [row["entry_id"] for row in page if row["kind"] == "REQUIREMENT"]
    draft_ids = [row["entry_id"] for row in page if row["kind"] == "APPLICATION"]
    requirement_map = {row.pk: row for row in requirements.filter(pk__in=requirement_ids)}
    draft_map = {
        row.pk: row
        for row in drafts.filter(pk__in=draft_ids).select_related(
            "requirement", "source_requirement"
        )
    }
    items = []
    for key in page:
        entry_id = key["entry_id"]
        if key["kind"] == "REQUIREMENT":
            requirement = requirement_map.get(entry_id)
            if requirement is None:
                continue
            item = {
                "project_type": "ORDINARY",
                "parent_id": None,
                "requirement_id": requirement.pk,
                "requirement_code": requirement.requirement_code,
                "application_id": None,
                "project_name": requirement.name,
                "customer_name": requirement.customer.customer_name,
                "pm_name": "",
                "task_type": requirement.business_type,
                "status": "AVAILABLE",
            }
        else:
            draft = draft_map.get(entry_id)
            if draft is None:
                continue
            snapshot = draft.snapshot
            item = {
                "project_type": draft.project_type,
                "parent_id": draft.parent_id,
                "requirement_id": draft.requirement_id or draft.source_requirement_id,
                "requirement_code": draft.requirement.requirement_code
                if draft.requirement_id
                else draft.source_requirement.requirement_code
                if draft.source_requirement_id
                else None,
                "application_id": draft.pk,
                "project_name": str(snapshot.get("project_name") or snapshot.get("name") or "—"),
                "customer_name": str(snapshot.get("customer_name") or "—"),
                "pm_name": str(snapshot.get("pm_name") or "—"),
                "task_type": str(snapshot.get("task_type") or snapshot.get("business_type") or ""),
                "status": draft.status,
            }
        items.append(
            {
                **item,
                "kind": key["kind"],
                "row_key": f"{key['kind']}:{entry_id}",
                "project_code": None,
                "updated_at": key["updated_at"],
            }
        )
    return {"count": count, "can_claim": can_claim, "items": items}
