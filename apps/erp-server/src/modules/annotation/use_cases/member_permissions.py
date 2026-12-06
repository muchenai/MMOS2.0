"""Current project roles, PM delegation limits and assignment-bound personal exceptions."""

from collections import defaultdict

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from erp_server.project_member_catalog import ACTIONS, AMOUNTS, READS
from modules.audit.services import record_business_operation
from modules.iam.models import User
from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    memoized_authorization_read,
    project_member_iam_subjects,
)
from modules.organization.services import lock_structure_mutation

from ..models import Project, ProjectRoleAssignment
from ..personnel_schemas import ProjectMemberPermissionsInput

DELEGATION = {
    key: "annotation.delegate_project_member_" + key for key in ACTIONS if key not in READS
}
OPERATION_CODES = frozenset(
    {code for action in ACTIONS.values() for code in action.operations}
    | set(DELEGATION.values())
    | {
        "annotation.view_operating_finance",
        "annotation.view_settlement_summary",
        "annotation.view_settlement_receivable",
    }
)


def _ordered(keys):
    return [key for key in ACTIONS if key in keys]


def _version(project):
    # Roster and PM changes already advance the business version. Permission edits must
    # invalidate this editor without invalidating cost/profit snapshots of business data.
    return project.version + project.member_permission_revision


def _matches(scope, own):
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def _blocked(subject, own, *, is_pa=False):
    if not subject:
        return set(ACTIONS)
    denied = {
        code
        for code, scopes in subject["denied_scopes"].items()
        if any(_matches(scope, own) for scope in scopes)
    }
    if "annotation.view_project" in denied:
        return set(ACTIONS)
    blocked = {key for key, action in ACTIONS.items() if denied.intersection(action.operations)}
    # HR progress contains multiple applicants. The HR projection checks a self
    # denial on each row, while an all-scope denial closes the entire section.
    if "all" not in subject["denied_scopes"].get("hr.view_recruitment_requests", ()):
        blocked.discard("recruitment_read")
    # Output configuration counts a current PA as "self". For HR submissions the
    # applicant is the member who opens the form, independently of project ownership.
    self_denied = {
        code
        for code, scopes in subject["denied_scopes"].items()
        if any(_matches(scope, True) for scope in scopes)
    }
    if is_pa:
        for key in ("output_config", "output_read"):
            if self_denied.intersection(ACTIONS[key].operations):
                blocked.add(key)
    if self_denied.intersection({"hr.submit_recruitment_request", "hr.view_recruitment_requests"}):
        blocked.add("recruitment")
    return blocked


def _ceiling(pm):
    if not pm:
        return set(READS)
    blocked = _blocked(pm, True)
    return (
        READS | {key for key, code in DELEGATION.items() if _matches(pm["scopes"].get(code), True)}
    ) - blocked


def _defaults(project, ceiling):
    stored = project.member_permission_defaults
    return {
        "PA": set(stored.get("PA", READS | (AMOUNTS & ceiling))) | {"project_read"},
        "QA": (set(stored.get("QA", READS)) & READS) | {"project_read"},
    }


def _overrides(rows):
    # On dual assignments only PA contributes writes. An explicit denial wins if rows differ.
    result = {}
    for row in rows:
        for key, allowed in row.permission_overrides.items():
            if (
                key in ACTIONS
                and key != "project_read"
                and (row.role == "PA" or ACTIONS[key].kind != "write")
            ):
                result[key] = result.get(key, True) and allowed
    return result


def _effective(rows, defaults, ceiling, blocked):
    if "project_read" in blocked:
        return set()
    selected = set().union(*(defaults[row.role] for row in rows))
    for key, allowed in _overrides(rows).items():
        if allowed:
            selected.add(key)
        else:
            selected.discard(key)
    # The automatic business read survives a PM transfer or an unbound PM.
    return (selected & (ceiling | {"project_read"})) - blocked


def _real_actor(actor):
    return isinstance(actor, User) and actor.pk is not None and not actor._state.adding


@memoized_authorization_read
def member_person_id(actor):
    if not _real_actor(actor) or not business_permissions_enabled():
        return None
    person_id = active_person_id(actor)
    if person_id is None:
        return None
    subject = project_member_iam_subjects(frozenset({person_id}), OPERATION_CODES).get(person_id)
    return person_id if subject and subject["user_id"] == actor.pk else None


@memoized_authorization_read
def _permissions_by_project(actor, project_id=None, *, project_ids=None):
    if not _real_actor(actor):
        return {}
    if project_ids is not None and not project_ids:
        return {}
    assignments = ProjectRoleAssignment.objects.filter(
        project__is_legacy=False, person__userpersonlink__user_id=actor.pk
    )
    if project_id is not None:
        assignments = assignments.filter(project_id=project_id)
    elif project_ids is not None:
        assignments = assignments.filter(project_id__in=project_ids)
    grouped = defaultdict(list)
    for row in assignments.select_related("project").only(
        "project__pm_id",
        "project__member_permission_defaults",
        "person_id",
        "role",
        "permission_overrides",
    ):
        grouped[row.project_id].append(row)
    if not grouped or not business_permissions_enabled():
        return {}
    person_id = next(iter(grouped.values()))[0].person_id
    people = {rows[0].project.pm_id for rows in grouped.values()} | {person_id}
    subjects = project_member_iam_subjects(frozenset(people - {None}), OPERATION_CODES)
    member = subjects.get(person_id)
    if not member or member["user_id"] != actor.pk:
        return {}
    result = {}
    for pk, rows in grouped.items():
        project = rows[0].project
        ceiling = _ceiling(subjects.get(project.pm_id))
        blocked = _blocked(
            member, person_id == project.pm_id, is_pa=any(row.role == "PA" for row in rows)
        )
        result[pk] = _effective(rows, _defaults(project, ceiling), ceiling, blocked)
    return result


def member_permissions_by_project(actor):
    return _permissions_by_project(actor)


def member_permissions_for_projects(actor, project_ids):
    ids = frozenset(pk for pk in project_ids if pk is not None)
    if not ids:
        return {}
    return _permissions_by_project(actor, project_ids=ids)


def assigned_project_ids(actor):
    return set(member_permissions_by_project(actor))


def member_project_ids(actor, key):
    return {pk for pk, keys in member_permissions_by_project(actor).items() if key in keys}


def member_keys(actor, project):
    return _permissions_by_project(actor, project.pk).get(project.pk, set())


def member_allows(actor, project, key):
    return key in member_keys(actor, project)


def can_manage_member_permissions(actor, project, *, authorization=None):
    if not _real_actor(actor) or project.is_legacy or project.pm_id is None:
        return False
    if authorization is not None:
        subject = authorization.routing_subject
        return bool(
            authorization.granular
            and subject["ready"]
            and subject["user_id"] == actor.pk
            and project.pm_id == subject["person_id"]
            and not any(
                _matches(scope, True)
                for scope in authorization.denied_scopes.get("annotation.view_project", ())
            )
        )
    if not business_permissions_enabled():
        return False
    pm = project_member_iam_subjects(frozenset({project.pm_id}), OPERATION_CODES).get(project.pm_id)
    return bool(pm and pm["user_id"] == actor.pk and "project_read" not in _blocked(pm, True))


def _editor_context(actor, project):
    if (
        not _real_actor(actor)
        or active_person_id(actor) != project.pm_id
        or not business_permissions_enabled()
    ):
        raise PermissionDenied
    roster = defaultdict(list)
    for row in project.role_assignments.select_related("person").order_by("person_id", "role"):
        roster[row.person_id].append(row)
    subjects = project_member_iam_subjects(frozenset({*roster, project.pm_id}), OPERATION_CODES)
    pm = subjects.get(project.pm_id)
    if not pm or pm["user_id"] != actor.pk or "project_read" in _blocked(pm, True):
        raise PermissionDenied
    return roster, subjects, _ceiling(pm)


def _independent_recruitment_readers(project, roster, subjects):
    """HR readers with access to other applicants or their own requests in this project."""
    from modules.hr.models import RecruitmentRequest
    from modules.hr.services import recruitment_manager_eligibilities

    scopes = {
        subject["user_id"]: subject["scopes"].get("hr.view_recruitment_requests", "none")
        for person_id, subject in subjects.items()
        if person_id in roster
    }
    managers = recruitment_manager_eligibilities(
        User.objects.filter(
            pk__in=[pk for pk, scope in scopes.items() if scope in {"all", "all_except_self"}]
        )
    )
    applicants = RecruitmentRequest.objects.filter(
        project=project,
        applicant_id__in=[pk for pk, scope in scopes.items() if scope in {"all", "self"}],
    ).values_list("applicant_id", flat=True)
    return set(applicants) | {pk for pk, eligible in managers.items() if eligible}


def _independent(project, person_id, subject, *, is_pa, recruitment_readers):
    """Standing read paths after all member permissions on this project are turned off."""
    from .operations.access import _denied, standing_read
    from .operations.amount_access import report_amount_permissions

    if not subject:
        return set()
    scopes = subject["scopes"]
    own = project.pm_id == person_id
    auth = {
        "granular": True,
        "scopes": scopes,
        "denied_scopes": subject["denied_scopes"],
        "routing_subject": {"person_id": person_id},
    }
    report = report_amount_permissions(project, auth)
    reads = {key for key, allowed in report["permissions"].items() if allowed}
    if standing_read(auth, project):
        reads.add("weekly_read")
    if report["quote_allowed"]:
        reads.add("quote")
    project_read = _matches(scopes.get("annotation.view_project"), own)
    summary = project_read and _matches(scopes.get("annotation.view_settlement_summary"), own)
    receivables = project_read and _matches(
        scopes.get("annotation.view_settlement_receivable"), own
    )
    if project_read:
        reads.add("project_read")
        for key in ("trial_read", "acceptance_read", "quote"):
            if _matches(scopes.get(ACTIONS[key].operations[0]), own):
                reads.add(key)
        if project.project_type == "SUBPROJECT":
            reads.discard("trial_read")
        if project.commercial_workflow_version == 2 and (summary or "acceptance_read" in reads):
            reads.add("quote")
    for key in ("invoice", "receipt"):
        code = ACTIONS[key].operations[0]
        if (
            report["permissions"]["value"]
            or summary
            or receivables
            or (project_read and _matches(scopes.get(code), own))
        ) and not _denied(auth, code.removeprefix("annotation."), project.pm_id):
            reads.add(key)
    if _denied(auth, "view_quotation", project.pm_id):
        reads.discard("quote")

    # A PA's global self-scoped output read also needs the local output switch.
    # Other-owner scope excludes PAs even when their local switch is off.
    output = scopes.get("annotation.view_project_output")
    if _matches(output, own or (is_pa and output == "all_except_self")):
        reads.add("output_read")
    if subject["user_id"] in recruitment_readers:
        reads.add("recruitment_read")
    return reads


def _projection(project, roster, subjects, ceiling):
    defaults = _defaults(project, ceiling)
    members = []
    recruitment_readers = _independent_recruitment_readers(project, roster, subjects)
    for person_id, rows in roster.items():
        subject = subjects.get(person_id)
        own = person_id == project.pm_id
        is_pa = any(row.role == "PA" for row in rows)
        blocked = _blocked(subject, own, is_pa=is_pa)
        members.append(
            {
                "person_id": person_id,
                "name": rows[0].person.name,
                "roles": [row.role for row in rows],
                "overrides": _overrides(rows),
                "effective": _ordered(_effective(rows, defaults, ceiling, blocked)),
                "blocked": _ordered(blocked),
                "independent": _ordered(
                    _independent(
                        project,
                        person_id,
                        subject,
                        is_pa=is_pa,
                        recruitment_readers=recruitment_readers,
                    )
                ),
            }
        )
    return {
        "version": _version(project),
        "defaults": {role: _ordered(keys) for role, keys in defaults.items()},
        "actions": [
            {
                "key": key,
                "label": action.label,
                "kind": action.kind,
                "delegable": key in ceiling,
                "pa_allowed": True,
                "qa_allowed": action.kind != "write",
            }
            for key, action in ACTIONS.items()
        ],
        "members": members,
    }


def project_member_permissions(actor, project_id):
    project = get_object_or_404(Project, pk=project_id, is_legacy=False)
    return _projection(project, *_editor_context(actor, project))


def _validated_changes(payload, roster, ceiling, previous_defaults):
    defaults = {}
    for role, keys in payload["defaults"].items():
        allowed = set(keys)
        if (
            len(allowed) != len(keys)
            or not allowed <= ACTIONS.keys()
            or role == "QA"
            and allowed - READS
        ):
            raise HttpError(422, "角色权限无效")
        if allowed - ceiling - previous_defaults[role]:
            raise PermissionDenied("超出公司可授权范围")
        defaults[role] = _ordered(allowed | {"project_read"})
    overrides = {}
    for member in payload["members"]:
        person_id, values = member["person_id"], member["overrides"]
        if person_id in overrides or person_id not in roster:
            raise HttpError(422, "成员没有当前项目职责或重复")
        if "project_read" in values or not values.keys() <= ACTIONS.keys():
            raise HttpError(422, "成员权限无效")
        is_pa = any(row.role == "PA" for row in roster[person_id])
        if not is_pa and any(ACTIONS[key].kind == "write" for key in values):
            raise HttpError(422, "QA 仅可配置读取权限")
        previous = _overrides(roster[person_id])
        if any(
            allow and key not in ceiling and previous.get(key) is not True
            for key, allow in values.items()
        ):
            raise PermissionDenied("超出公司可授权范围")
        overrides[person_id] = values
    return defaults, overrides


def _audit_snapshot(project, roster):
    return {
        "version": _version(project),
        "defaults": project.member_permission_defaults,
        "members": [
            {
                "person_id": person_id,
                "roles": [row.role for row in rows],
                "overrides": _overrides(rows),
            }
            for person_id, rows in roster.items()
            if _overrides(rows)
        ],
    }


@transaction.atomic
def update_project_member_permissions(actor, project_id, payload):
    payload = validated(ProjectMemberPermissionsInput, payload)
    lock_structure_mutation()
    project = get_object_or_404(Project.objects.select_for_update(), pk=project_id, is_legacy=False)
    roster, subjects, ceiling = _editor_context(actor, project)
    if _version(project) != payload["version"]:
        raise HttpError(409, "项目已更新，请刷新后重试")
    defaults, overrides = _validated_changes(payload, roster, ceiling, _defaults(project, ceiling))
    before = _audit_snapshot(project, roster)
    changed = []
    for person_id, rows in roster.items():
        for row in rows:
            values = {
                key: allowed
                for key, allowed in overrides.get(person_id, {}).items()
                if row.role == "PA" or ACTIONS[key].kind != "write"
            }
            if values != row.permission_overrides:
                row.permission_overrides = values
                changed.append(row)
    if defaults != project.member_permission_defaults or changed:
        project.member_permission_defaults = defaults
        project.member_permission_revision += 1
        project.save(update_fields=["member_permission_defaults", "member_permission_revision"])
        if changed:
            ProjectRoleAssignment.objects.bulk_update(changed, ["permission_overrides"])
        record_business_operation(
            actor=actor,
            action="project.member_permissions_updated",
            object_type="project_member_permissions",
            object_id=project.pk,
            before=before,
            after=_audit_snapshot(project, roster),
        )
    return _projection(project, roster, subjects, ceiling)
