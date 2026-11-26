"""Credential-free, immutable source snapshots."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

OUTPUT_COLUMNS = tuple(
    [
        "工号",
        "日期",
        "姓名",
        "人员类型",
        "项目标识",
        "子项目标识",
        "项目名称",
        "子项目名称",
        "项目角色",
        "工作类型",
        "子任务名称",
        "备注",
        "特殊人员备注",
        "出勤工时",
        "项目结算工时",
        "目标产量",
        "产出量",
        "有效产出量",
        "质检通过量",
        "外部人员类型",
        "被抽检量",
        "返修量",
        "准确率",
        "是否审核",
        "优秀绩效",
        "试标成本",
        "确认状态",
    ]
)


class ProjectTableSourceError(ValueError):
    """Safe error code only; never expose upstream bodies or credentials."""

    def __init__(self, code, *, read_mode=None, missing_columns=()):
        super().__init__(code)
        self.read_mode = read_mode
        self.missing_columns = tuple(
            column for column in missing_columns if column in (*OUTPUT_COLUMNS, *ATTENDANCE_COLUMNS)
        )


@dataclass(frozen=True)
class ProjectTableLocator:
    kind: str
    document_id: str
    table_id: str
    view_id: str = ""


def _freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


@dataclass(frozen=True)
class ProjectTableRow:
    record_key: str
    values: Mapping[str, Any]
    parent_record_key: str = ""
    record_kind: str = "DETAIL"
    source_row: int | None = None
    # Preserve full-row evidence through later canonical field projections.
    # Keys only; neither unmapped source contents nor credentials are persisted.
    original_nonempty_columns: tuple[str, ...] | None = None

    def __post_init__(self):
        columns = self.original_nonempty_columns
        if columns is None:
            columns = tuple(
                key
                for key, value in self.values.items()
                if value is not None and not (isinstance(value, str) and not value.strip())
            )
        object.__setattr__(self, "original_nonempty_columns", tuple(columns))
        object.__setattr__(self, "values", _freeze(self.values))


@dataclass(frozen=True)
class ProjectTableSnapshot:
    headers: tuple[str, ...]
    rows: tuple[ProjectTableRow, ...]
    complete: bool
    scope: str
    errors: tuple[str, ...]
    original_table_verified: bool = False
    deletion_verified: bool = False
    revision: str = ""
    content_digest: str = ""
    read_mode: str = "STANDARD"

    @property
    def missing_columns(self):
        return tuple(column for column in OUTPUT_COLUMNS if column not in self.headers)


@dataclass(frozen=True)
class ProjectTableDeletionEvidence:
    absent_record_ids: tuple[str, ...]
    unresolved_record_ids: tuple[str, ...]


ATTENDANCE_COLUMNS = (
    "员工编号",
    "成员",
    "员工类型（线上/线下）",
    "工资天数",
    "出勤总天数",
    "提成/绩效（特殊项目，非人事核算）",
    "项目负责人",
    "项目编号",
    "项目名称",
    "其他额外发放金额（如有，请在列备注）",
    "备注",
)

ATTENDANCE_SOURCE_COLUMNS = (
    "员工编号*",
    "成员*",
    "员工类型\n（线上/线下）*",
    "出勤总天数*",
    "提成/绩效\n（特殊项目，非人事核算）",
    "项目负责人*",
    "项目编号*",
    "所在项目*",
    "其他额外发放金额\n（如有，请在I列备注）",
    "备注",
)

ATTENDANCE_SOURCE_FIELDS = (
    "员工编号",
    "成员",
    "员工类型（线上/线下）",
    "出勤总天数",
    "提成/绩效（特殊项目，非人事核算）",
    "项目负责人",
    "项目编号",
    "项目名称",
    "其他额外发放金额（如有，请在列备注）",
    "备注",
)
