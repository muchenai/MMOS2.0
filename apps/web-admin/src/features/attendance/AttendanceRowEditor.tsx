import { useEffect, useState } from "react";
import { Alert, Button, Input, Space } from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { attendanceApi } from "./api";
import {
  attendanceFields,
  emptyValues,
  type AttendanceValues,
} from "./presentation";
type EditableRow =
  | Schema["AttendanceEffectiveRow"]
  | Schema["AttendanceRowOut"];
function Editor({
  row,
  context,
  onSaved,
  onDenied,
}: {
  row: EditableRow;
  context?: {
    project_code: string;
    project_name: string;
    month: string;
    pm_name: string;
  };
  onSaved: (value: Schema["AttendanceSubmissionOut"]) => void;
  onDenied: (error: Error) => void;
}) {
  const [values, setValues] = useState<AttendanceValues>(() => ({
    ...emptyValues(),
    ...Object.fromEntries(
      attendanceFields.map(([field]) => [field, row.values[field] ?? ""]),
    ),
  }));
  const [changes, setChanges] = useState<Partial<AttendanceValues>>({});
  const [nonce, setNonce] = useState(createIdempotencyKey),
    [validation, setValidation] = useState("");
  const mutation = useMutation(onDenied);
  const update = (field: keyof AttendanceValues, value: string) => {
    setValues((current) => ({ ...current, [field]: value }));
    setChanges((current) => {
      const next = { ...current };
      if (
        Object.hasOwn(row.values, field) &&
        value === (row.values[field] ?? "")
      )
        delete next[field];
      else next[field] = value;
      return next;
    });
    setNonce(createIdempotencyKey());
    setValidation("");
  };
  const save = () => {
    const errors: string[] = [];
    if (
      changes.employee_type !== undefined &&
      !["线上", "线下"].includes(changes.employee_type)
    )
      errors.push("员工类型须为线上或线下");
    for (const field of ["wage_days", "attendance_days"] as const) {
      const value = changes[field];
      if (
        value !== undefined &&
        (!value.trim() || !Number.isFinite(Number(value)) || Number(value) < 0)
      )
        errors.push(
          `${field === "wage_days" ? "工资" : "出勤"}天数必填且须为非负数`,
        );
    }
    for (const field of ["performance_amount", "extra_amount"] as const) {
      const value = changes[field];
      if (
        value !== undefined &&
        value.trim() &&
        !Number.isFinite(Number(value))
      )
        errors.push("金额须为数字");
    }
    // Sparse history can omit current effective fields; their validation remains server-owned.
    if (
      (changes.extra_amount !== undefined || changes.remarks !== undefined) &&
      (Object.hasOwn(row.values, "remarks") || changes.remarks !== undefined) &&
      values.extra_amount.trim() &&
      !values.remarks.trim()
    )
      errors.push("额外金额须填写备注");
    if (errors.length) {
      setValidation(errors.join("；"));
      return;
    }
    void mutation.run(
      () =>
        attendanceApi.edit("row_id" in row ? row.row_id : row.id, {
          version: row.version,
          idempotency_key: nonce,
          values: changes,
        }),
      onSaved,
    );
  };
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {[
        ...(context
          ? [
              ["项目编号", context.project_code],
              ["项目名称", context.project_name],
              ["统计月", context.month],
              ["PM", context.pm_name],
            ]
          : []),
        ["工号", row.employee_no],
        ["姓名", row.name],
        ["项目角色", row.role],
      ].map(([label, value]) => (
        <label key={label}>
          {label}
          <Input aria-label={label} disabled value={value} />
        </label>
      ))}
      {attendanceFields.map(([field, label]) => (
        <label key={field}>
          {label}
          {field === "employee_type" ? (
            <select
              className="attendance-select"
              aria-label={label}
              disabled={mutation.pending || !row.can_edit}
              value={values[field]}
              onChange={(event) => update(field, event.target.value)}
            >
              <option value="">请选择类型</option>
              <option>线上</option>
              <option>线下</option>
            </select>
          ) : (
            <Input
              aria-label={label}
              disabled={mutation.pending || !row.can_edit}
              value={values[field]}
              onChange={(event) => update(field, event.target.value)}
            />
          )}
        </label>
      ))}
      {(validation || mutation.error) && (
        <Alert type="error" title={validation || mutation.error?.message} />
      )}
      <Button
        type="primary"
        loading={mutation.pending}
        disabled={
          mutation.pending || !row.can_edit || !Object.keys(changes).length
        }
        onClick={save}
      >
        提交修改
      </Button>
    </Space>
  );
}
export function AttendanceRowEditor(props: Parameters<typeof Editor>[0]) {
  const [revoked, setRevoked] = useState(false);
  useEffect(() => {
    const clear = () => setRevoked(true);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  return revoked ? (
    <Alert type="warning" title="权限已变化，请重新打开修改。" />
  ) : (
    <Editor {...props} />
  );
}
