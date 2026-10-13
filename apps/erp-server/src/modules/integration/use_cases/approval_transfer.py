"""岗位变动申请实际协议：工作号是 contact，部门/职位为人工绑定的选项文本。"""

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from modules.iam.models import IntegrationAuthorityGrant

from ..feishu.approval_field_mapping import MAPPINGS
from ..feishu.approval_subject import ApprovalSubjectError
from ..models import ApprovalTargetMapping


def transfer_targets(event, grant, person, detail):
    from modules.iam.services import require_integration_operation

    mapping = MAPPINGS["POSITION_TRANSFER"]
    values = {c["id"]: c for c in detail.controls}
    kind = values.get(mapping.fields["application_type"], {})
    if kind.get("type") != "radioV2" or kind.get("value") != "调岗":
        raise ApprovalSubjectError("approval_transfer_kind_unsupported")
    option = kind.get("option")
    if option is not None and (
        not isinstance(option, dict) or option.get("key") != "mtv2118p-f5czx9ec6c6-0"
    ):
        raise ApprovalSubjectError("approval_transfer_kind_unsupported")
    targets = {}
    for field in ("department", "position"):
        control = values.get(mapping.fields[field], {})
        value = control.get("value")
        if (
            control.get("type") != "radioV2"
            or not isinstance(value, str)
            or not value
            or len(value) > 256
        ):
            raise ApprovalSubjectError("approval_target_invalid")
        target = (
            ApprovalTargetMapping.objects.select_related(field)
            .filter(
                config_id=event.config_id,
                approval_code=mapping.approval_code,
                widget_id=mapping.fields[field],
                kind=field.upper(),
                external_value=value,
                is_active=True,
            )
            .first()
        )
        if target is None:
            raise ApprovalSubjectError("approval_target_mapping_required")
        resource = getattr(target, field)
        if resource.company_id != person.company_id or resource.status != "ACTIVE":
            raise ApprovalSubjectError("approval_target_invalid")
        targets[field + "_mapping"] = target
        targets[field + "_mapping_version"] = target.version
    if targets["department_mapping"].department_id != person.organization_id:
        secondary = IntegrationAuthorityGrant.objects.filter(
            principal_id=grant.principal_id,
            app_id=grant.app_id,
            tenant_key=grant.tenant_key,
            company_id=grant.company_id,
            operation="DEPARTMENT_TRANSFER",
            is_active=True,
            valid_until__gt=timezone.now(),
        ).first()
        if secondary is None:
            raise PermissionDenied
        require_integration_operation(
            principal_user_id=grant.principal_id,
            app_id=grant.app_id,
            tenant_key=grant.tenant_key,
            company_id=grant.company_id,
            operation="DEPARTMENT_TRANSFER",
            expected_version=secondary.version,
        )
        targets.update(
            department_authority=secondary, department_authority_version=secondary.version
        )
    return targets
