import { expect, it } from "vitest";
import { monthReason, validateAttendanceRow } from "./presentation";
it("explains department and strict template errors without exposing internal codes", () => {
  expect(monthReason("department_unavailable")).toBe(
    "部门/交付线不在可提报范围或标准名称不存在",
  );
  expect(monthReason("required:employee_no")).toBe("必填：员工编号");
  expect(monthReason("missing_attendance_columns")).toBe("第 3 行表头与模板不符，请核对列序、星号和换行");
  expect(monthReason("invalid_attendance_headers")).toContain("多余表头");
  expect(monthReason("attendance_headers_not_found")).toBe("未找到第 3 行表头");
  expect(monthReason("source_read_failed")).toContain("读取授权");
  expect(monthReason("source_permission_denied")).toContain("飞书应用无权读取该表");
  expect(monthReason("formula_error:attendance_days")).toBe("公式计算失败：出勤总天数");
  expect(monthReason("project_name_mismatch")).toBe(
    "项目编号与项目名称不一致，请修改源表",
  );
  expect(monthReason("unknown_upstream_code")).toBe(
    "校验未通过，请核对源表或刷新状态",
  );
});

it("allows wage_days and attendance_days above calendar days (e.g. 99) while blocking negative, non-numeric, invalid type, and missing remarks", () => {
  const base = {
    employee_type: "线上",
    wage_days: "99",
    attendance_days: "99",
    performance_amount: "",
    extra_amount: "",
    remarks: "",
  };
  expect(validateAttendanceRow(base)).toEqual({ messages: [], fields: [] });
  expect(validateAttendanceRow({ ...base, wage_days: "-1" }).fields).toContain("wage_days");
  expect(validateAttendanceRow({ ...base, attendance_days: "abc" }).fields).toContain("attendance_days");
  expect(validateAttendanceRow({ ...base, employee_type: "兼职" }).fields).toContain("employee_type");
  expect(validateAttendanceRow({ ...base, extra_amount: "100" }).fields).toContain("remarks");
  expect(validateAttendanceRow(base, { department: true }).fields).toContain("remarks");
});
