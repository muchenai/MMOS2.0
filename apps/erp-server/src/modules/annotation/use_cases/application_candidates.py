"""可承接需求与本人待完善申请的只读统一分页查询。"""

from django.db.models import CharField, F, Value

from modules.iam.services import active_person_id

from ..models import ProjectRequirement
from .applications import visible_applications
from .catalog import visible_available_requirements


def application_candidates(actor, *, search="", offset=0, limit=50):
    # Apply the existing permission scope before combining either source.
    drafts = visible_applications(actor, search=search, stage="ACTIONABLE").filter(
        project__isnull=True
    )
    can_claim = bool(active_person_id(actor))
    requirements = (
        visible_available_requirements(actor, search=search)
        if can_claim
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
        row.pk: row for row in drafts.filter(pk__in=draft_ids).select_related("requirement")
    }
    items = []
    for key in page:
        entry_id = key["entry_id"]
        if key["kind"] == "REQUIREMENT":
            requirement = requirement_map.get(entry_id)
            if requirement is None:
                continue
            item = {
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
                "requirement_id": draft.requirement_id,
                "requirement_code": draft.requirement.requirement_code,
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
