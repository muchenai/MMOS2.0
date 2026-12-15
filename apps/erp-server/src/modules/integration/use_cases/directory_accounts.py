"""独立账号预览/确认：只用结构化映射，绝不读取历史 JSON 人员输入。"""

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit
from modules.hr.models import Person
from modules.iam.types import DirectoryAccountCommand
from modules.organization.services import lock_structure_mutation

from ..dto.directory_accounts import DirectoryAccountConfirmInput, DirectoryAccountSelection
from ..models import DirectoryAccountConfirmation, DirectoryAccountEntry, FeishuPersonMapping
from .avatars import queue_person_avatars
from .directory_fingerprint import digest, master_digest, revision
from .sync_access import object_scope, structured_batches, sync_context
from .sync_state import _require_version


def _source(actor, batch_id, person_ids):
    context = sync_context(actor, "iam.provision_directory_accounts")
    batch = get_object_or_404(
        structured_batches().select_related("config__tenant"),
        pk=batch_id,
        direction="INBOUND",
        status="SUCCEEDED",
    )
    people = Person.objects.filter(company=batch.config.company)
    for code in ("iam.provision_directory_accounts", "hr.view_people", "integration.view_sync"):
        people = people.filter(object_scope(context, code).people_filter())
    source_ids = (
        batch.sync_items.filter(entity_kind="PERSON")
        .filter(Q(status="SUCCEEDED") | Q(status="SKIPPED", classification="UNCHANGED"))
        .values("person_id")
    )
    people = people.filter(pk__in=person_ids).filter(pk__in=source_ids)
    rows = list(people.order_by("pk"))
    if len(rows) != len(person_ids):
        raise Http404
    mappings = (
        FeishuPersonMapping.objects.filter(
            app_id=batch.app_id, tenant=batch.tenant, person__in=rows
        )
        .select_related("tenant", "person")
        .order_by("person_id")
    )
    mappings = list(mappings)
    if len(mappings) != len(rows):
        raise HttpError(409, "人员稳定映射缺失，请先核实映射")
    return batch, mappings


def _preview(actor, batch, mappings):
    from modules.iam import services as iam

    results = [
        iam.directory_account_readiness(actor, person_id=m.person_id, mapping_id=m.pk)
        for m in mappings
    ]
    fingerprint = digest(
        dict(
            batch_id=batch.pk,
            batch_version=batch.version,
            actor_id=actor.pk,
            config_version=batch.config.version,
            authority=batch.config.authority_mode,
            app_id=batch.app_id,
            tenant_key=batch.tenant_key,
            revision=revision(),
            master=master_digest(batch.config),
            results=results,
        )
    )
    enabled = settings.FEISHU_DIRECTORY_ACCOUNTS_ENABLED
    return dict(
        batch_id=batch.pk,
        version=batch.version,
        preview_digest=fingerprint,
        execution_enabled=enabled,
        can_confirm=enabled
        and any(r["status"] == "ELIGIBLE" for r in results)
        and all(r["status"] != "CONFLICT" for r in results),
        items=[
            dict(
                person_id=m.person_id,
                employee_no=m.person.employee_no,
                name=m.person.name,
                status=r["status"],
            )
            for m, r in zip(mappings, results, strict=True)
        ],
    )


@transaction.atomic
def preview_directory_accounts(actor, batch_id, payload):
    data = validated(DirectoryAccountSelection, payload)
    lock_structure_mutation()
    batch, mappings = _source(actor, batch_id, data["person_ids"])
    return _preview(actor, batch, mappings)


def _result(confirmation, *, replayed):
    receipts = list(confirmation.entries.select_related("receipt"))
    return dict(
        confirmation_id=confirmation.pk,
        accounts_created=sum(e.receipt.account_created for e in receipts),
        identities_bound=sum(e.receipt.identity_created for e in receipts),
        people_linked=sum(e.receipt.link_created for e in receipts),
        ready=len(receipts),
        replayed=replayed,
    )


@transaction.atomic
def provision_directory_accounts(actor, batch_id, payload):
    from modules.iam import services as iam

    data = validated(DirectoryAccountConfirmInput, payload)
    lock_structure_mutation()
    batch, mappings = _source(actor, batch_id, data["person_ids"])
    if not settings.FEISHU_DIRECTORY_ACCOUNTS_ENABLED:
        raise HttpError(503, "独立账号开通尚未开放")
    request_hash = digest(dict(actor_id=actor.pk, batch_id=batch.pk, **data))
    previous = DirectoryAccountConfirmation.objects.filter(
        actor=actor, request_key=data["idempotency_key"]
    ).first()
    if previous:
        if previous.request_digest != request_hash:
            raise HttpError(409, "账号确认幂等键已用于其他请求")
        return _result(previous, replayed=True)
    _require_version(batch, data["expected_version"])
    current = _preview(actor, batch, mappings)
    if current["preview_digest"] != data["preview_digest"] or not current["can_confirm"]:
        raise HttpError(409, "账号确认依据已变化或存在冲突，请重新预览")
    confirmation = DirectoryAccountConfirmation.objects.create(
        batch=batch,
        actor=actor,
        request_key=data["idempotency_key"],
        request_digest=request_hash,
        preview_digest=data["preview_digest"],
    )
    for mapping in mappings:
        receipt = iam.provision_directory_account(
            actor,
            DirectoryAccountCommand(
                company_id=batch.config.company_id,
                person_id=mapping.person_id,
                assignment_version=mapping.person.assignment_version,
                mapping_id=mapping.pk,
                mapping_version=mapping.version,
                idempotency_key=f"account-confirm:{confirmation.pk}:{mapping.person_id}",
            ),
        )
        DirectoryAccountEntry.objects.create(confirmation=confirmation, receipt=receipt)
    result = _result(confirmation, replayed=False)
    queue_person_avatars([mapping.person_id for mapping in mappings])
    audit.record_business_operation(
        actor=actor,
        action="directory_accounts.confirmed",
        object_type="directory_account_confirmation",
        object_id=confirmation.pk,
        after={key: value for key, value in result.items() if key != "replayed"},
    )
    return result
