"""The external read projection and local draft acceptance share no HR execution authority."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import DEFAULT_DB_ALIAS, transaction
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Substr
from django.http import Http404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity

from ..feishu.approval_client import ApprovalReadError
from ..feishu.apps import business_app, login_app
from ..feishu.outing import OUTING_CODE, OUTING_CODES, draft_outing_form
from ..models import ApprovalDisplayMetadata, FeishuPersonMapping, FeishuSyncConfig
from .approval_display_access import (
    approval_read_scopes,
    bound_metadata,
    current_event,
    display_events,
    full_scope,
    outing_configs,
)
from .approval_display_latest import latest_outing_ids
from .approval_display_sync import sync_outing_approval_instances as read_outing_instances
from .approval_inbox import scoped_digest

LOCAL_APP = "mmos-local-outing"
RETRY = "integration.configure_hr_approvals"


def sync_outing_approvals(actor):
    """Explicit read refresh for official outing records, without submit/write authority."""
    _scope(actor)
    try:
        return read_outing_instances()
    except ApprovalReadError as exc:
        raise HttpError(503, "飞书外出审批读取暂不可用，请检查应用、租户和同步配置。") from exc


def local_configs():
    # Local-only, opt-in, and with a reserved app ID this profile cannot send to Feishu.
    db = settings.DATABASES[DEFAULT_DB_ALIAS]
    if (
        not getattr(settings, "FEISHU_OUTING_LOCAL_ENABLED", False)
        or not settings.DEBUG
        or db.get("HOST") not in {"localhost", "127.0.0.1", "::1"}
        or len(settings.FEISHU_ALLOWED_TENANT_KEYS) != 1
    ):
        return FeishuSyncConfig.objects.none()
    return FeishuSyncConfig.objects.filter(
        app_id=LOCAL_APP,
        tenant__tenant_key=LOCAL_APP,
        tenant__status="ACTIVE",
        read_enabled=True,
        approval_enabled=False,
        writeback_enabled=False,
        company__organization_type="COMPANY",
        company__status="ACTIVE",
        company__company_id__isnull=True,
        company__parent_id__isnull=True,
    )


def _scope(actor):
    approvals, people = approval_read_scopes(actor)
    if not approvals.has_grant or not people.has_grant:
        raise PermissionDenied
    return Person.objects.filter(approvals.people_filter(), people.people_filter()), (
        full_scope(approvals) and full_scope(people)
    )


def _can_retry(actor, full, *, enforce=False):
    from modules.iam.services import require_sync_operation

    if full:
        try:
            require_sync_operation(actor, RETRY)
            return True
        except PermissionDenied:
            pass
    if enforce:
        raise PermissionDenied
    return False


def _events():
    return display_events(include_outing=True).filter(approval_code__in=OUTING_CODES)


def _records(people, full, *, latest_ids=None):
    if latest_ids is None:
        latest_ids = latest_outing_ids()
    newer = _events().filter(
        Q(event_version__gt=OuterRef("source_event__event_version"))
        | Q(
            event_version=OuterRef("source_event__event_version"),
            pk__gt=OuterRef("source_event_id"),
        ),
        config_id=OuterRef("config_id"),
        instance_code=OuterRef("instance_code"),
    )
    # Match the exact latest source event and revocable config version. Unbound
    # records may be monitored by full-scope HR but have no readable form until bound.
    official = (
        ApprovalDisplayMetadata.objects.filter(
            config__in=outing_configs(),
            config_version=F("config__version"),
            approval_code__in=OUTING_CODES,
            source_event__in=_events().filter(pk__in=latest_ids),
        ).filter(~Exists(newer))
        if latest_ids
        else ApprovalDisplayMetadata.objects.none()
    )
    in_scope = bound_metadata().filter(person_mapping__person_id__in=people.values("pk"))
    officials = Q(pk__in=official.values("pk"))
    if not full:
        officials &= Q(pk__in=in_scope.values("pk"))
    local = (
        Q(person_mapping__person__company_id=F("config__company_id"))
        | Q(person_mapping__person__company_id__isnull=True)
    ) & Q(
        config__in=local_configs(),
        config_version=F("config__version"),
        approval_code=OUTING_CODE,
        source_event__isnull=True,
        status__in=["LOCAL_RECORDED", "LOCAL_FAILED"],
        person_mapping__person_id__in=people.values("pk"),
        person_mapping__version=F("mapping_version"),
        person_mapping__tenant_id=F("config__tenant_id"),
        person_mapping__app_id=LOCAL_APP,
        person_mapping__person__person_type="INTERNAL",
        person_mapping__employee_no_snapshot=F("person_mapping__person__employee_no"),
    )
    return (
        ApprovalDisplayMetadata.objects.filter(officials | local)
        .annotate(readable=Exists(in_scope.filter(pk=OuterRef("pk"))))
        .select_related("config", "person_mapping__person")
    )


def _record(row, can_retry, *, detail=False):
    local = row.config.app_id == LOCAL_APP
    readable = local or row.readable
    form = row.outing_fields if readable and row.status in {"READ", "LOCAL_RECORDED"} else {}
    result = dict(
        id=row.pk,
        source="LOCAL_TEST" if local else "FEISHU",
        status=row.status,
        feishu_status=form.get("feishu_status"),
        serial_number=row.serial_number if readable else None,
        applicant=row.person_mapping.person.name if readable else None,
        updated_at=row.updated_at,
        start_at=form.get("start_at"),
        end_at=form.get("end_at"),
        duration_hours=form.get("duration_hours"),
        can_retry=can_retry and not local and row.status == "FAILED",
    )
    if detail:
        result["form"] = form or None
    return result


def _local_identity(actor, people):
    from modules.iam.services import active_person_id

    if not local_configs().exists():
        enabled = getattr(settings, "FEISHU_OUTING_LOCAL_ENABLED", False) and settings.DEBUG
        return ("NOT_CONFIGURED" if enabled else "DISABLED"), None, None
    person = people.filter(
        pk=active_person_id(actor), person_type="INTERNAL", status="ACTIVE"
    ).first()
    if not person:
        return "IDENTITY_REQUIRED", None, None
    configs = (
        local_configs()
        if person.company_id is None
        else local_configs().filter(company_id=person.company_id)
    )
    config = configs.select_related("tenant").first()
    if not config:
        return "NOT_CONFIGURED", None, None
    logged_in = FeishuIdentity.objects.filter(
        user=actor,
        app_id=login_app().app_id,
        tenant_key=settings.FEISHU_ALLOWED_TENANT_KEYS[0],
        employee_no=person.employee_no,
        is_active=True,
        open_id__regex=r"^ou_[a-zA-Z0-9_-]{1,125}$",
    ).exists()
    mapping = (
        FeishuPersonMapping.objects.filter(
            app_id=LOCAL_APP,
            tenant=config.tenant,
            person=person,
            employee_no_snapshot=person.employee_no,
            open_id__regex=r"^ou_local_[a-zA-Z0-9_-]{1,119}$",
        )
        .select_related("person")
        .first()
    )
    if not logged_in or not mapping:
        return "IDENTITY_REQUIRED", None, None
    return "READY", config, mapping


def _feishu_readiness():
    """Expose the first blocking configuration reason without exposing credentials."""
    app = business_app("hr")
    if settings.FEISHU_APPROVAL_APP_PROFILE != "hr":
        return "PROFILE_NOT_HR"
    if not app.app_id or not app.app_secret:
        return "APP_NOT_CONFIGURED"
    if len(settings.FEISHU_ALLOWED_TENANT_KEYS) != 1:
        return "TENANT_NOT_CONFIGURED"
    if (
        not outing_configs()
        .filter(
            read_enabled=True,
            tenant__status="ACTIVE",
        )
        .exists()
    ):
        return "SYNC_CONFIG_NOT_READY"
    return "READY"


def outing_page(
    actor,
    *,
    offset,
    limit,
    q="",
    feishu_status=None,
    status=None,
    occurred_from=None,
    occurred_to=None,
):
    from modules.iam.services import read_scope

    with read_scope():
        return _outing_page(
            actor,
            offset=offset,
            limit=limit,
            q=q,
            feishu_status=feishu_status,
            status=status,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
        )


def _outing_page(
    actor,
    *,
    offset,
    limit,
    q="",
    feishu_status=None,
    status=None,
    occurred_from=None,
    occurred_to=None,
):
    if occurred_from and occurred_to and occurred_from > occurred_to:
        raise HttpError(422, "外出开始日期不能晚于结束日期")
    people, full = _scope(actor)
    # Evaluate actor authorization and local identity before the WITH RECURSIVE seek
    # so all IAM checks reuse the same memoized read scope.
    can_retry = _can_retry(actor, full)
    local_status = _local_identity(actor, people)[0]
    latest_ids = latest_outing_ids()
    rows = _records(people, full, latest_ids=latest_ids).order_by("-updated_at", "-pk")
    if status:
        rows = rows.filter(status=status)
    if feishu_status:
        rows = rows.filter(
            status__in=["READ", "LOCAL_RECORDED"], outing_fields__feishu_status=feishu_status
        )
        if not full:
            rows = rows.filter(readable=True)
    if occurred_from or occurred_to:
        rows = (
            rows.filter(status__in=["READ", "LOCAL_RECORDED"])
            .filter(Q(readable=True) | Q(config__app_id=LOCAL_APP))
            .annotate(
                start_day=Substr(KeyTextTransform("start_at", "outing_fields"), 1, 10),
                end_day=Substr(KeyTextTransform("end_at", "outing_fields"), 1, 10),
            )
        )
        if occurred_from:
            rows = rows.filter(end_day__gte=occurred_from.isoformat())
        if occurred_to:
            rows = rows.filter(start_day__lte=occurred_to.isoformat())
    q = (q or "").strip()
    if q:
        q_filter = Q(serial_number__icontains=q) | Q(person_mapping__person__name__icontains=q)
        rows = rows.filter(q_filter).filter(Q(readable=True) | Q(config__app_id=LOCAL_APP))
    readiness = _feishu_readiness()
    config = readiness == "READY"
    # Only full-scope HR may learn about yet-unbound receipts.
    pending = (
        config
        and full
        and bool(latest_ids)
        and _events()
        .filter(
            pk__in=latest_ids,
        )
        .filter(
            ~Exists(
                ApprovalDisplayMetadata.objects.filter(
                    source_event_id=OuterRef("pk"),
                    config_version=OuterRef("config__version"),
                )
            ),
            ~Exists(
                _events()
                .filter(
                    config_id=OuterRef("config_id"),
                    instance_code=OuterRef("instance_code"),
                )
                .filter(
                    Q(event_version__gt=OuterRef("event_version"))
                    | Q(
                        event_version=OuterRef("event_version"),
                        pk__gt=OuterRef("pk"),
                    )
                )
            ),
        )
        .exists()
    )
    return dict(
        items=[_record(row, can_retry) for row in rows[offset : offset + limit]],
        count=rows.count(),
        feishu_configured=config,
        feishu_readiness=readiness,
        official_submission_enabled=config and settings.FEISHU_OUTING_SUBMIT_ENABLED,
        observation_enabled=config and settings.FEISHU_APPROVAL_WEBSOCKET_ENABLED,
        feishu_pending_reads=pending,
        local_status=local_status,
    )


def outing_detail(actor, record_id):
    from modules.iam.services import read_scope

    with read_scope():
        people, full = _scope(actor)
        can_retry = _can_retry(actor, full)
        row = _records(people, full).filter(pk=record_id).first()
        if not row:
            raise Http404
        return _record(row, can_retry, detail=True)


def retry_outing_read(actor, record_id):
    people, full = _scope(actor)
    _can_retry(actor, full, enforce=True)
    row = _records(people, full).exclude(config__app_id=LOCAL_APP).filter(pk=record_id).first()
    if not row:
        raise Http404
    from ..tasks import enrich_approval_display_task

    with transaction.atomic():
        # Same lock order as projection enrichment.
        event = current_event(row.source_event_id, lock=True, include_outing=True)
        if not event or event.approval_code not in OUTING_CODES:
            raise Http404
        row = ApprovalDisplayMetadata.objects.select_for_update().get(pk=record_id)
        if (
            row.source_event_id != event.pk
            or row.config_version != event.config.version
            or row.status != "FAILED"
            or (row.lease_until and row.lease_until > timezone.now())
        ):
            raise HttpError(409, "读取状态已变化，请刷新后再试。")
        _can_retry(actor, _scope(actor)[1], enforce=True)
        row.attempt_count, row.error_code, row.status = 0, "", "NOT_READ"
        row.save(update_fields=["attempt_count", "error_code", "status", "updated_at"])
        transaction.on_commit(lambda: enrich_approval_display_task.delay(event.pk), robust=True)
    return {"accepted": True}


@sensitive_variables()
def _draft(actor, data):
    people, _ = _scope(actor)
    status, config, mapping = _local_identity(actor, people)
    if status != "READY":
        raise HttpError(409, "需要启用本地测试配置，并核对当前账号的人事与飞书身份绑定。")
    try:
        form, fields = draft_outing_form(data)
        fields.pop("outing_type")
    except (ValueError, OverflowError):
        raise HttpError(422, "请填写有效的起止时间、外出事由，时长按小时计算。") from None
    return config, mapping, form, fields


def preview_outing(actor, data):
    _, mapping, _, fields = _draft(actor, data)
    return dict(applicant=mapping.person.name, **fields)


class LocalOutingUnavailable(Exception):
    """A retryable rejection from the isolated adapter before acceptance."""


@sensitive_variables()
def _accept_local(config, request):
    """Pure local validation; no network client, token, or queued external write."""
    if config.app_id != LOCAL_APP or request["approval_code"] != OUTING_CODE:
        raise LocalOutingUnavailable
    if not request["open_id"].startswith("ou_local_") or not request["uuid"]:
        raise LocalOutingUnavailable
    if request["form"][0]["type"] != "outGroup":
        raise LocalOutingUnavailable


@sensitive_variables()
def submit_outing(actor, data):
    config, mapping, form, fields = _draft(actor, data)
    instance_code = "local-outing:" + scoped_digest(actor.pk, str(data["request_id"]))
    with transaction.atomic():
        # Config first, then fresh rights and binding, then the idempotent local receipt.
        FeishuSyncConfig.objects.select_for_update().get(pk=config.pk)
        current, mapping, form, fields = _draft(actor, data)
        if current.pk != config.pk:
            raise HttpError(409, "本地申请配置已变化，请重新核对。")
        row, created = ApprovalDisplayMetadata.objects.select_for_update().get_or_create(
            config=current,
            instance_code=instance_code,
            defaults=dict(
                config_version=current.version,
                approval_code=OUTING_CODE,
                person_mapping=mapping,
                mapping_version=mapping.version,
                status="LOCAL_FAILED",
                outing_fields=fields,
            ),
        )
        if not created and (
            row.approval_code != OUTING_CODE
            or row.source_event_id is not None
            or row.config_version != current.version
            or row.person_mapping_id != mapping.pk
            or row.mapping_version != mapping.version
            or row.outing_fields != fields
        ):
            raise HttpError(409, "本次提交编号已绑定另一份申请或旧配置，请重新核对。")
        if row.status != "LOCAL_RECORDED" and row.attempt_count < 4:
            request = dict(
                approval_code=OUTING_CODE,
                open_id=mapping.open_id,
                uuid=str(data["request_id"]),
                form=form,
            )
            try:
                _accept_local(current, request)
            except LocalOutingUnavailable:
                row.attempt_count += 1
            else:
                row.status, row.read_at = "LOCAL_RECORDED", timezone.now()
            row.save(update_fields=["attempt_count", "status", "read_at", "updated_at"])
        return {
            "id": row.pk,
            "status": row.status,
            "retryable": row.status == "LOCAL_FAILED" and row.attempt_count < 4,
        }
