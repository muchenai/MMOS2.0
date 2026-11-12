"""HR 自行核验持久化技术证据与受限主体，不信任调用方声明。"""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from modules.integration.models import ApprovalEvidence


def verified_evidence(evidence_id):
    from modules.iam.services import require_integration_operation

    if (
        type(evidence_id) is not int
        or evidence_id < 1
        or not settings.FEISHU_APPROVAL_PROCESSING_ENABLED
    ):
        raise PermissionDenied
    evidence = ApprovalEvidence.objects.select_related(
        "event__config__tenant", "authority", "person_mapping", "person"
    ).get(pk=evidence_id)
    event, authority, mapping = evidence.event, evidence.authority, evidence.person_mapping
    config = event.config
    if (
        event.provider != "FEISHU_APPROVAL_V1"
        or event.verified_at is None
        or event.status != "PROCESSING"
        or not event.worker_token
        or not event.lease_until
        or event.lease_until <= timezone.now()
        or not config
        or config.version != event.config_version
        or config.tenant.status != "ACTIVE"
        or (event.app_id, event.tenant_id) != (config.app_id, config.tenant_id)
        or not 0 <= (timezone.now() - evidence.checked_at).total_seconds() <= 60
        or evidence.person.company_id != config.company_id
        or mapping.person_id != evidence.person_id
        or mapping.version != evidence.mapping_version
        or (mapping.app_id, mapping.tenant_id) != (event.app_id, event.tenant_id)
        or mapping.employee_no_snapshot != evidence.person.employee_no
        or authority.operation != evidence.change_type
        or (authority.app_id, authority.tenant_key, authority.company_id)
        != (event.app_id, config.tenant.tenant_key, config.company_id)
    ):
        raise PermissionDenied
    if event.transport == "API_CONFIRMED":
        from modules.integration.services import verify_approval_execution_event

        verify_approval_execution_event(event.pk)
    elif (
        event.transport == "SDK_WEBSOCKET"
        or not config.approval_enabled
        or config.authority_mode != "ERP"
    ):
        raise PermissionDenied
    actor = require_integration_operation(
        principal_user_id=authority.principal_id,
        app_id=event.app_id,
        tenant_key=config.tenant.tenant_key,
        company_id=config.company_id,
        operation=evidence.change_type,
        expected_version=evidence.authority_version,
    )
    if evidence.change_type == "POSITION_TRANSFER":
        for kind in ("department", "position"):
            target = getattr(evidence, kind + "_mapping")
            if (
                target is None
                or not target.is_active
                or target.version != getattr(evidence, kind + "_mapping_version")
                or target.config_id != config.pk
                or target.approval_code != event.approval_code
                or target.kind != kind.upper()
            ):
                raise PermissionDenied
        if evidence.department_mapping.department_id != evidence.person.organization_id:
            secondary = evidence.department_authority
            if secondary is None or secondary.principal_id != actor.pk:
                raise PermissionDenied
            require_integration_operation(
                principal_user_id=actor.pk,
                app_id=event.app_id,
                tenant_key=config.tenant.tenant_key,
                company_id=config.company_id,
                operation="DEPARTMENT_TRANSFER",
                expected_version=evidence.department_authority_version,
            )
    if (
        evidence.change_type == "WORK_LOCATION_CHANGE"
        and evidence.approval_status == "APPROVED"
        and not evidence.reverted
    ):
        target = evidence.work_location_mapping
        if (
            target is None
            or target.kind != "WORK_LOCATION"
            or not target.is_active
            or target.version != evidence.work_location_mapping_version
            or target.config_id != config.pk
            or target.approval_code != event.approval_code
            or target.widget_id != "widget17917966018810001"
        ):
            raise PermissionDenied
    return evidence, actor
