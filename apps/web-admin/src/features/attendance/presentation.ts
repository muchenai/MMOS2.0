export const attendanceFields = [
  ["employee_type", "员工类型"],
  ["wage_days", "工资天数"],
  ["attendance_days", "出勤天数"],
  ["performance_amount", "提成绩效"],
  ["extra_amount", "额外金额"],
  ["remarks", "备注"],
] as const;
export type AttendanceValues = Record<
  (typeof attendanceFields)[number][0],
  string
>;
export const emptyValues = (): AttendanceValues => ({
  employee_type: "",
  wage_days: "",
  attendance_days: "",
  performance_amount: "",
  extra_amount: "",
  remarks: "",
});
export function normalizeAttendanceValues(values?: Record<string, unknown> | null): AttendanceValues {
  return Object.fromEntries(
    attendanceFields.map(([field]) => [field, values?.[field] == null ? "" : String(values[field])]),
  ) as AttendanceValues;
}
export const displayValue = (value: unknown) =>
  value === null || value === undefined || value === "" ? "—" : String(value);
export const sourceLabel = (value: string) =>
  value === "ONLINE"
    ? "飞书表格导入"
    : value === "ROW_EDIT"
      ? "单行修改"
      : "手工填报";
const reasons: Record<string, string> = {
  temporary_external_excluded: "临时外部兼职不支持提报",
  ambiguous_external_employment: "外部人员性质未明确",
  unverified_external_identity: "外部身份未核实",
  ambiguous_external_identity: "外部身份不唯一",
  missing_employee_no: "缺少工号",
  no_project_role: "缺少项目角色",
  explicit_project_role_required: "须明确选择项目角色",
  invalid_employee_type: "员工类型须为线上或线下",
  amount_requires_remarks: "额外金额须填写备注",
  duplicate_employee: "同一人员重复",
  project_unavailable: "项目不可用",
  unidentified_person: "人员无法识别",
  permission_denied: "无修改权限",
  month_not_editable: "仅当前月或上个月可修改",
  immutable_identity_or_role_error: "身份或角色有误，不支持单行修改",
  stale_row: "该行已被后续提报替换",
  pending_key_conflict: "已有重叠待审批申请",
  no_valid_rows: "本次没有有效行，请修正后重新提报",
  missing_columns: "缺少标准表头",
  source_read_failed: "在线来源读取失败",
  authorization_revoked: "出勤授权已撤销",
  retry_exhausted: "在线读取重试已用尽",
  dispatch_timeout: "读取任务投递超时",
  dispatch_exhausted: "读取任务投递失败",
  immutable_or_unknown_field: "不支持修改身份或未知字段",
};
export function batchStatus(value: string) {
  return (
    (
      {
        SUPERSEDED: "已重新读取",
        QUEUED: "等待解析",
        RUNNING: "正在解析",
        SUCCEEDED: "待核对确认",
        FAILED: "解析失败",
        PENDING_REVIEW: "待 HR 审核",
        PARTIALLY_REJECTED: "部分驳回",
        REJECTED: "已驳回",
        COMPLETED: "已提交子单处理完成",
        RESTRICTED: "部分项目权限受限",
      } as Record<string, string>
    )[value] || "状态待确认"
  );
}
export function batchFailure(value: string) {
  return reasons[value] || "来源解析未完成，请核对源表后重新解析。";
}
export function batchRowReason(value: string) {
  if (value === "project_mismatch:project_name") return "项目名称不一致，已跳过";
  if (reasons[value]) return reasons[value];
  const [key, field] = value.split(":");
  const label =
    attendanceFields.find((item) => item[0] === field)?.[1] ||
    (
      { project_code: "项目编号", project_name: "项目名称" } as Record<
        string,
        string
      >
    )[field];
  const prefix = (
    {
      required: "必填",
      invalid_number: "数字无效",
      invalid_text: "文本无效",
      project_mismatch: "项目不符",
    } as Record<string, string>
  )[key];
  return prefix && label ? `${prefix}：${label}` : "数据校验未通过，请核对源表";
}
export function attendanceReason(value: string) {
  const [key, field] = value.split(":");
  return (
    reasons[value] ||
    (key === "required"
      ? "必填："
      : key === "invalid_number"
        ? "数字无效："
        : key === "project_mismatch"
          ? "项目不符："
          : "") +
      (attendanceFields.find((item) => item[0] === field)?.[1] ||
        field ||
        value)
  );
}
export function rowErrors(values: AttendanceValues, role: string) {
  const errors: string[] = [];
  if (!role) errors.push("须明确选择项目角色");
  if (!["线上", "线下"].includes(values.employee_type))
    errors.push("员工类型须为线上或线下");
  for (const field of ["wage_days", "attendance_days"] as const)
    if (
      !values[field].trim() ||
      !Number.isFinite(Number(values[field])) ||
      Number(values[field]) < 0
    )
      errors.push(
        `${field === "wage_days" ? "工资" : "出勤"}天数必填且须为非负数`,
      );
  for (const field of ["performance_amount", "extra_amount"] as const)
    if (values[field].trim() && !Number.isFinite(Number(values[field])))
      errors.push("金额须为数字");
  if (values.extra_amount.trim() && !values.remarks.trim())
    errors.push("额外金额须填写备注");
  return errors;
}
