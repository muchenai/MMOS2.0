"""Read-only business ownership for the full PMO supervision view."""

from django.db.models import Q

from modules.iam.models import UserPersonLink
from modules.iam.services import active_person_ids

from ...models import ProjectInitiationRequest, ProjectWorkItem
from .access import require_operating_supervision, visible_operating_projects


def _applications():
    # Match existing actionable application states, excluding legacy JSON skeletons.
    return ProjectInitiationRequest.objects.filter(
        Q(status__in=["EDITING", "RETURNED", "SUBMITTED"])
        | Q(status="WITHDRAWN", project_type="SUBPROJECT"),
        project__isnull=True,
        actor__isnull=False,
    )


def _work_items(actor):
    return ProjectWorkItem.objects.filter(
        project__in=visible_operating_projects(actor),
        audience="PM",
        status="OPEN",
        assignee__isnull=False,
    ).exclude(kind__in=["OPERATING_RECONCILE", "OPERATING_STAFFING"])


def _active_links():
    return UserPersonLink.objects.filter(
        user__is_active=True,
        user__is_integration_principal=False,
    ).select_related("user", "person")


def supervision_managers(actor, *, pm_id=None):
    require_operating_supervision(actor)
    names = dict(
        visible_operating_projects(actor).exclude(pm_id=None).values_list("pm_id", "pm__name")
    )
    names.update(_work_items(actor).values_list("assignee_id", "assignee__name"))
    creators = _applications().values_list("actor_id", flat=True)
    links = list(_active_links().filter(user_id__in=creators))
    people = active_person_ids(link.user for link in links)
    for link in links:
        if people.get(link.user_id) == link.person_id:
            names[link.person_id] = link.person.name
    return [
        {"pm_id": person_id, "pm__name": name}
        for person_id, name in sorted(names.items(), key=lambda item: (item[1], item[0]))
        if pm_id is None or person_id == pm_id
    ]


def supervision_business_todos(actor, *, pm_id=None, managers=None):
    if managers is not None:
        # Preloaded names save reads; they are never an authorization credential.
        require_operating_supervision(actor)
    managers = supervision_managers(actor, pm_id=pm_id) if managers is None else managers
    names = {row["pm_id"]: row["pm__name"] for row in managers}
    links = list(_active_links().filter(person_id__in=names))
    people = active_person_ids(link.user for link in links)
    creators = {
        link.user_id: link.person_id for link in links if people.get(link.user_id) == link.person_id
    }
    from ..project_work_items import work_item_target_url

    rows = []
    for application in _applications().filter(actor_id__in=creators).select_related("requirement"):
        owner = creators[application.actor_id]
        rows.append(
            {
                "id": f"application:{application.pk}",
                "task_id": None,
                "pm_id": owner,
                "pm_name": names[owner],
                "source": "APPLICATION",
                "owner_basis": "ORIGINAL_CREATOR",
                "type": "PROJECT_SUBPROJECT"
                if application.project_type == "SUBPROJECT"
                else "PROJECT_INITIATION",
                "title": application.snapshot.get("project_name")
                or (application.requirement.name if application.requirement else "立项申请"),
                "created_at": application.created_at,
                "status": application.status,
                "can_review": False,
                "target_url": f"/applications/{application.pk}",
            }
        )
    for work in _work_items(actor).filter(assignee_id__in=names):
        rows.append(
            {
                "id": f"work-item:{work.pk}",
                "task_id": None,
                "pm_id": work.assignee_id,
                "pm_name": names[work.assignee_id],
                "source": "WORK_ITEM",
                "owner_basis": "ASSIGNEE",
                "type": work.kind,
                "title": work.title,
                "created_at": work.created_at,
                "status": work.status,
                "can_review": False,
                "target_url": work_item_target_url(work),
            }
        )
    return rows
