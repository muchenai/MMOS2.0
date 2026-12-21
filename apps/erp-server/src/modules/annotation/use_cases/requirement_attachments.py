"""Use requirement or application access, never a project-wide file grant."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    business_has_permission,
    business_permissions_enabled,
)
from modules.integration import services as files

from ..models import ProjectRequirement
from .access import manages_projects
from .applications import _application_for_actor, _pm_person, require_application_operation


def authorize_requirement_upload(actor, reference):
    if not actor.is_active:
        raise PermissionDenied
    if reference == "NEW":
        from .pmo_initiation import pmo_initiation_allowed

        if pmo_initiation_allowed(actor):
            return
        person = _pm_person(actor)
        if business_permissions_enabled() and not business_has_permission(
            actor, "annotation.edit_application", owner_person_id=person.pk
        ):
            raise PermissionDenied
    elif reference.startswith("APP:"):
        row = _application_for_actor(actor, int(reference[4:]))
        if row.initiation_source and row.status == "SUBMITTED":
            from .applications import application_review_allowed

            if row.actor_id != actor.pk and any(
                application_review_allowed(actor, row, action)
                for action in ("approve_application", "return_application")
            ):
                return
            raise PermissionDenied
        if row.actor_id != actor.pk or row.status not in {"EDITING", "RETURNED", "WITHDRAWN"}:
            raise PermissionDenied
        require_application_operation(actor, row, "edit_application")
    elif reference in {"WEB", "CLI"}:
        if business_permissions_enabled():
            if not any(
                business_has_permission(actor, "annotation." + op)
                for op in ("create_requirement", "edit_requirement")
            ):
                raise PermissionDenied
        elif not manages_projects(actor):
            raise PermissionDenied
    else:
        raise PermissionDenied


def requirement_files(requirement_id, *, application_id=None):
    return files.list_requirement_files(requirement_id, application_id=application_id)


def bind_requirement_files(
    actor,
    requirement,
    file_ids,
    *,
    application=None,
    supplement=False,
    ocr_source_file_ids=(),
    ocr_receipt="",
):
    if (
        application is None
        and supplement
        and requirement.status not in {"DRAFT", "INCOMPLETE", "AVAILABLE", "OFFLINE"}
    ):
        raise HttpError(409, "当前状态不能补充原始需求附件")
    files.bind_requirement_files(
        actor,
        requirement.pk if requirement else None,
        file_ids,
        application_id=application.pk if application else None,
        supplement=supplement,
        ocr_source_file_ids=ocr_source_file_ids,
        ocr_receipt=ocr_receipt,
    )
    record_business_operation(
        actor=actor,
        action="requirement.attachments_bound",
        object_type="project_initiation_request" if application and supplement else "requirement",
        object_id=application.pk if application and supplement else requirement.pk,
        after={
            "file_ids": file_ids,
            "supplement": supplement,
            "application_id": application.pk if application else None,
        },
    )


def read_requirement_files(
    actor,
    requirement_id,
    *,
    application_id=None,
    submission_round=None,
    file_id=None,
    preview=False,
):
    full = (
        business_has_permission(actor, "annotation.view_all_requirements")
        if business_permissions_enabled()
        else manages_projects(actor)
    )
    snapshot = {}
    frozen = set()
    if application_id:
        row = _application_for_actor(actor, application_id)
        require_application_operation(actor, row, "view_application")
        from .applications import application_review_allowed

        author = row.actor_id == actor.pk or (
            row.responsible_pm_id is not None and row.responsible_pm_id == active_person_id(actor)
        )
        reviewer = row.status == "SUBMITTED" and any(
            application_review_allowed(actor, row, action)
            for action in ("approve_application", "return_application")
        )
        if not (full or author or reviewer):
            raise PermissionDenied
        current_source = row.requirement_id or row.source_requirement_id
        if submission_round is not None:
            submission = next(
                (r for r in row.details.get("submissions", []) if r["round"] == submission_round),
                None,
            )
            if not submission:
                raise HttpError(404, "未找到本轮提交记录")
            snapshot = submission.get("requirement") or {}
            if requirement_id is not None and requirement_id != snapshot.get("id"):
                raise PermissionDenied
            requirement_id = snapshot.get("id")
            frozen.update(submission.get("supplement_files", []))
        else:
            if requirement_id is not None and current_source != requirement_id:
                raise PermissionDenied
            requirement_id = current_source
            snapshot = row.details.get("source_snapshot") or {}
            frozen.update(row.details.get("supplement_files", []))
            frozen.update(row.details.get("review_supplement_files", []))
        if requirement_id and requirement_id != row.requirement_id and not full:
            from .unified_initiation import referenced_source_readable

            if not (
                referenced_source_readable(actor, requirement_id)
                or (reviewer and referenced_source_readable(row.actor, requirement_id))
            ):
                raise PermissionDenied
        frozen.update(snapshot.get("attachment_file_ids", []))
    elif not full or not requirement_id:
        raise PermissionDenied
    if requirement_id:
        requirement = get_object_or_404(ProjectRequirement, pk=requirement_id, is_legacy=False)
        if snapshot and snapshot.get("confidentiality_level") != requirement.confidentiality_level:
            raise HttpError(409, "需求密级已变更，请重新核对")
    result = requirement_files(requirement_id, application_id=application_id)
    if application_id:
        result = [item for item in result if item["file_id"] in frozen]
    if file_id is None:
        return result
    if not any(item["file_id"] == file_id for item in result):
        raise PermissionDenied
    return files.read_requirement_file(
        actor, requirement_id, file_id, preview=preview, application_id=application_id
    )
