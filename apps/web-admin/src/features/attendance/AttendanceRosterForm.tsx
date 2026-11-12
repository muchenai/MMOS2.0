import { Alert, Input, Table } from "antd";
import type { Schema } from "../projects/api";
import {
  attendanceFields,
  emptyValues,
  attendanceReason,
  rowErrors,
  type AttendanceValues,
} from "./presentation";
export type RosterValues = Record<string, AttendanceValues & { role: string }>;
export function AttendanceRosterForm({
  roster,
  values,
  onChange,
  disabled,
}: {
  roster: Schema["AttendanceRosterOut"];
  values: RosterValues;
  onChange: (value: RosterValues) => void;
  disabled: boolean;
}) {
  const update = (key: string, field: string, value: string) =>
    onChange({ ...values, [key]: { ...values[key], [field]: value } });
  return (
    <>
      <Alert
        type="info"
        showIcon
        title="完整清单全部提报；异常行保留原有效值，不会覆盖其他人员。"
      />
      <Table
        rowKey="person_key"
        size="small"
        pagination={false}
        scroll={{ x: 1450 }}
        dataSource={roster.items.filter((item) => item.eligible)}
        columns={[
          {
            title: "工号",
            dataIndex: "employee_no",
            fixed: "left",
            width: 110,
            render: (value) => value || "—",
          },
          { title: "姓名", dataIndex: "name", fixed: "left", width: 110 },
          {
            title: "项目角色",
            width: 150,
            render: (_, item) => (
              <select
                className="attendance-select"
                aria-label={`${item.name} 项目角色`}
                value={values[item.person_key].role}
                disabled={disabled || item.roles.length === 1}
                onChange={(event) =>
                  onChange({ ...values, [item.person_key]: { ...emptyValues(), ...(item.effective_values?.[event.target.value] ?? {}), role: event.target.value } })
                }
              >
                <option value="">请选择角色</option>
                {item.roles.map((role) => (
                  <option key={role}>{role}</option>
                ))}
              </select>
            ),
          },
          ...attendanceFields.map(([field, label]) => ({
            title: label,
            width: field === "remarks" ? 220 : 140,
            render: (_: unknown, item: Schema["AttendanceRosterItem"]) =>
              field === "employee_type" ? (
                <select
                  className="attendance-select"
                  aria-label={`${item.name} ${label}`}
                  disabled={disabled}
                  value={values[item.person_key][field]}
                  onChange={(event) =>
                    update(item.person_key, field, event.target.value)
                  }
                >
                  <option value="">请选择类型</option>
                  <option>线上</option>
                  <option>线下</option>
                </select>
              ) : (
                <Input
                  aria-label={`${item.name} ${label}`}
                  disabled={disabled}
                  inputMode={field === "remarks" ? "text" : "decimal"}
                  value={values[item.person_key][field]}
                  onChange={(event) =>
                    update(item.person_key, field, event.target.value)
                  }
                />
              ),
          })),
          {
            title: "行校验",
            width: 260,
            render: (_, item) =>
              rowErrors(
                values[item.person_key],
                values[item.person_key].role,
              ).join("；") || "可提报",
          },
        ]}
      />
      {roster.items
        .filter((item) => !item.eligible)
        .map((item) => (
          <Alert
            key={item.person_key}
            type="warning"
            title={`${item.name}：${attendanceReason(item.reason)}`}
          />
        ))}
    </>
  );
}
