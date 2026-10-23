"""Signing is a separately persisted fact after revision7 quotation completion."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.integration.services import validate_file_reference
from modules.organization.services import lock_structure_mutation

from ..models import ProjectQuote
from ..models.project_flow import ProjectFlowCommand, ProjectFlowEvent
from ..quotation_schemas import QuotationSigningConfirm
from .project_startup import _advance, enqueue_project_startup
from .quotation_queries import (
    can_confirm_signing,
    quotation_project,
    quotation_result,
    signing_permission,
)
from .quotations import (
    check_quote_version,
    fingerprint,
    fresh_quote_actor,
    quote_snapshot,
    record_quote_event,
)


def confirm_quotation_signing(actor, quote_id, data):
    payload = validated(QuotationSigningConfirm, data)
    actor = fresh_quote_actor(actor)
    digest = fingerprint({"quote_id": quote_id, **payload})
    with transaction.atomic():
        lock_structure_mutation()
        pointer = get_object_or_404(ProjectQuote, pk=quote_id, is_legacy=False)
        project = quotation_project(actor, pointer.project_id, lock=True)
        quote = ProjectQuote.objects.select_for_update().get(pk=pointer.pk)
        if not signing_permission(actor, project, quote):
            raise PermissionDenied
        command = ProjectFlowCommand.objects.filter(
            project=project, actor=actor, operation="SIGNING", key=payload["idempotency_key"]
        ).first()
        if command:
            if command.payload_hash != digest:
                raise HttpError(409, "请求标识已用于其他签单资料")
        else:
            if not can_confirm_signing(actor, project, quote):
                raise HttpError(409, "当前报价不允许补充签单")
            check_quote_version(quote, payload["version"])
            if (
                payload["signing_confirmation_result"] != "CONFIRMED"
                or not payload["signing_confirmed_at"]
                or not payload["signing_file_id"]
            ):
                raise HttpError(422, "请确认已签单，填写确认时间并上传签单凭证")
            validate_file_reference(
                actor, payload["signing_file_id"], project_id=project.pk, purpose="SIGNING"
            )
            before = quote_snapshot(quote)
            for field in (
                "aidp_project_id",
                "aidp_subproject_id",
                "signing_confirmation_result",
                "signing_confirmed_at",
                "signing_file_id",
            ):
                value = payload[field]
                if field in {"aidp_project_id", "aidp_subproject_id"}:
                    value = (value or "").strip()
                setattr(quote, field, value)
            quote.updated_by = actor
            quote.version += 1
            quote.save()
            record_quote_event(actor, quote, "SIGNING_CONFIRMED", before=before)
            ProjectFlowCommand.objects.create(
                project=project,
                actor=actor,
                operation="SIGNING",
                key=payload["idempotency_key"],
                payload_hash=digest,
            )
            ProjectFlowEvent.objects.update_or_create(
                source_key=f"startup:{project.pk}",
                defaults={
                    "project": project,
                    "actor": actor,
                    "kind": "STARTUP",
                    "status": "PENDING",
                    "attempts": 0,
                },
            )
            enqueue_project_startup(project.pk)
    if not command:
        _advance(project.pk)
    project.refresh_from_db()
    return quotation_result(actor, quote, project)
