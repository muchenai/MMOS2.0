export const employeeNoColumn = {
  title: "工号",
  dataIndex: "employee_no",
  width: 160,
  onCell: () => ({ style: { whiteSpace: "nowrap" } } as const),
};

export const attendanceFields = [
  ["employee_type", "员工类型"],
  ["wage_days", "工资天数"],
  ["attendance_days", "出勤天数"],
  ["performance_amount", "提成绩效"],
  ["extra_amount", "额外金额"],
  ["remarks", "备注"],
] as const;
export type AttendanceValues = Record<(typeof attendanceFields)[number][0], string>;

export function normalizeAttendanceValues(values?: Record<string, unknown> | null): AttendanceValues {
  return Object.fromEntries(attendanceFields.map(([field]) => [field, String(values?.[field] ?? "")])) as AttendanceValues;
}

export type AttendanceFieldKey = keyof AttendanceValues;
export type AttendanceRowValidation = {
  messages: string[];
  fields: AttendanceFieldKey[];
};

const isFiniteNumberText = (value: string) => {
  const trimmed = value.trim();
  return Boolean(trimmed) && Number.isFinite(Number(trimmed));
};

export function validateAttendanceRow(
  values: AttendanceValues,
  options?: { department?: boolean },
): AttendanceRowValidation {
  const messages: string[] = [];
  const fields: AttendanceFieldKey[] = [];
  const add = (message: string, ...badFields: AttendanceFieldKey[]) => {
    if (!messages.includes(message)) messages.push(message);
    for (const field of badFields) if (!fields.includes(field)) fields.push(field);
  };
  if (!["线上", "线下"].includes(values.employee_type.trim())) {
    add("员工类型须为线上或线下", "employee_type");
  }
  const badDays = (["wage_days", "attendance_days"] as const).filter((field) => {
    const text = values[field].trim();
    return !text || !Number.isFinite(Number(text)) || Number(text) < 0;
  });
  if (badDays.length) {
    add("工资天数和出勤天数必填且须为非负数", ...badDays);
  }
  const badAmounts = (["performance_amount", "extra_amount"] as const).filter(
    (field) => values[field].trim() && !isFiniteNumberText(values[field]),
  );
  if (badAmounts.length) {
    add("提成/绩效和额外金额须为数字或留空", ...badAmounts);
  }
  if (values.extra_amount.trim() && !values.remarks.trim()) {
    add("额外金额须填写备注", "remarks");
  }
  if (options?.department && !values.remarks.trim()) {
    add("部门/交付线出勤必须备注工作内容", "remarks");
  }
  return { messages, fields };
}

export const displayValue = (value: unknown) =>
  value === null || value === undefined || value === "" ? "—" : String(value);

const changeKinds: Record<string, string> = {
  ONLINE: "飞书表格导入",
  ROSTER: "手工填报",
  ROW_EDIT: "单条修改",
  MIGRATION: "历史迁入",
};
export const monthChangeKind = (value: string) => changeKinds[value] ?? "—";

export const monthStatus = (value: string, errorCount = 0) =>
  (
    ({
      QUEUED: "等待读取",
      RUNNING: "正在读取",
      PREVIEW: "待核对确认",
      PENDING_REVIEW: "待人事审核",
      APPLIED: "已生效",
      APPROVED: "已批准",
      REJECTED: "已驳回",
      FAILED: errorCount > 0 ? "校验未通过" : "读取失败",
      CANCELLED: "已取消",
      RESTRICTED: "部分范围受限",
    }) as Record<string, string>
  )[value] || value;
const reasons: Record<string, string> = {
  department_unavailable: "部门/交付线不在可提报范围或标准名称不存在",
  department_ambiguous: "部门/交付线名称不唯一，请联系维护人员核对标准对象",
  department_work_remarks_required: "部门/交付线出勤必须备注工作内容",
  project_name_mismatch: "项目编号与项目名称不一致，请修改源表",
  project_unavailable: "项目编号无效或不在当前可提报范围，不会按部门处理",
  invalid_project_code: "项目编号格式无效，请修改源表",
  duplicate_employee: "同一归集对象内工号重复",
  unknown_employee_no: "员工编号在人员主库中不存在或不唯一",
  unidentified_person: "员工编号无法在对象人员名单中唯一识别",
  person_ineligible: "此人员不符合当前提报条件",
  ambiguous_external_employment: "外部人员性质未明确",
  ambiguous_external_identity: "外部身份不唯一",
  missing_employee_no: "缺少工号",
  no_project_role: "缺少项目角色",
  temporary_external_excluded: "临时外部兼职不支持提报",
  unverified_external_identity: "外部身份未核实",
  invalid_employee_type: "员工类型须为线上或线下",
  amount_requires_remarks: "额外金额须填写备注",
  no_valid_rows: "本次没有有效行，原有效数据保持不变，请修正后重新提报",
  missing_columns: "固定 10 列表头缺失，请核对第三行模板",
  missing_attendance_columns: "第 3 行表头与模板不符，请核对列序、星号和换行",
  invalid_attendance_headers: "第 3 行表头与模板不符，请检查 J 列后是否有多余表头",
  attendance_headers_not_found: "未找到第 3 行表头",
  incomplete_source: "出勤表读取不完整，请重新读取",
  source_too_large: "出勤表超出读取上限",
  invalid_source_rows: "出勤表行号异常，请核对源表",
  source_permission_denied: "飞书应用无权读取该表，请授权后重试",
  source_read_failed: "在线来源读取失败，请检查表格链接和读取授权",
  authorization_revoked: "当前出勤授权已撤销，请重新确认范围",
  retry_exhausted: "读取重试已用尽，请修正后重新提交",
  dispatch_timeout: "读取任务投递超时，请刷新或重试",
};
export const sourceFieldLabels: Record<string, string> = {
  employee_no: "员工编号",
  name: "成员",
  employee_type: "员工类型",
  wage_days: "工资天数",
  attendance_days: "出勤总天数",
  performance_amount: "提成/绩效",
  extra_amount: "额外金额",
  remarks: "备注",
  project_manager: "项目负责人",
  project_code: "项目编号",
  project_name: "项目名称",
};
export function monthReason(value: string) {
  if (reasons[value]) return reasons[value];
  const [kind, field] = value.split(":");
  const prefix: Record<string, string> = {
    required: "必填",
    formula_error: "公式计算失败",
    invalid_number: "数字无效",
    invalid_text: "文本无效",
  };
  return prefix[kind] && sourceFieldLabels[field]
    ? `${prefix[kind]}：${sourceFieldLabels[field]}`
    : "校验未通过，请核对源表或刷新状态";
}
