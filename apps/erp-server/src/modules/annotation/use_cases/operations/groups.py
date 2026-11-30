"""Read-only main/subproject scopes for operating totals (2.15.0 §5).

A group is a main project and its subprojects; subprojects are one level deep
(``creation.py`` refuses a subproject of a subproject), so ``parent_id or pk``
names the group. Selecting a main project as a group includes every visible
member regardless of the main project's status or end date, while selecting a
subproject as a project returns only that project. Totals are summed from
project-week entries, so a company total never adds a group total again.
"""

from dataclasses import dataclass

from django.db.models import Q
from ninja.errors import HttpError

from ...models import Project
from .access import visible_operating_projects

MEMBER_ACTIONS = ("weekly_read",)
PROJECT_SCOPE_MESSAGE = "项目范围不合法"
GROUP_SCOPE_MESSAGE = "项目组范围不合法"
OUT_OF_SCOPE_MESSAGE = "项目不在当前授权范围内"


def group_key(project):
    return project.parent_id or project.pk


def parse_ids(raw, message=PROJECT_SCOPE_MESSAGE):
    """None means no filter; an empty string is an explicit empty selection."""
    if raw is None:
        return None
    if raw == "":
        return []
    try:
        ids = [int(item) for item in raw.split(",")]
    except (ValueError, AttributeError):
        raise HttpError(422, message) from None
    if len(ids) != len(set(ids)) or any(value <= 0 for value in ids):
        raise HttpError(422, message)
    return ids


def _members(ids):
    return Q(pk__in=ids) | Q(parent_id__in=ids)


def select_projects(pool, project_ids=None, pm_id=None, *, group_ids=None):
    """Select from an authorized pool; never widen it.

    ``project_ids`` match exactly and ``group_ids`` name main projects whose
    visible members are all included. Both may be combined; the result is the
    de-duplicated union in pool order.
    """
    projects = parse_ids(project_ids) if isinstance(project_ids, str) else project_ids
    groups = parse_ids(group_ids, GROUP_SCOPE_MESSAGE) if isinstance(group_ids, str) else group_ids
    if projects is not None or groups is not None:
        by_id = {project.pk: project for project in pool}
        if any(pk not in by_id for pk in projects or ()):
            raise HttpError(403, OUT_OF_SCOPE_MESSAGE)
        keys = {group_key(project) for project in pool}
        for pk in groups or ():
            if pk not in keys:
                # A visible subproject is not a group; anything else stays undisclosed.
                if pk in by_id:
                    raise HttpError(422, GROUP_SCOPE_MESSAGE)
                raise HttpError(403, OUT_OF_SCOPE_MESSAGE)
        chosen = set(projects or ()) | {
            project.pk for project in pool if group_key(project) in set(groups or ())
        }
        pool = [project for project in pool if project.pk in chosen]
    return [project for project in pool if pm_id is None or project.pm_id == pm_id]


def visible_projects(actor, *, auth=None):
    return visible_operating_projects(actor, auth=auth, member_actions=MEMBER_ACTIONS)


def resolve_projects(actor, project_ids=None, pm_id=None, *, group_ids=None, auth=None):
    """Load only the selected part of the visible pool, then select from it."""
    projects = parse_ids(project_ids)
    groups = parse_ids(group_ids, GROUP_SCOPE_MESSAGE)
    if (projects is not None or groups is not None) and not projects and not groups:
        return []
    query = visible_projects(actor, auth=auth)
    if projects is not None or groups is not None:
        query = query.filter(Q(pk__in=projects or ()) | _members(groups or ()))
    pool = list(query.select_related("parent").order_by("pk"))
    return select_projects(pool, projects, pm_id, group_ids=groups)


@dataclass(frozen=True)
class ProjectGroup:
    group_id: int
    # The main project's name and code are only shown when it is visible.
    name: str | None
    code: str | None
    member_ids: tuple[int, ...]
    has_hidden_members: bool


def describe_groups(actor, projects, *, auth=None):
    """Groups of the selected projects; hidden members are flagged, never named or counted."""
    keys = {group_key(project) for project in projects}
    if not keys:
        return {}
    every = Project.objects.filter(_members(keys), is_legacy=False).values_list("pk", "parent_id")
    visible = {
        pk: (name, code)
        for pk, name, code in visible_projects(actor, auth=auth)
        .filter(_members(keys))
        .values_list("pk", "project_name", "project_code")
    }
    # 已由按日权限查询确认的历史项目，在本请求的任期内也是可见成员。
    visible.update(
        {
            p.pk: (p.project_name, p.project_code)
            for p in projects
            if getattr(p, "operating_former_reader", None)
        }
    )
    hidden = {parent_id or pk for pk, parent_id in every if pk not in visible}
    selected = {}
    for project in projects:
        selected.setdefault(group_key(project), []).append(project.pk)
    return {
        key: ProjectGroup(
            group_id=key,
            name=visible[key][0] if key in visible else None,
            code=visible[key][1] if key in visible else None,
            member_ids=tuple(sorted(members)),
            has_hidden_members=key in hidden,
        )
        for key, members in selected.items()
    }


def group_rows(entries, groups):
    """Group project-week entries by main project; each member keeps its own totals."""
    from .dashboard import _project_entries, aggregate_entries

    by_project = {pk: group.group_id for group in groups.values() for pk in group.member_ids}
    rows = {}
    for entry in entries:
        rows.setdefault(by_project[entry["project_id"]], []).append(entry)
    return [
        {
            "group_id": key,
            "group_name": groups[key].name,
            "group_code": groups[key].code,
            "has_hidden_members": groups[key].has_hidden_members,
            "members": _project_entries(members),
            "totals": aggregate_entries(members),
        }
        for key, members in sorted(rows.items())
    ]
