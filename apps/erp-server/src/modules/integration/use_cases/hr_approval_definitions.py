"""Read-only catalog verified using the company HR app on 2026-11-18."""

from dataclasses import dataclass
from datetime import datetime

from ..dto.approval_display import ApprovalType
from ..dto.hr_approval_definitions import (
    ApprovalRecordsStatus,
    HRApprovalCategory,
    HRApprovalDefinition,
    HRApprovalDefinitions,
)
from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
from ..feishu.outing import OUTING_CODE
from .approval_display_access import approval_read_scopes, display_configs, outing_configs
from .outing_approval import local_configs


@dataclass(frozen=True, slots=True)
class Definition:
    category: HRApprovalCategory
    name: str
    approval_code: str | None = None
    schema_sha256: str | None = None
    verified_at: datetime | None = None
    query_type: ApprovalType | None = None


# Verified Approval Codes and schema hashes are internal metadata, outside the API projection.
DEFINITIONS = (
    Definition(
        "OUTING_REQUEST",
        "外出申请",
        approval_code=OUTING_CODE,
        schema_sha256="2de1a1926dd08a71e4d64c51fb43130d0aa870b9ecd374e8533fd312a32fce5b",
        verified_at=datetime.fromisoformat("2026-11-18T11:45:51.078206+08:00"),
    ),
    # 2026-11-27 用人事应用只读读取确认：definitionCode 与 15 个控件已核实（ACTIVE）。
    # 表单没有「被变更人员」控件，只能本人对自己发起变更，身份从提交人反查。
    Definition(
        "PERSONAL_INFO_CHANGE",
        "主库个人信息变更申请/提交",
        approval_code="8E839A6D-2FCF-4DA5-9AB3-642E595C590D",
        verified_at=datetime.fromisoformat("2026-11-27T11:40:00+08:00"),
        query_type="PERSONAL_INFO_CHANGE",
    ),
    Definition(
        "BUSINESS_TRIP",
        "出差申请",
        approval_code="983AE0B1-8BD9-47D8-85CA-C9CE7C8CA119",
        schema_sha256="35b85f28267c0bd1e505e4eaf6cf8363ffc2a803d2f04d82713bd6b74e9847a0",
        verified_at=datetime.fromisoformat("2026-11-18T11:49:10.767100+08:00"),
        query_type="BUSINESS_TRIP",
    ),
    Definition(
        "SALARY_ADJUSTMENT",
        "薪资变动审批",
        approval_code="0E7CBCF2-DDE3-4E99-BF95-0349160D0920",
        schema_sha256="81776f9e3664f4868a77f8155a1b55483b78a63e21b2f39e1e174008fcde0fa5",
        verified_at=datetime.fromisoformat("2026-11-18T11:45:51.078206+08:00"),
        query_type="SALARY_ADJUSTMENT",
    ),
    Definition(
        "POSITION_TRANSFER",
        "岗位变动申请",
        approval_code="BAAD6E8C-6B51-4F1A-A32D-A91499D2AC4F",
        schema_sha256="c3340ce7d447fd6890ca58a0505af9a43f6d0cd9a8bc2372b3f77ed6690fde42",
        verified_at=datetime.fromisoformat("2026-11-18T11:45:51.078206+08:00"),
        query_type="POSITION_TRANSFER",
    ),
    Definition(
        "PROBATION_CONVERSION",
        "转正申请",
        approval_code="0A06E29E-2F0D-4BB0-9C5C-95308D9AAF32",
        schema_sha256="0a5096fc53f17d9e1e301d469d7828fc24e9cc8c6521605db3314e159ef082b1",
        verified_at=datetime.fromisoformat("2026-11-18T11:45:51.078206+08:00"),
        query_type="PROBATION_CONVERSION",
    ),
    Definition(
        "REMOTE_WORK",
        "居家办公申请",
        approval_code="DB1DF768-960A-4931-8AD7-9B33C330B5CC",
        schema_sha256="4578539cc39d4017b566741c74e935ba2631845d70fa1b2f74ef7284524b12ed",
        verified_at=datetime.fromisoformat("2026-11-18T11:49:10.767100+08:00"),
        query_type="REMOTE_WORK",
    ),
    Definition(
        "RESIGNATION",
        "离职申请",
        approval_code="852C591F-D3AB-44A3-B5ED-411136B5E9C7",
        schema_sha256="fcab293964509825b2233768fa0b1df4ebbaab28fc86f7bfdbd637ccbca07029",
        verified_at=datetime.fromisoformat("2026-11-18T11:45:51.078206+08:00"),
        query_type="RESIGNATION",
    ),
    # 2026-11-27 用人事应用只读读取确认：definitionCode 与控件组已核实（ACTIVE）。
    # 请假、加班属于飞书「考勤」分组，不是人事分组，但按用户要求并入人事审批入口。
    Definition(
        "LEAVE_REQUEST",
        "请假申请",
        approval_code="59E7C88A-6870-46BF-8878-2E69FAFFA051",
        verified_at=datetime.fromisoformat("2026-11-27T12:20:00+08:00"),
        query_type="LEAVE",
    ),
    Definition(
        "OVERTIME_REQUEST",
        "加班申请",
        approval_code="214C10E9-AB5F-468B-A051-380822E7B99D",
        verified_at=datetime.fromisoformat("2026-11-27T12:20:00+08:00"),
        query_type="OVERTIME",
    ),
)


def _records_status(definition, source_available) -> ApprovalRecordsStatus:
    if definition.approval_code is None:
        return "PAUSED"
    if definition.query_type is None:
        return "PENDING"
    mapping = DISPLAY_MAPPINGS.get(definition.query_type)
    if source_available and mapping and mapping.approval_code:
        return "SUPPORTED"
    return "UNAVAILABLE"


_REASONS = {
    "SUPPORTED": (
        "records_query_supported",
        "可以查询当前账号有权查看的审批记录。",
    ),
    "PENDING": ("records_not_connected", "飞书表单定义及字段已核实。"),
    "PAUSED": ("definition_verification_paused", "正式审批标识待核实。"),
    "UNAVAILABLE": (
        "approval_source_unavailable",
        "请管理员核对人事应用和读取配置。",
    ),
}


def hr_approval_definitions(actor) -> HRApprovalDefinitions:
    approval_read_scopes(actor)
    # Use the same tenant and app scope as the existing readers, including approved history.
    source_available = display_configs().exists()
    hr_source_available = outing_configs().exists()
    items = []
    for definition in DEFINITIONS:
        if definition.category == "OUTING_REQUEST":
            records_status = (
                "SUPPORTED" if hr_source_available or local_configs().exists() else "UNAVAILABLE"
            )
        elif definition.category in {"LEAVE_REQUEST", "OVERTIME_REQUEST"}:
            records_status = _records_status(definition, hr_source_available)
        else:
            records_status = _records_status(definition, source_available)
        reason_code, reason_text = _REASONS[records_status]
        items.append(
            HRApprovalDefinition(
                category=definition.category,
                name=definition.name,
                route=f"/hr-approvals/types/{definition.category}",
                definition_status="VERIFIED" if definition.verified_at else "PENDING",
                records_status=records_status,
                records_query_type=definition.query_type if records_status == "SUPPORTED" else None,
                can_read_records=records_status == "SUPPORTED",
                reason_code=reason_code,
                reason_text=reason_text,
                verified_at=definition.verified_at,
            )
        )
    return HRApprovalDefinitions(items=items)
