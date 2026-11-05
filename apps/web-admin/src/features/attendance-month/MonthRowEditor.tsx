import { useEffect, useState } from "react";
import { Alert, Button, Input, Space } from "antd";
import {
  attendanceFields,
  emptyValues,
  type AttendanceValues,
} from "../attendance/presentation";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
export type MonthEditableRow = {
  id: number;
  version: number;
  name: string;
  employee_no: string;
  target_name: string;
  values: Record<string, unknown>;
};
export function MonthRowEditor({
  row,
  ownerName,
  month,
  pending,
  onSave,
}: {
  row: MonthEditableRow;
  ownerName: string;
  month: string;
  pending: boolean;
  onSave: (id: number, version: number, values: AttendanceValues) => void;
}) {
  const [revoked, setRevoked] = useState(false);
  const [values, setValues] = useState<AttendanceValues>(() => ({
    ...emptyValues(),
    ...Object.fromEntries(
      attendanceFields.map(([field]) => [
        field,
        row.values[field] == null ? "" : String(row.values[field]),
      ]),
    ),
  }));
  const [validation, setValidation] = useState("");
  useEffect(() => {
    const revoke = () => setRevoked(true);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
  }, []);
  if (revoked)
    return <Alert type="warning" title="权限已变化，请重新打开修改。" />;
  const save = () => {
    if (!["线上", "线下"].includes(values.employee_type)) {
      setValidation("员工类型须为线上或线下");
      return;
    }
    if (
      ["wage_days", "attendance_days"].some((field) => {
        const value = values[field as keyof AttendanceValues];
        return (
          !value.trim() || !Number.isFinite(Number(value)) || Number(value) < 0
        );
      })
    ) {
      setValidation("工资天数和出勤天数必填且须为非负数");
      return;
    }
    if (values.extra_amount.trim() && !values.remarks.trim()) {
      setValidation("额外金额须填写备注");
      return;
    }
    if (
      [values.performance_amount, values.extra_amount].some(
        (value) => value.trim() && !Number.isFinite(Number(value)),
      )
    ) {
      setValidation("提成/绩效和额外金额须为数字或留空");
      return;
    }
    onSave(row.id, row.version, values);
  };
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {[
        ["归属 PM", ownerName],
        ["统计月", month],
        ["归集对象", row.target_name],
        ["工号", row.employee_no],
        ["姓名", row.name],
      ].map(([label, value]) => (
        <label key={label}>
          {label}
          <Input aria-label={label} value={value} disabled />
        </label>
      ))}
      {attendanceFields.map(([field, label]) => (
        <label key={field}>
          {label}
          <Input
            aria-label={label}
            value={values[field]}
            disabled={pending}
            onChange={(event) => {
              setValues({ ...values, [field]: event.target.value });
              setValidation("");
            }}
          />
        </label>
      ))}
      {validation && <Alert type="error" title={validation} />}
      <Button
        type="primary"
        disabled={pending}
        loading={pending}
        onClick={save}
      >
        提交修改
      </Button>
    </Space>
  );
}
