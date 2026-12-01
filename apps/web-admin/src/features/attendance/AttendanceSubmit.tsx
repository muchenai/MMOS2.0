import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Input,
  Segmented,
  Space,
  Typography,
} from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import {
  AttendanceRosterForm,
  type RosterValues,
} from "./AttendanceRosterForm";
import { normalizeAttendanceValues, rowErrors } from "./presentation";
import { attendanceApi } from "./api";
export type SubmitMethod = "ONLINE" | "ROSTER";
type SubmitFormProps = {
  roster: Schema["AttendanceRosterOut"];
  onSaved: (value: Schema["AttendanceSubmissionOut"]) => void;
  onDenied: (error: Error) => void;
  /** Fixed by the caller's own method picker; the inner switch is then hidden. */
  method?: SubmitMethod;
  /** The caller already shows project and month, so only the PM line is kept. */
  compactContext?: boolean;
  onPendingChange?: (pending: boolean) => void;
};
function SubmitForm({
  roster,
  onSaved,
  onDenied,
  method: fixedMethod,
  compactContext,
  onPendingChange,
}: SubmitFormProps) {
  const [ownMethod, setOwnMethod] = useState<SubmitMethod>("ONLINE"),
    [url, setUrl] = useState(""),
    [validation, setValidation] = useState(""),
    [confirmed, setConfirmed] = useState(false);
  const [values, setValues] = useState<RosterValues>(() =>
    Object.fromEntries(
      roster.items
        .filter((item) => item.eligible)
        .map((item) => [
          item.person_key,
          {
            ...normalizeAttendanceValues(item.roles.length === 1 ? item.effective_values?.[item.roles[0]] : {}),
            role: item.roles.length === 1 ? item.roles[0] : "",
          },
        ]),
    ),
  );
  const [nonce, setNonce] = useState(createIdempotencyKey);
  const mutation = useMutation(onDenied);
  const method = fixedMethod ?? ownMethod;
  const [seenMethod, setSeenMethod] = useState(method);
  if (seenMethod !== method) {
    // A method switch from the caller is a new request, like the inner switch.
    setSeenMethod(method);
    setNonce(createIdempotencyKey());
    setValidation("");
    setConfirmed(false);
  }
  const pending = mutation.pending;
  useEffect(() => {
    if (!onPendingChange) return;
    onPendingChange(pending);
    return () => onPendingChange(false);
  }, [pending, onPendingChange]);
  const invalid = Object.values(values).filter(
    (item) => rowErrors(item, item.role).length,
  ).length;
  const change = () => {
    setNonce(createIdempotencyKey());
    setValidation("");
    setConfirmed(false);
  };
  const submit = () => {
    if (method === "ONLINE") {
      try {
        const parsed = new URL(url);
        if (
          !parsed.searchParams.get("view") &&
          !parsed.searchParams.get("sheet")
        )
          throw new Error();
      } catch {
        setValidation("请提供含 sheet 或 view 参数的飞书表格链接");
        return;
      }
    }
    if (
      method === "ROSTER" &&
      (!Object.keys(values).length || (invalid && !confirmed))
    ) {
      setValidation(
        !Object.keys(values).length
          ? "暂无可提报人员"
          : "请确认异常行保留原有效值",
      );
      return;
    }
    void mutation.run(
      () =>
        attendanceApi.submit({
          project_id: roster.project_id,
          month: roster.month,
          idempotency_key: nonce,
          source_url: method === "ONLINE" ? url.trim() : "",
          rows:
            method === "ROSTER"
              ? roster.items
                  .filter((item) => item.eligible)
                  .map((item) => ({
                    person_key: item.person_key,
                    employee_no: item.employee_no,
                    ...values[item.person_key],
                  }))
              : null,
          role_choices: Object.fromEntries(
            Object.entries(values)
              .filter(([, v]) => v.role)
              .map(([key, v]) => [key, v.role]),
          ),
        }),
      onSaved,
    );
  };
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {compactContext ? (
        <Typography.Text type="secondary">
          项目编号 {roster.project_code} · PM {roster.pm_name || "—"}
        </Typography.Text>
      ) : (
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, sm: 2 }}
        items={[
          {
            key: "code",
            label: "项目编号",
            children: (
              <Input
                aria-label="提报项目编号"
                disabled
                value={roster.project_code}
              />
            ),
          },
          {
            key: "name",
            label: "项目名称",
            children: (
              <Input
                aria-label="提报项目名称"
                disabled
                value={roster.project_name}
              />
            ),
          },
          {
            key: "month",
            label: "统计月",
            children: (
              <Input aria-label="提报统计月" disabled value={roster.month} />
            ),
          },
          {
            key: "pm",
            label: "PM",
            children: (
              <Input
                aria-label="提报PM"
                disabled
                value={roster.pm_name || "—"}
              />
            ),
          },
        ]}
      />
      )}
      {!fixedMethod && (
        <Segmented
          disabled={mutation.pending}
          value={method}
          options={[
            { value: "ONLINE", label: "飞书表格导入" },
            { value: "ROSTER", label: "手工填报" },
          ]}
          onChange={(value) => {
            setOwnMethod(value as SubmitMethod);
            change();
          }}
        />
      )}
      {method === "ONLINE" ? (
        <>
          <label>
            飞书出勤表格链接
            <Input
              aria-label="飞书出勤表格链接"
              value={url}
              disabled={mutation.pending}
              onChange={(event) => {
                setUrl(event.target.value);
                change();
              }}
            />
          </label>
          {roster.items
            .filter((item) => item.eligible && item.roles.length > 1)
            .map((item) => (
              <label key={item.person_key}>
                {item.name} 项目角色
                <select
                  className="attendance-select"
                  aria-label={`${item.name} 项目角色`}
                  value={values[item.person_key].role}
                  disabled={mutation.pending}
                  onChange={(event) => {
                    setValues({
                      ...values,
                      [item.person_key]: {
                        ...values[item.person_key],
                        role: event.target.value,
                      },
                    });
                    change();
                  }}
                >
                  <option value="">请选择角色</option>
                  {item.roles.map((role) => (
                    <option key={role}>{role}</option>
                  ))}
                </select>
              </label>
            ))}
        </>
      ) : (
        <>
          <AttendanceRosterForm
            roster={roster}
            values={values}
            disabled={mutation.pending}
            onChange={(next) => {
              setValues(next);
              change();
            }}
          />
          <p>
            可提报 {Object.keys(values).length - invalid} 人；异常 {invalid}{" "}
            人。异常行保持旧值，正常行仍可生效。
          </p>
          {invalid > 0 && (
            <Checkbox
              aria-label="确认异常行保留原有效值"
              checked={confirmed}
              disabled={mutation.pending}
              onChange={(event) => setConfirmed(event.target.checked)}
            >
              确认异常行保留原有效值
            </Checkbox>
          )}
        </>
      )}
      {(validation || mutation.error) && (
        <Alert
          type="error"
          showIcon
          title={validation || mutation.error?.message}
        />
      )}
      <Button
        type="primary"
        loading={mutation.pending}
        disabled={mutation.pending || !roster.can_submit}
        onClick={submit}
      >
        {method === "ONLINE" ? "读取并提报" : "提报全员数据"}
      </Button>
    </Space>
  );
}
export function AttendanceSubmit(props: SubmitFormProps) {
  const [revoked, setRevoked] = useState(false);
  useEffect(() => {
    const clear = () => setRevoked(true);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  return revoked ? (
    <Alert type="warning" title="权限已变化，请重新打开提报。" />
  ) : (
    <SubmitForm {...props} />
  );
}
