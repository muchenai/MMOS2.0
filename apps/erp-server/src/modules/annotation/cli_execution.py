"""Phase 1 CLI adapter for project execution (subprojects, scheduling, personnel, contracts)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import date
from io import BytesIO
from typing import Annotated, Literal

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    IdInput,
    OffsetPageInput,
    ProjectIdInput,
    ProjectPageInput,
    SearchPageInput,
    download_spec,
    facts_digest,
    list_output,
    paged_output,
    read_spec,
    strict_input_from,
    to_json_safe,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.organization.services import lock_structure_mutation

from .contract_api import (
    ContractArchivedAttachment,
    ContractDetail,
    ContractFilterOptions,
    ContractPage,
    ContractSummary,
)
from .execution_recruitment_api import ExecutionRecruitmentOut
from .external_people_schemas import (
    ExternalPeoplePage,
    ExternalPeopleReconcileCapabilities,
    ExternalPeopleReconcileInput,
    ExternalPeopleReconcileOut,
    ExternalPersonDetail,
    ExternalPersonFactPage,
    ExternalPersonLink,
    ExternalPersonSplit,
    ExternalPersonVerify,
    ExternalProjectConflictInput,
)
from .initiation_schemas import UnifiedApplicationInput
from .notification_api import NoticeReadOut, ProjectNoticeList
from .notification_center_api import NotificationPage, NotificationReadOut, NotificationUnreadCount
from .personnel_schemas import (
    ProjectPersonnelOut,
    ProjectPersonnelProfileOut,
    ProjectPersonnelSummary,
)
from .project_incentive_api import (
    IncentiveAssociationInput,
    IncentiveAssociationOptions,
    IncentivePlanDetailOut,
    IncentivePlanOut,
    IncentivePlanPage,
)
from .reminder_api import ReminderPage, ReminderReadOut, ReminderUnreadCount
from .scheduling_schemas import (
    ScheduleCommand,
    ScheduleCounts,
    ScheduleNoticeRetryOut,
    ScheduleOutcome,
    ScheduleRows,
    ScheduleWorkspace,
)
from .schemas import InitiationApplicationOut, Options, ProjectChildPage
from .startup_schemas import (
    ProjectStartupOut,
    ProjectWorkItemPage,
    StartupDocumentsInput,
    StartupLinkInput,
)
from .subproject_schemas import (
    SubprojectAction,
    SubprojectDraftInput,
    SubprojectInheritanceOut,
    SubprojectParentPage,
    SubprojectQuotation,
    SubprojectWithdraw,
)

_PREFIX = "/api/v1/annotation-projects/"


def _derived_key(command_id: str, key: str) -> str:
    return hashlib.sha256(f"{command_id}:{key}".encode()).hexdigest()


def _derived_uuid(command_id: str, key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mmos-cli:{command_id}:{key}"))


# ---------------------------------------------------------------------------
# Output Wrappers for list / binary endpoints
# ---------------------------------------------------------------------------

ProjectPersonnelListOut = list_output(ProjectPersonnelOut, name="CliProjectPersonnelListOut")
ExecutionRecruitmentListOut = list_output(
    ExecutionRecruitmentOut, name="CliExecutionRecruitmentListOut"
)
ScheduleOutcomeListOut = list_output(ScheduleOutcome, name="CliScheduleOutcomeListOut")


class ContractAttachmentDownloadMeta(Schema):
    contract_id: int
    attachment_id: int
    path: str
    size: int
    content_type: str | None = None


class ProjectPersonnelEducationAttachmentDownloadMeta(Schema):
    project_id: int
    key: str
    attachment_key: str
    path: str
    size: int
    content_type: str | None = None


# ---------------------------------------------------------------------------
# Input Schemas
# ---------------------------------------------------------------------------


class SubprojectFieldOptionsInput(SearchPageInput):
    kind: Literal["people", "customers"]


class SubprojectParentIdInput(StrictSchema):
    parent_id: PositiveId


class ApplicationPeopleOptionsInput(SearchPageInput):
    application_id: PositiveId


class ProjectPeopleOptionsInput(SearchPageInput):
    project_id: PositiveId


class ProjectPersonnelSummaryInput(SearchPageInput):
    project_id: PositiveId | None = None
    project_ids: list[PositiveId] | None = None
    member_type: Annotated[str, Field(max_length=64)] = ""
    member_types: list[Annotated[str, Field(max_length=64)]] | None = None
    training_stage: Annotated[str, Field(max_length=64)] = ""
    training_stages: list[Annotated[str, Field(max_length=64)]] | None = None
    anomaly: Annotated[str, Field(max_length=64)] = ""
    anomalies: list[Annotated[str, Field(max_length=64)]] | None = None
    special_plan: Annotated[str, Field(max_length=64)] = ""
    special_plans: list[Annotated[str, Field(max_length=64)]] | None = None
    work_type: Annotated[str, Field(max_length=64)] = ""
    work_types: list[Annotated[str, Field(max_length=64)]] | None = None


class ProjectPersonnelProfileInput(StrictSchema):
    project_id: PositiveId
    key: Annotated[str, Field(min_length=1, max_length=128)]


class ProjectPersonnelEducationAttachmentDownloadInput(StrictSchema):
    project_id: PositiveId
    key: Annotated[str, Field(min_length=1, max_length=128)]
    attachment_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,160}$")]


class SchedulingRowsInput(SearchPageInput):
    view: Literal["roster", "intern", "fulltime", "requests", "rests", "cases", "history"]
    project_id: PositiveId | None = None
    project_ids: list[PositiveId] | None = None
    arrangement_id: PositiveId | None = None
    case_id: PositiveId | None = None
    digest_id: PositiveId | None = None
    row_key: Annotated[str, Field(max_length=200)] = ""
    project_search: Annotated[str, Field(max_length=200)] = ""
    manager_id: PositiveId | None = None
    manager_ids: list[PositiveId] | None = None
    classification: Annotated[str, Field(max_length=64)] = ""
    classifications: list[Annotated[str, Field(max_length=64)]] | None = None
    relation: Annotated[str, Field(max_length=64)] = ""
    relations: list[Annotated[str, Field(max_length=64)]] | None = None
    status: Annotated[str, Field(max_length=64)] = ""
    statuses: list[Annotated[str, Field(max_length=64)]] | None = None
    ability_tags: list[Annotated[str, Field(max_length=120)]] | None = None
    educations: list[Annotated[str, Field(max_length=64)]] | None = None
    major: Annotated[str, Field(max_length=200)] = ""
    majors: list[Annotated[str, Field(max_length=200)]] | None = None
    starts_from: date | None = None
    starts_to: date | None = None
    availability: Annotated[str, Field(max_length=64)] = ""
    availabilities: list[Annotated[str, Field(max_length=64)]] | None = None
    todo: Literal["confirm", "return"] | None = None
    select_all: bool = False


class NoticeIdInput(StrictSchema):
    notice_id: PositiveId


class ExternalPeopleListInput(SearchPageInput):
    project_id: PositiveId | None = None
    current_only: bool = False


class SubjectIdInput(StrictSchema):
    subject_id: PositiveId


class SubjectFactsInput(OffsetPageInput):
    subject_id: PositiveId


class IncentivePlanOptionsInput(SearchPageInput):
    plan_id: PositiveId


class ContractListInput(SearchPageInput):
    type: Annotated[str, Field(max_length=200)] = ""
    status: Annotated[str, Field(max_length=200)] = ""


class ContractFilterOptionsInput(SearchPageInput):
    kind: Literal["contract_type", "status"]


class ContractAttachmentInput(StrictSchema):
    contract_id: PositiveId
    attachment_id: PositiveId


class ContractAttachmentDownloadInput(ContractAttachmentInput):
    preview: bool = False


class ProjectWorkItemsInput(SearchPageInput):
    pending_startup: bool = False
    category: Literal["ALL", "PROJECT", "INVOICE_PENDING"] = "ALL"


class NotificationListInput(OffsetPageInput):
    status: Literal["all", "unread", "open", "resolved"] = "all"
    category: Literal["all", "project", "output", "operating", "system"] = "all"


class NotificationReadInput(StrictSchema):
    notification_id: Annotated[str, Field(min_length=1, max_length=200)]


class ProjectNotificationReadInput(StrictSchema):
    notification_id: PositiveId


class ReminderListInput(OffsetPageInput):
    status: Literal["open", "unread", "resolved", "all"] = "open"


class ReminderReadInput(StrictSchema):
    incident_id: PositiveId


# Ordinary write inputs
StartupLinkCliInput = strict_input_from(
    "CliStartupLinkInput",
    StartupLinkInput,
    extra_fields={"project_id": (PositiveId, ...)},
    require_idempotency_key=True,
)
StartupDocumentsCliInput = strict_input_from(
    "CliStartupDocumentsInput",
    StartupDocumentsInput,
    extra_fields={"project_id": (PositiveId, ...)},
    require_idempotency_key=True,
)

# Sensitive write inputs (domain idempotency keys excluded and derived at execute time)
CliSubprojectQuotation = strict_input_from(
    "CliSubprojectQuotation",
    SubprojectQuotation,
    strict_money_fields=("unit_price",),
)
UnifiedApplicationCliInput = strict_input_from(
    "CliUnifiedApplicationInput",
    UnifiedApplicationInput,
    exclude=("idempotency_key", "quotation"),
    extra_fields={"quotation": (CliSubprojectQuotation | None, None)},
)
SubprojectDraftCliInput = strict_input_from(
    "CliSubprojectDraftInput",
    SubprojectDraftInput,
    exclude=("idempotency_key", "quotation"),
    extra_fields={"quotation": (CliSubprojectQuotation | None, None)},
)
SubprojectActionCliInput = strict_input_from(
    "CliSubprojectActionInput",
    SubprojectAction,
    extra_fields={"application_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
SubprojectWithdrawCliInput = strict_input_from(
    "CliSubprojectWithdrawInput",
    SubprojectWithdraw,
    extra_fields={"application_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
SchedulingActionCliInput = strict_input_from(
    "CliSchedulingActionInput",
    ScheduleCommand,
    extra_fields={"action": (Annotated[str, Field(min_length=1, max_length=64)], ...)},
    exclude=("request_key",),
)
ExternalPersonVerifyCliInput = strict_input_from(
    "CliExternalPersonVerifyInput",
    ExternalPersonVerify,
    extra_fields={"subject_id": (PositiveId, ...)},
)
ExternalPersonLinkCliInput = strict_input_from(
    "CliExternalPersonLinkInput",
    ExternalPersonLink,
    extra_fields={"subject_id": (PositiveId, ...)},
)
ExternalPersonSplitCliInput = strict_input_from(
    "CliExternalPersonSplitInput",
    ExternalPersonSplit,
    extra_fields={"subject_id": (PositiveId, ...)},
)
ExternalProjectConflictCliInput = strict_input_from(
    "CliExternalProjectConflictInput",
    ExternalProjectConflictInput,
    extra_fields={"subject_id": (PositiveId, ...)},
)
ExternalPeopleReconcileCliInput = strict_input_from(
    "CliExternalPeopleReconcileInput",
    ExternalPeopleReconcileInput,
    extra_fields={"project_id": (PositiveId, ...)},
)
IncentiveAssociateCliInput = strict_input_from(
    "CliIncentiveAssociateInput",
    IncentiveAssociationInput,
    extra_fields={"plan_id": (PositiveId, ...)},
    exclude=("request_id",),
)

# ---------------------------------------------------------------------------
# Operation Specifications (53 commands)
# ---------------------------------------------------------------------------

READ_SPECS: tuple[OperationSpec, ...] = (
    # Subprojects & children
    read_spec(
        "subproject.field-options",
        "subproject:read",
        SubprojectFieldOptionsInput,
        paged_output(Options),
        f"GET {_PREFIX}subprojects/field-options/{{kind}}",
        group="execution",
        title_zh="读取子项目字段候选项",
    ),
    read_spec(
        "subproject.parent-options",
        "subproject:read",
        SearchPageInput,
        paged_output(SubprojectParentPage),
        f"GET {_PREFIX}subprojects/parent-options",
        group="execution",
        title_zh="读取可选所属主项目",
    ),
    read_spec(
        "subproject.inheritance",
        "subproject:read",
        SubprojectParentIdInput,
        SubprojectInheritanceOut,
        f"GET {_PREFIX}subprojects/parents/{{parent_id}}/inheritance",
        group="execution",
        title_zh="读取所属主项目继承快照与令牌",
    ),
    read_spec(
        "project.children",
        "project:read",
        ProjectPageInput,
        paged_output(ProjectChildPage),
        f"GET {_PREFIX}projects/{{project_id}}/children",
        group="execution",
        title_zh="读取项目下的子项目列表",
    ),
    # Scheduling
    read_spec(
        "scheduling.workspace",
        "scheduling:read",
        EmptyInput,
        ScheduleWorkspace,
        f"GET {_PREFIX}scheduling/workspace",
        group="execution",
        title_zh="读取人员调配工作台概览",
    ),
    read_spec(
        "scheduling.rows",
        "scheduling:read",
        SchedulingRowsInput,
        paged_output(ScheduleRows),
        f"GET {_PREFIX}scheduling/rows",
        group="execution",
        title_zh="读取人员调配列表",
    ),
    read_spec(
        "scheduling.todo-counts",
        "scheduling:read",
        EmptyInput,
        ScheduleCounts,
        f"GET {_PREFIX}scheduling/todo-counts",
        group="execution",
        title_zh="读取人员调配待办计数",
    ),
    # Project personnel & recruitment demands
    read_spec(
        "project.personnel.list",
        "project:personnel:read",
        ProjectIdInput,
        ProjectPersonnelListOut,
        f"GET {_PREFIX}projects/{{project_id}}/personnel",
        group="execution",
        title_zh="读取项目人员名册",
    ),
    read_spec(
        "project.personnel.profile",
        "project:personnel:read",
        ProjectPersonnelProfileInput,
        ProjectPersonnelProfileOut,
        f"GET {_PREFIX}projects/{{project_id}}/personnel/{{key}}/profile",
        group="execution",
        title_zh="读取项目成员脱敏用人画像",
    ),
    download_spec(
        "project.personnel.education-attachment.download",
        "project:personnel:education-attachment:read",
        ProjectPersonnelEducationAttachmentDownloadInput,
        ProjectPersonnelEducationAttachmentDownloadMeta,
        (
            f"GET {_PREFIX}projects/{{project_id}}/personnel/{{key}}"
            "/education-attachments/{attachment_key}"
        ),
        group="execution",
        title_zh="下载项目成员学历证明附件",
        max_bytes=10 * 1024 * 1024,
    ),
    read_spec(
        "project.personnel.summary",
        "project:personnel:read",
        ProjectPersonnelSummaryInput,
        paged_output(ProjectPersonnelSummary),
        f"GET {_PREFIX}project-personnel",
        group="execution",
        title_zh="读取跨项目人员汇总",
    ),
    read_spec(
        "project.people-options",
        "project:read",
        ProjectPeopleOptionsInput,
        paged_output(Options),
        f"GET {_PREFIX}projects/{{project_id}}/people-options",
        group="execution",
        title_zh="读取项目人员候选项",
    ),
    read_spec(
        "application.new-people-options",
        "application:read",
        SearchPageInput,
        paged_output(Options),
        f"GET {_PREFIX}applications/new/people-options",
        group="execution",
        title_zh="读取新建立项人员候选项",
    ),
    read_spec(
        "application.people-options",
        "application:read",
        ApplicationPeopleOptionsInput,
        paged_output(Options),
        f"GET {_PREFIX}applications/{{application_id}}/people-options",
        group="execution",
        title_zh="读取立项申请人员候选项",
    ),
    read_spec(
        "project.recruitment-demands",
        "project:personnel:read",
        ProjectIdInput,
        ExecutionRecruitmentListOut,
        f"GET {_PREFIX}projects/{{project_id}}/recruitment-demands",
        group="execution",
        title_zh="读取项目执行招聘需求",
    ),
    # External people
    read_spec(
        "external-person.list",
        "external-person:read",
        ExternalPeopleListInput,
        paged_output(ExternalPeoplePage),
        f"GET {_PREFIX}external-people",
        group="execution",
        title_zh="读取外部人员列表",
    ),
    read_spec(
        "external-person.get",
        "external-person:read",
        SubjectIdInput,
        ExternalPersonDetail,
        f"GET {_PREFIX}external-people/{{subject_id}}",
        group="execution",
        title_zh="读取外部人员详情",
    ),
    read_spec(
        "external-person.facts",
        "external-person:read",
        SubjectFactsInput,
        paged_output(ExternalPersonFactPage),
        f"GET {_PREFIX}external-people/{{subject_id}}/facts",
        group="execution",
        title_zh="读取外部人员产出事实明细",
    ),
    read_spec(
        "external-person.reconcile-capabilities",
        "external-person:read",
        ProjectIdInput,
        ExternalPeopleReconcileCapabilities,
        f"GET {_PREFIX}projects/{{project_id}}/external-people/reconcile-capabilities",
        group="execution",
        title_zh="读取外部人员归集对账权限",
    ),
    # Project incentive plans
    read_spec(
        "incentive-plan.list",
        "incentive-plan:read",
        ProjectPageInput,
        paged_output(IncentivePlanPage),
        f"GET {_PREFIX}projects/{{project_id}}/incentive-plans",
        group="execution",
        title_zh="读取项目激励计划列表",
    ),
    read_spec(
        "incentive-plan.unmatched",
        "incentive-plan:read",
        OffsetPageInput,
        paged_output(IncentivePlanPage),
        f"GET {_PREFIX}incentive-plans/unmatched",
        group="execution",
        title_zh="读取未匹配项目激励计划",
    ),
    read_spec(
        "incentive-plan.get",
        "incentive-plan:read",
        IdInput,
        IncentivePlanDetailOut,
        f"GET {_PREFIX}incentive-plans/{{plan_id}}",
        group="execution",
        title_zh="读取项目激励计划详情",
    ),
    read_spec(
        "incentive-plan.association-options",
        "incentive-plan:read",
        IncentivePlanOptionsInput,
        paged_output(IncentiveAssociationOptions),
        f"GET {_PREFIX}incentive-plans/{{plan_id}}/association-options",
        group="execution",
        title_zh="读取激励计划关联项目选项",
    ),
    # Project contracts (read + binary download)
    read_spec(
        "project.contract.list",
        "project:contract:read",
        ContractListInput,
        paged_output(ContractPage),
        f"GET {_PREFIX}contracts",
        group="execution",
        title_zh="读取项目合同列表",
    ),
    read_spec(
        "project.contract.filter-options",
        "project:contract:read",
        ContractFilterOptionsInput,
        paged_output(ContractFilterOptions),
        f"GET {_PREFIX}contracts/filter-options/{{kind}}",
        group="execution",
        title_zh="读取项目合同筛选项",
    ),
    read_spec(
        "project.contract.summary",
        "project:contract:read",
        EmptyInput,
        ContractSummary,
        f"GET {_PREFIX}contracts/summary",
        group="execution",
        title_zh="读取项目合同汇总指标",
    ),
    read_spec(
        "project.contract.get",
        "project:contract:read",
        IdInput,
        ContractDetail,
        f"GET {_PREFIX}contracts/{{contract_id}}",
        group="execution",
        title_zh="读取项目合同详情",
    ),
    download_spec(
        "project.contract.attachment.download",
        "project:contract:read",
        ContractAttachmentDownloadInput,
        ContractAttachmentDownloadMeta,
        f"GET {_PREFIX}contracts/{{contract_id}}/attachments/{{attachment_id}}",
        group="execution",
        title_zh="下载项目合同归档附件",
    ),
    # Startup & work items
    read_spec(
        "project.startup.get",
        "project:read",
        ProjectIdInput,
        ProjectStartupOut,
        f"GET {_PREFIX}projects/{{project_id}}/startup",
        group="execution",
        title_zh="读取项目启动资料状态",
    ),
    read_spec(
        "project.work-items.list",
        "project:read",
        ProjectWorkItemsInput,
        paged_output(ProjectWorkItemPage),
        f"GET {_PREFIX}project-work-items",
        group="execution",
        title_zh="读取项目工作事项待办",
    ),
    # Notifications & Reminders
    read_spec(
        "notification.list",
        "notification:read",
        NotificationListInput,
        paged_output(NotificationPage),
        f"GET {_PREFIX}notifications",
        group="execution",
        title_zh="读取站内通知列表",
    ),
    read_spec(
        "notification.unread-count",
        "notification:read",
        EmptyInput,
        NotificationUnreadCount,
        f"GET {_PREFIX}notifications/unread-count",
        group="execution",
        title_zh="读取站内通知未读数",
    ),
    read_spec(
        "project.notification.list",
        "notification:read",
        OffsetPageInput,
        paged_output(ProjectNoticeList),
        f"GET {_PREFIX}project-notifications",
        group="execution",
        title_zh="读取项目通知列表",
    ),
    read_spec(
        "reminder.list",
        "reminder:read",
        ReminderListInput,
        paged_output(ReminderPage),
        f"GET {_PREFIX}reminders",
        group="execution",
        title_zh="读取异常提醒列表",
    ),
    read_spec(
        "reminder.unread-count",
        "reminder:read",
        EmptyInput,
        ReminderUnreadCount,
        f"GET {_PREFIX}reminders/unread-count",
        group="execution",
        title_zh="读取异常提醒未读数",
    ),
)

WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "scheduling.notice.retry",
        "scheduling:write",
        NoticeIdInput,
        ScheduleNoticeRetryOut,
        f"POST {_PREFIX}scheduling/notices/{{notice_id}}/retry",
        group="execution",
        title_zh="重试人员调配通知",
    ),
    write_spec(
        "project.contract.attachment.retry",
        "project:contract:write",
        ContractAttachmentInput,
        ContractArchivedAttachment,
        f"POST {_PREFIX}contracts/{{contract_id}}/attachments/{{attachment_id}}/retry",
        group="execution",
        title_zh="重试合同附件归档",
    ),
    write_spec(
        "project.startup.submit-link",
        "project:write",
        StartupLinkCliInput,
        ProjectStartupOut,
        f"POST {_PREFIX}projects/{{project_id}}/startup/links",
        group="execution",
        title_zh="提交项目启动链接",
    ),
    write_spec(
        "project.startup.submit-documents",
        "project:write",
        StartupDocumentsCliInput,
        ProjectStartupOut,
        f"POST {_PREFIX}projects/{{project_id}}/startup/documents",
        group="execution",
        title_zh="提交项目启动资料",
    ),
    write_spec(
        "project.startup.retry",
        "project:write",
        ProjectIdInput,
        ProjectStartupOut,
        f"POST {_PREFIX}projects/{{project_id}}/startup/retry",
        group="execution",
        title_zh="重试项目启动推进",
    ),
    write_spec(
        "notification.read-all",
        "notification:write",
        EmptyInput,
        NotificationReadOut,
        f"POST {_PREFIX}notifications/read-all",
        group="execution",
        title_zh="全部标记站内通知已读",
    ),
    write_spec(
        "notification.read",
        "notification:write",
        NotificationReadInput,
        NotificationReadOut,
        f"POST {_PREFIX}notifications/{{notification_id}}/read",
        group="execution",
        title_zh="标记单条站内通知已读",
    ),
    write_spec(
        "project.notification.read",
        "notification:write",
        ProjectNotificationReadInput,
        NoticeReadOut,
        f"POST {_PREFIX}project-notifications/{{notification_id}}/read",
        group="execution",
        title_zh="标记单条项目通知已读",
    ),
    write_spec(
        "reminder.read-all",
        "reminder:write",
        EmptyInput,
        ReminderReadOut,
        f"POST {_PREFIX}reminders/read-all",
        group="execution",
        title_zh="全部标记异常提醒已读",
    ),
    write_spec(
        "reminder.read",
        "reminder:write",
        ReminderReadInput,
        ReminderReadOut,
        f"POST {_PREFIX}reminders/{{incident_id}}/read",
        group="execution",
        title_zh="标记单条异常提醒已读",
    ),
)

SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "application.unified",
        "application:unified",
        UnifiedApplicationCliInput,
        InitiationApplicationOut,
        f"POST {_PREFIX}applications/unified",
        group="execution",
        title_zh="统一立项草稿、送审或确认",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "subproject.application.save",
        "subproject:write",
        SubprojectDraftCliInput,
        InitiationApplicationOut,
        f"POST {_PREFIX}subprojects/applications",
        group="execution",
        title_zh="创建或更新子项目立项申请",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
    write_spec(
        "subproject.application.submit",
        "subproject:submit",
        SubprojectActionCliInput,
        InitiationApplicationOut,
        f"POST {_PREFIX}subprojects/applications/{{application_id}}/submit",
        group="execution",
        title_zh="提交子项目立项申请",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "subproject.application.direct-initiate",
        "subproject:direct-initiate",
        SubprojectActionCliInput,
        InitiationApplicationOut,
        f"POST {_PREFIX}subprojects/applications/{{application_id}}/direct-initiate",
        group="execution",
        title_zh="直接立项子项目",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "subproject.application.withdraw",
        "subproject:withdraw",
        SubprojectWithdrawCliInput,
        InitiationApplicationOut,
        f"POST {_PREFIX}subprojects/applications/{{application_id}}/withdraw",
        group="execution",
        title_zh="撤回子项目立项申请",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "scheduling.action",
        "scheduling:action",
        SchedulingActionCliInput,
        ScheduleOutcomeListOut,
        f"POST {_PREFIX}scheduling/actions/{{action}}",
        group="execution",
        title_zh="执行人员调配与归还操作",
        confirmation_mode="session",
        domain_idempotency_parameter="request_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
    write_spec(
        "external-person.verify",
        "external-person:manage",
        ExternalPersonVerifyCliInput,
        ExternalPersonDetail,
        f"POST {_PREFIX}external-people/{{subject_id}}/verify",
        group="execution",
        title_zh="核验外部人员身份",
        confirmation_mode="session",
    ),
    write_spec(
        "external-person.link",
        "external-person:manage",
        ExternalPersonLinkCliInput,
        ExternalPersonDetail,
        f"POST {_PREFIX}external-people/{{subject_id}}/link",
        group="execution",
        title_zh="合并关联外部人员主体",
        confirmation_mode="session",
    ),
    write_spec(
        "external-person.split",
        "external-person:manage",
        ExternalPersonSplitCliInput,
        ExternalPersonDetail,
        f"POST {_PREFIX}external-people/{{subject_id}}/split",
        group="execution",
        title_zh="拆分外部人员主体",
        confirmation_mode="session",
    ),
    write_spec(
        "external-person.project-conflict",
        "external-person:manage",
        ExternalProjectConflictCliInput,
        ExternalPersonDetail,
        f"POST {_PREFIX}external-people/{{subject_id}}/project-conflict",
        group="execution",
        title_zh="解决外部人员项目归属冲突",
        confirmation_mode="session",
    ),
    write_spec(
        "external-person.reconcile",
        "external-person:manage",
        ExternalPeopleReconcileCliInput,
        ExternalPeopleReconcileOut,
        f"POST {_PREFIX}projects/{{project_id}}/external-people/reconcile",
        group="execution",
        title_zh="对账并归集项目外部人员",
        confirmation_mode="session",
    ),
    write_spec(
        "incentive-plan.associate",
        "incentive-plan:associate",
        IncentiveAssociateCliInput,
        IncentivePlanOut,
        f"POST {_PREFIX}incentive-plans/{{plan_id}}/associate",
        group="execution",
        title_zh="关联项目激励计划",
        confirmation_mode="session",
        domain_idempotency_parameter="request_id",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
)

READ_IDS = frozenset(spec.command_id for spec in READ_SPECS if spec.transport == "json")
DOWNLOAD_IDS = frozenset(spec.command_id for spec in READ_SPECS if spec.transport == "download")
WRITE_IDS = frozenset(spec.command_id for spec in WRITE_SPECS)
SENSITIVE_IDS = frozenset(spec.command_id for spec in SENSITIVE_SPECS)


def operations() -> tuple[OperationSpec, ...]:
    return (*READ_SPECS, *WRITE_SPECS, *SENSITIVE_SPECS)


# ---------------------------------------------------------------------------
# Read & Download Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "subproject.field-options":
        data = dict(params)
        kind = data.pop("kind")
        return with_pagination(services.subproject_field_options(actor, kind, **data), params)
    if command_id == "subproject.parent-options":
        return with_pagination(services.subproject_parent_options(actor, dict(params)), params)
    if command_id == "subproject.inheritance":
        return services.subproject_inheritance(actor, params["parent_id"])
    if command_id == "project.children":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.project_children(actor, project_id, **data), params)
    if command_id == "scheduling.workspace":
        return services.scheduling_workspace(actor)
    if command_id == "scheduling.rows":
        return with_pagination(services.scheduling_rows(actor, **params), params)
    if command_id == "scheduling.todo-counts":
        return services.personnel_schedule_todo_counts(actor)
    if command_id == "project.personnel.list":
        return {"items": services.project_personnel(actor, params["project_id"])}
    if command_id == "project.personnel.profile":
        return services.project_personnel_profile(actor, params["project_id"], params["key"])
    if command_id == "project.personnel.summary":
        return with_pagination(services.project_personnel_summary(actor, **params), params)
    if command_id == "project.people-options":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.project_people_options(actor, project_id, **data), params)
    if command_id == "application.new-people-options":
        return with_pagination(services.new_initiation_people(actor, **params), params)
    if command_id == "application.people-options":
        data = dict(params)
        app_id = data.pop("application_id")
        return with_pagination(services.application_people_options(actor, app_id, **data), params)
    if command_id == "project.recruitment-demands":
        return {"items": services.execution_recruitment_demands(actor, params["project_id"])}
    if command_id == "external-person.list":
        return with_pagination(services.external_people(actor, **params), params)
    if command_id == "external-person.get":
        return services.external_person_detail(actor, params["subject_id"])
    if command_id == "external-person.facts":
        data = dict(params)
        subject_id = data.pop("subject_id")
        return with_pagination(services.external_person_facts(actor, subject_id, **data), params)
    if command_id == "external-person.reconcile-capabilities":
        return services.external_people_reconcile_capabilities(actor, params["project_id"])
    if command_id == "incentive-plan.list":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.project_incentive_plans(actor, project_id, **data), params)
    if command_id == "incentive-plan.unmatched":
        return with_pagination(services.unmatched_project_incentive_plans(actor, **params), params)
    if command_id == "incentive-plan.get":
        return services.project_incentive_plan_detail(actor, params["id"])
    if command_id == "incentive-plan.association-options":
        data = dict(params)
        plan_id = data.pop("plan_id")
        return with_pagination(
            services.project_incentive_association_options(actor, plan_id, **data), params
        )
    if command_id == "project.contract.list":
        return with_pagination(services.list_contracts(actor, **params), params)
    if command_id == "project.contract.filter-options":
        data = dict(params)
        kind = data.pop("kind")
        return with_pagination(services.contract_filter_options(actor, kind, **data), params)
    if command_id == "project.contract.summary":
        return services.contract_summary(actor)
    if command_id == "project.contract.get":
        return services.get_contract(actor, params["id"])
    if command_id == "project.startup.get":
        return services.project_startup(actor, params["project_id"])
    if command_id == "project.work-items.list":
        return with_pagination(services.project_work_items(actor, **params), params)
    if command_id == "notification.list":
        return with_pagination(services.notification_center_list(actor, **params), params)
    if command_id == "notification.unread-count":
        return services.notification_center_unread_count(actor)
    if command_id == "project.notification.list":
        return with_pagination(services.project_notification_list(actor, **params), params)
    if command_id == "reminder.list":
        return with_pagination(services.reminder_list(actor, **params), params)
    if command_id == "reminder.unread-count":
        return services.reminder_unread_count(actor)
    raise ValueError(f"Unknown execution read command: {command_id}")


def cli_download_command(actor, command_id: str, params: dict):
    if command_id == "project.contract.attachment.download":
        from modules.integration.services import download_contract_attachment

        return download_contract_attachment(
            actor,
            params["contract_id"],
            params["attachment_id"],
            preview=params.get("preview", False),
        )
    if command_id == "project.personnel.education-attachment.download":
        from . import services

        file_obj = services.download_project_personnel_education_attachment(
            actor,
            params["project_id"],
            params["key"],
            params["attachment_key"],
        )
        response = FileResponse(
            BytesIO(file_obj["content"]),
            as_attachment=True,
            filename=file_obj["name"],
            content_type="application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    raise ValueError(f"Unknown execution download command: {command_id}")


# ---------------------------------------------------------------------------
# Ordinary Write Dispatch & Replay
# ---------------------------------------------------------------------------


def cli_write(actor, command_id: str, params: dict):
    from . import services

    data = dict(params)
    if command_id == "scheduling.notice.retry":
        result = services.retry_personnel_schedule_notice(actor, notice_id=data["notice_id"])
        return {"notice_id": data["notice_id"], "snapshot": to_json_safe(result)}, result
    if command_id == "project.contract.attachment.retry":
        from modules.integration.services import retry_contract_attachment

        result = retry_contract_attachment(actor, data["contract_id"], data["attachment_id"])
        return {
            "contract_id": data["contract_id"],
            "attachment_id": data["attachment_id"],
            "snapshot": to_json_safe(result),
        }, result
    if command_id == "project.startup.submit-link":
        project_id = data.pop("project_id")
        result = services.submit_project_startup_link(actor, project_id, data)
        return {"project_id": project_id}, result
    if command_id == "project.startup.submit-documents":
        project_id = data.pop("project_id")
        result = services.submit_project_startup_documents(actor, project_id, data)
        return {"project_id": project_id}, result
    if command_id == "project.startup.retry":
        project_id = data["project_id"]
        result = services.retry_project_startup(actor, project_id)
        return {"project_id": project_id}, result
    if command_id == "notification.read-all":
        result = services.notification_center_read_all(actor)
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "notification.read":
        result = services.notification_center_read(actor, data["notification_id"])
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "project.notification.read":
        result = services.project_notification_read(actor, data["notification_id"])
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "reminder.read-all":
        result = services.reminder_read_all(actor)
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "reminder.read":
        result = services.reminder_read(actor, data["incident_id"])
        return {"snapshot": to_json_safe(result)}, result
    raise ValueError(f"Unknown execution write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "scheduling.notice.retry":
        services.scheduling_workspace(actor)
        return reference["snapshot"]
    if command_id == "project.contract.attachment.retry":
        contract = services.get_contract(actor, reference["contract_id"])
        for att in contract.get("attachments", []):
            if att.get("id") == reference["attachment_id"]:
                return att
        raise HttpError(404, "合同附件不存在")
    if command_id in {
        "project.startup.submit-link",
        "project.startup.submit-documents",
        "project.startup.retry",
    }:
        return services.project_startup(actor, reference["project_id"])
    if command_id in {"notification.read-all", "notification.read"}:
        services.notification_center_unread_count(actor)
        return reference["snapshot"]
    if command_id == "project.notification.read":
        services.project_notification_list(actor, offset=0, limit=1)
        return reference["snapshot"]
    if command_id in {"reminder.read-all", "reminder.read"}:
        services.reminder_unread_count(actor)
        return reference["snapshot"]
    raise ValueError(f"Unknown execution write result command: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive Preview, Authorization, Execution & Replay
# ---------------------------------------------------------------------------


def _subproject_draft_target(actor, params, *, lock):
    from .use_cases.applications import _application_for_actor
    from .use_cases.subproject_applications import draft_target

    app = (
        _application_for_actor(actor, params["application_id"])
        if params.get("application_id")
        else None
    )
    if app and app.project_type != "SUBPROJECT":
        raise HttpError(409, "该申请不是子项目申请")
    return app, draft_target(actor, params, app, lock=lock)


def sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .models import ExternalWorkSubject, ProjectIncentivePlan
    from .use_cases.access import project_for_actor

    if lock:
        lock_structure_mutation()

    canonical = to_json_safe(params)

    if command_id == "application.unified":
        from .use_cases.unified_initiation import preview_unified

        facts = preview_unified(actor, {**params, "idempotency_key": uuid.UUID(int=0)}, lock=lock)
        return SensitivePreview(canonical, facts, {"action": command_id, **facts})

    if command_id == "subproject.application.save":
        from erp_server.business import validated

        from .subproject_schemas import SubprojectDraftFields
        from .use_cases.subproject_applications import editable_inheritance, saved_draft_origin

        app, target = _subproject_draft_target(actor, params, lock=lock)
        if app:
            canonical.update(saved_draft_origin(app, params))
        payload = validated(SubprojectDraftFields, canonical)
        inheritance = editable_inheritance(app, target.parent, payload)
        assigned = target.assigned_pm(actor, payload, app, lock=lock)
        entry = target.entry
        bindings = {
            "parent_id": target.parent.pk,
            "flow_revision": target.revision,
            "parent_version": inheritance["parent_version"],
            "inheritance_token": inheritance["inheritance_token"],
            "application_id": params.get("application_id"),
            "version": payload["version"],
            "initiation_entry": entry,
            "pm_id": assigned.pk,
        }
        if app:
            bindings.update(application_status=app.status, result_reference={"id": app.pk})
        name = params.get("project_name", app.snapshot.get("project_name") if app else "")
        impact = {
            "action": command_id,
            "parent_id": params["parent_id"],
            "application_id": params.get("application_id"),
            "project_name": (name or "").strip(),
            "initiation_entry": entry,
            "pm_id": assigned.pk,
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id in {
        "subproject.application.submit",
        "subproject.application.direct-initiate",
        "subproject.application.withdraw",
    }:
        app_id = params["application_id"]
        app = services.application_detail(actor, app_id)
        if app.get("project_type") != "SUBPROJECT":
            raise HttpError(409, "该申请不是子项目申请")
        if app["version"] != params["version"]:
            raise HttpError(409, "子项目申请版本已过期")
        bindings = {
            "result_reference": {"id": app_id},
            "application_id": app_id,
            "version": app["version"],
            "status": app["status"],
            "parent_id": app.get("parent_id"),
        }
        impact = {
            "action": command_id,
            "application_id": app_id,
            "from_status": app["status"],
            "reason": params.get("reason", ""),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "scheduling.action":
        workspace = services.scheduling_workspace(actor)
        rows = params.get("rows", [])
        project_ids = sorted({row["project_id"] for row in rows})
        for pid in project_ids:
            project_for_actor(actor, pid, lock=lock)
        bindings = {
            "action": params["action"],
            "project_ids": project_ids,
            "rows_digest": facts_digest(rows),
            "workspace_counts": {
                "confirm": workspace.get("confirm"),
                "reviews": workspace.get("reviews"),
            },
        }
        impact = {
            "action": command_id,
            "scheduling_action": params["action"],
            "row_count": len(rows),
            "project_ids": project_ids,
            "person_ids": sorted({row["person_id"] for row in rows}),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id in {
        "external-person.verify",
        "external-person.link",
        "external-person.split",
        "external-person.project-conflict",
    }:
        subject_id = params["subject_id"]
        detail = services.external_person_detail(actor, subject_id)
        if lock:
            get_object_or_404(ExternalWorkSubject.objects.select_for_update(), pk=subject_id)
            detail = services.external_person_detail(actor, subject_id)
        if detail["version"] != params["version"]:
            raise HttpError(409, "外部人员版本已过期")
        bindings = {
            "result_reference": {"subject_id": subject_id},
            "subject_id": subject_id,
            "version": detail["version"],
            "identity_status": detail["identity_status"],
            "relation_review_state": detail["relation_review_state"],
        }
        if command_id == "external-person.link":
            target_id = params["target_subject_id"]
            target = services.external_person_detail(actor, target_id)
            if lock:
                get_object_or_404(ExternalWorkSubject.objects.select_for_update(), pk=target_id)
                target = services.external_person_detail(actor, target_id)
            if target["version"] != params["target_version"]:
                raise HttpError(409, "目标外部人员版本已过期")
            bindings["target_subject_id"] = target_id
            bindings["target_version"] = target["version"]
        impact = {
            "action": command_id,
            "subject_id": subject_id,
            "display_name": detail["display_name"],
            "reason": params["reason"],
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "external-person.reconcile":
        project_id = params["project_id"]
        if lock:
            project_for_actor(actor, project_id, lock=True)
        caps = services.external_people_reconcile_capabilities(actor, project_id)
        if not caps.get("can_reconcile"):
            raise HttpError(403, "当前无权执行外部人员归集对账")
        bindings = {
            "project_id": project_id,
            "apply": bool(params.get("apply", False)),
            "preview_token": params.get("preview_token"),
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "apply": bool(params.get("apply", False)),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "incentive-plan.associate":
        plan_id = params["plan_id"]
        detail = services.project_incentive_plan_detail(actor, plan_id)
        if lock:
            get_object_or_404(ProjectIncentivePlan.objects.select_for_update(), pk=plan_id)
            detail = services.project_incentive_plan_detail(actor, plan_id)
        if not detail.get("can_link"):
            raise HttpError(403, "当前无权关联该激励计划")
        if detail["version"] != params["version"]:
            raise HttpError(409, "激励计划版本已过期")
        bindings = {
            "result_reference": {"plan_id": plan_id},
            "plan_id": plan_id,
            "version": detail["version"],
            "association_status": detail["association_status"],
            "target_project_id": params["project_id"],
        }
        impact = {
            "action": command_id,
            "plan_id": plan_id,
            "serial_number": detail["serial_number"],
            "project_id": params["project_id"],
        }
        return SensitivePreview(canonical, bindings, impact)

    raise ValueError(f"Unknown execution sensitive command: {command_id}")


def sensitive_authorize_plan(actor, command_id: str, params: dict, bindings: dict, impact: dict):
    if command_id == "subproject.application.save" and "result_reference" in bindings:
        # 读取既有计划复核原计划的父项目和所选 PM，不要求草稿仍可首次执行。
        access_params = {**params, "pm_id": bindings.get("pm_id", params.get("pm_id"))}
        app, target = _subproject_draft_target(actor, access_params, lock=False)
        target.assigned_pm(actor, access_params, app, lock=False)
        return
    if "result_reference" in bindings:
        return sensitive_result(actor, command_id, bindings["result_reference"])
    return sensitive_preview(actor, command_id, params, lock=False)


def sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    data = dict(params)
    if command_id == "application.unified":
        result = services.write_unified_application(
            actor, {**data, "idempotency_key": _derived_uuid(command_id, key)}
        )
        return {"id": result["id"]}, result
    if command_id == "subproject.application.save":
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.save_subproject_application(actor, data)
        return {"id": result["id"]}, result
    if command_id == "subproject.application.submit":
        app_id = data.pop("application_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.submit_subproject_application(actor, app_id, data)
        return {"id": app_id}, result
    if command_id == "subproject.application.direct-initiate":
        app_id = data.pop("application_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.direct_initiate_subproject_application(actor, app_id, data)
        return {"id": app_id}, result
    if command_id == "subproject.application.withdraw":
        app_id = data.pop("application_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.withdraw_subproject_application(actor, app_id, data)
        return {"id": app_id}, result
    if command_id == "scheduling.action":
        action = data.pop("action")
        rows = data["rows"]
        request_key = _derived_key(command_id, key)
        outcomes = services.scheduling_command(actor, action, request_key, rows)
        wrapped = {"items": outcomes}
        project_ids = sorted({row["project_id"] for row in rows})
        return {
            "action": action,
            "project_ids": project_ids,
            "snapshot": to_json_safe(wrapped),
        }, wrapped
    if command_id == "external-person.verify":
        subject_id = data.pop("subject_id")
        result = services.verify_external_person(actor, subject_id, data)
        return {"subject_id": subject_id}, result
    if command_id == "external-person.link":
        subject_id = data.pop("subject_id")
        result = services.link_external_person(actor, subject_id, data)
        return {"subject_id": result["id"]}, result
    if command_id == "external-person.split":
        subject_id = data.pop("subject_id")
        result = services.split_external_person(actor, subject_id, data)
        return {"subject_id": result["id"]}, result
    if command_id == "external-person.project-conflict":
        subject_id = data.pop("subject_id")
        result = services.resolve_external_project_conflict(actor, subject_id, data)
        return {"subject_id": subject_id}, result
    if command_id == "external-person.reconcile":
        project_id = data.pop("project_id")
        result = services.reconcile_external_people(actor, project_id, data)
        return {"project_id": project_id, "snapshot": to_json_safe(result)}, result
    if command_id == "incentive-plan.associate":
        plan_id = data.pop("plan_id")
        data["request_id"] = _derived_key(command_id, key)
        result = services.associate_project_incentive_plan(actor, plan_id, data)
        return {"plan_id": plan_id}, result
    raise ValueError(f"Unknown execution sensitive execute command: {command_id}")


def sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "application.unified" or command_id.startswith("subproject.application."):
        return services.application_detail(actor, reference["id"])
    if command_id == "scheduling.action":
        from .use_cases.access import project_for_actor

        services.scheduling_workspace(actor)
        for pid in reference.get("project_ids", []):
            project_for_actor(actor, pid)
        return reference["snapshot"]
    if command_id in {
        "external-person.verify",
        "external-person.link",
        "external-person.split",
        "external-person.project-conflict",
    }:
        return services.external_person_detail(actor, reference["subject_id"])
    if command_id == "external-person.reconcile":
        caps = services.external_people_reconcile_capabilities(actor, reference["project_id"])
        if not caps.get("can_reconcile"):
            raise HttpError(403, "当前无权执行外部人员归集对账")
        return reference["snapshot"]
    if command_id == "incentive-plan.associate":
        return services.project_incentive_plan_detail(actor, reference["plan_id"])
    raise ValueError(f"Unknown execution sensitive result command: {command_id}")
