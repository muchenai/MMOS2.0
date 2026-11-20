"""Applicant and live route verification for the existing company outing definition."""

from dataclasses import dataclass

from django.core.exceptions import PermissionDenied
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.iam.models import FeishuIdentity

from ..feishu.approval_client import ApprovalReadError, _identifier
from ..feishu.apps import login_app
from ..feishu.outing import OUTING_CODE, OUTING_TYPE
from ..feishu.outing_pilot import DEFINITION_REQUIRED, _outing_option, definition_fingerprint
from ..models import FeishuPersonMapping
from .approval_display_access import outing_configs
from .approval_inbox import scoped_digest
from .outing_approval import _scope

OPERATION = "integration.submit_outing_approval"


@dataclass(frozen=True)
class OutingDefinition:
    code: str = OUTING_CODE


def _mappings(config):
    return (
        FeishuPersonMapping.objects.filter(
            app_id=config.app_id,
            tenant_id=config.tenant_id,
            person__company_id=config.company_id,
            person__status="ACTIVE",
            person__person_type="INTERNAL",
            open_id__regex=r"^ou_[a-zA-Z0-9_-]{1,125}$",
        )
        .exclude(person__employment_status="LEFT")
        .select_related("person")
    )


def official_outing_context(actor):
    from django.db.models import F

    from modules.iam.services import active_person_id, require_business_permission

    require_business_permission(actor, OPERATION)
    people, _ = _scope(actor)
    config = outing_configs().select_related("tenant").first()
    if config is None:
        return None
    person_id = active_person_id(actor)
    if not person_id:
        return None
    if not people.filter(pk=person_id).exists():
        raise PermissionDenied
    applicant = (
        _mappings(config)
        .filter(
            person_id=person_id,
            employee_no_snapshot=F("person__employee_no"),
        )
        .first()
    )
    if (
        not applicant
        or not FeishuIdentity.objects.filter(
            app_id=login_app().app_id,
            user=actor,
            tenant_key=config.tenant.tenant_key,
            is_active=True,
            employee_no=applicant.employee_no_snapshot,
            open_id__regex=r"^ou_[a-zA-Z0-9_-]{1,125}$",
        ).exists()
    ):
        return None
    digest = scoped_digest(
        config.pk,
        config.version,
        OUTING_CODE,
        applicant.pk,
        applicant.version,
        applicant.employee_no_snapshot,
        applicant.open_id,
    )
    return OutingDefinition(), config, applicant, None, digest


def _allowed_viewers(definition, applicant):
    viewers = definition["viewers"]
    if (
        not isinstance(viewers, list)
        or not viewers
        or any(not isinstance(view, dict) for view in viewers)
    ):
        return False
    return any(
        view.get("type") == "TENANT"
        or view.get("type") == "USER"
        and (view.get("user_id") or view.get("id")) == applicant
        for view in viewers
    )


@sensitive_variables()
def official_outing_route(adapter, context, draft, choices):
    """Ask Feishu which conditional branch is active before allowing any selection."""
    profile, config, applicant, _, _ = context
    definition = adapter.read_definition(profile.code)
    try:
        if (
            not isinstance(definition, dict)
            or definition.get("status") != "ACTIVE"
            or definition.get("is_external") not in (None, False)
            or definition.get("approval_name") != "外出申请"
        ):
            raise ValueError
        if not _allowed_viewers(definition, applicant.open_id):
            raise PermissionDenied
        option = _outing_option(definition)
        if option != OUTING_TYPE:
            raise ValueError
        fingerprint = definition_fingerprint(definition)
        nodes = {_identifier(raw["node_id"]): raw for raw in definition["node_list"]}
        if len(nodes) != len(definition["node_list"]):
            raise ValueError
        preview = adapter.preview_outing(applicant.open_id, draft, option)
        if not preview or len(preview) > 200:
            raise ValueError
        active = {}
        for raw in preview:
            node_id = _identifier(raw["node_id"])
            if node_id in active or node_id not in nodes:
                raise ValueError
            active[node_id] = raw
        required = {}
        targets = []
        for node_id, raw in active.items():
            node = nodes[node_id]
            if (raw.get("is_approver_type_free") is True) != (node.get("need_approver") is True):
                raise ValueError
            if node.get("need_approver") is not True:
                continue
            key = _identifier(node.get("custom_node_id") or node_id)
            name = raw.get("node_name") or node.get("name") or "审批节点"
            if key in required or not isinstance(name, str) or len(name) > 128:
                raise ValueError
            if node.get("approver_chosen_multi") is not False:
                raise ValueError
            ranges = node.get("approver_chosen_range")
            if (
                not isinstance(ranges, list)
                or not ranges
                or any(item.get("approver_range_type") not in {0, 2} for item in ranges)
            ):
                raise ValueError
            required[key] = (name, ranges)
        extras = set(choices) - required.keys()
        if extras:
            raise HttpError(422, "当前审批分支不包含所选节点，请重新预览。")
        participants = []
        selections = []
        for key, (name, ranges) in required.items():
            person_name = None
            if key in choices:
                selected = (
                    _mappings(config)
                    .filter(
                        employee_no_snapshot=choices[key],
                        person__employee_no=choices[key],
                    )
                    .first()
                )
                if not selected or not any(
                    rule["approver_range_type"] == 0
                    or selected.open_id in rule.get("approver_range_ids", [])
                    for rule in ranges
                ):
                    raise HttpError(422, "该工号不在当前节点可选的审批人范围内。")
                targets.append({"key": key, "value": [selected.open_id]})
                participants.append((key, selected.pk, selected.version))
                person_name = selected.person.name
            selections.append({"key": key, "name": name, "selected_name": person_name})
        digest = scoped_digest(
            fingerprint,
            list(active),
            sorted(participants),
        )
        return option, targets, selections, digest
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        raise ApprovalReadError(DEFINITION_REQUIRED) from None
