"""Authorized scheduling event timeline and the requesting person's delivery state."""

import re

from django.core.exceptions import PermissionDenied
from django.db.models import BigIntegerField, Case, CharField, OuterRef, Q, Subquery, Value, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce
from ninja.errors import HttpError

from modules.hr.models import Person

from ..models import PersonnelScheduleEvent, Project
from .personnel_notices import (
    LABELS,
    format_schedule_notice_titles,
    is_system_event,
    visible_personnel_schedule_notices,
)
from .personnel_scheduling_state import BUSINESS_ZONE

PROJECT_KEYS = ("project_id", "original_project_id", "handling_project_id", "target_project_id")


def related_projects(ids):
    scope = Q(pk__in=[])
    for key in PROJECT_KEYS:
        scope |= Q(**{f"payload__{key}__in": ids})
    return scope


def actor_name(actor):
    if actor is None:
        return "系统"
    link = getattr(actor, "userpersonlink", None)
    return link.person.name if link else actor.get_username()


def history_rows(
    actor,
    projects,
    *,
    project_id,
    project_ids=None,
    arrangement_id,
    row_key,
    search,
    project_search="",
    manager_id,
    manager_ids=None,
    status,
    statuses=None,
    offset,
    limit,
    select_all,
):
    ids = list(projects) if project_id is None else [project_id] if project_id in projects else []
    notices = visible_personnel_schedule_notices(actor)
    private = Q(pk__in=notices.values("event_id"))
    if project_id:
        private &= related_projects([project_id])
        if (
            project_id not in projects
            and not PersonnelScheduleEvent.objects.filter(private).exists()
        ):
            raise PermissionDenied
    events = PersonnelScheduleEvent.objects.filter(related_projects(ids) | private)
    scope_total = 0 if select_all else events.count()
    managers = (
        events.filter(represented_pm_id__isnull=False)
        .order_by("represented_pm__name")
        .values_list("represented_pm_id", "represented_pm__name")
        .distinct()
    )
    project_options = [
        dict(
            id=p["id"],
            name=p["name"],
            project_code=p.get("project_code") or None,
            current=bool(p.get("current", True)),
        )
        for p in sorted(
            projects.values(),
            key=lambda p: (not p.get("current", True), p["name"], p["id"]),
        )
    ]
    # An event without a batch item can carry a known person id in its business payload.
    payload_person = Case(
        When(
            payload__person_id__regex=r"^[1-9][0-9]{0,17}$",
            then=Cast(KeyTextTransform("person_id", "payload"), BigIntegerField()),
        ),
        default=None,
    )
    events = events.annotate(
        subject=Coalesce("item__person_id", payload_person, output_field=BigIntegerField())
    )
    terms = list(filter(None, re.split(r"[\s,，;；、]+", search)))
    if terms:
        term_filter = Q()
        for term in terms:
            term_filter |= Q(name__icontains=term) | Q(employee_no__icontains=term)
        events = events.filter(subject__in=Person.objects.filter(term_filter).values("pk"))
    project_id_set = set(project_ids or ())
    if project_id_set:
        allowed_pids = [pid for pid in project_id_set if pid in projects]
        events = events.filter(
            related_projects(allowed_pids) | (private & related_projects(list(project_id_set)))
        )
    project_term = project_search.strip()
    if project_term:
        matched_project_ids = list(
            Project.objects.filter(
                Q(project_name__icontains=project_term) | Q(project_code__icontains=project_term)
            ).values_list("pk", flat=True)
        )
        events = (
            events.filter(related_projects(matched_project_ids))
            if matched_project_ids
            else events.none()
        )
    manager_id_set = {*(manager_ids or ()), *([manager_id] if manager_id else ())}
    if manager_id_set:
        events = events.filter(represented_pm_id__in=manager_id_set)
    own_notice = notices.filter(event_id=OuterRef("pk"))
    events = events.annotate(
        visible_status=Coalesce(
            Subquery(own_notice.values("status")[:1]),
            Value("NO_DELIVERY"),
            output_field=CharField(),
        ),
        delivery_attempts=Subquery(own_notice.values("attempts")[:1]),
        own_notice_id=Subquery(own_notice.values("pk")[:1]),
        own_notice_error_code=Coalesce(
            Subquery(own_notice.values("error_code")[:1]),
            Value(""),
            output_field=CharField(),
        ),
        own_notice_title=Coalesce(
            Subquery(own_notice.values("title")[:1]),
            Value(""),
            output_field=CharField(),
        ),
    )
    if arrangement_id:
        events = events.filter(payload__arrangement_id=arrangement_id)
    if row_key:
        match = re.fullmatch(r"e:([1-9][0-9]{0,17})", row_key)
        events = events.filter(pk=match[1]) if match else events.none()
    status_set = {
        token
        for raw in [*(statuses or []), status]
        if isinstance(raw, str) and (token := raw.strip())
    }
    if status_set:
        events = events.filter(visible_status__in=status_set)
    total = 0 if select_all else events.count()
    if (row_key or arrangement_id) and not total:
        raise HttpError(404, "记录已失效")
    page = (
        list(
            events.select_related("actor__userpersonlink__person", "represented_pm").order_by(
                "-pk"
            )[offset : offset + limit]
        )
        if total
        else []
    )
    people = Person.objects.in_bulk({e.subject for e in page if e.subject})
    project_ids_in_page = {e.payload.get(key) for e in page for key in PROJECT_KEYS} - {None}
    project_meta = {
        pk: (name, code or None)
        for pk, name, code in Project.objects.filter(pk__in=project_ids_in_page).values_list(
            "pk", "project_name", "project_code"
        )
    }
    self_name = actor_name(actor)
    formatted_titles = format_schedule_notice_titles([e.own_notice_title for e in page])
    rows = []
    for e, formatted_title in zip(page, formatted_titles, strict=True):
        data = e.payload
        if project_id:
            pid = project_id
        elif project_id_set:
            pid = next(
                (
                    data[key]
                    for key in PROJECT_KEYS
                    if data.get(key) in project_id_set
                    and (data.get(key) in projects or e.own_notice_id)
                ),
                None,
            ) or next(
                (data[key] for key in PROJECT_KEYS if data.get(key) in projects),
                data.get("project_id"),
            )
        else:
            pid = next(
                (data[key] for key in PROJECT_KEYS if data.get(key) in projects),
                data.get("project_id"),
            )
        if not pid:
            continue
        person = people.get(e.subject)
        system = is_system_event(e)
        can_retry = bool(e.own_notice_id and e.visible_status == "FAILED")
        rows.append(
            dict(
                key=f"e:{e.pk}",
                person_id=person.pk if person else None,
                name=person.name if person else "—",
                employee_no=person.employee_no or "" if person else "",
                project_id=pid,
                project_name=projects[pid]["name"]
                if pid in projects
                else project_meta.get(pid, ("", None))[0],
                project_code=(projects[pid]["project_code"] or None)
                if pid in projects
                else project_meta.get(pid, ("", None))[1],
                manager_id=e.represented_pm_id,
                manager_name=e.represented_pm.name if e.represented_pm else "",
                actions=["retry_notice"] if can_retry else [],
                kind=LABELS.get(e.action, e.action),
                status=e.visible_status,
                delivery_attempts=e.delivery_attempts,
                notice_id=e.own_notice_id,
                notice_error_code=e.own_notice_error_code,
                notice_title=formatted_title,
                recipient_name=self_name if e.own_notice_id else "",
                actor_name="系统" if system else actor_name(e.actor),
                authorizer_name=actor_name(e.actor) if e.actor_id and system else "",
                arrangement_id=data.get("arrangement_id"),
                reason=data.get("decision_reason") or "",
                recorded_at=e.created_at.astimezone(BUSINESS_ZONE).isoformat(),
            )
        )
    return dict(
        total=total,
        scope_total=scope_total,
        items=rows,
        managers=[dict(id=pk, name=name) for pk, name in managers],
        project_options=project_options,
    )
