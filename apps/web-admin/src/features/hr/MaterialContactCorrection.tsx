import { useCallback, useRef, useState } from "react";
import { Alert, Button, Form, Input, Pagination, Select, Space, Spin, Typography } from "antd";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { hrApi, type SubmittedOnboardingMaterial } from "./api";

type Access = NonNullable<SubmittedOnboardingMaterial["contact_correction" | "education_correction"]>;
type FormValues = Partial<Record<Access["fields"][number]["key"], string>> & { reason: string };

export function MaterialCorrection({ intakeId, access, category, deny, reload, onSaved }: {
  intakeId: number; access: Access; category: "contact" | "education";
  deny: (error: Error) => void; reload: () => void; onSaved: () => void;
}) {
  const education = category === "education";
  const label = education ? "学历与能力资料" : "联系资料";
  const save = education ? hrApi.correctMaterialEducation : hrApi.correctMaterialContacts;
  const readHistory = education ? hrApi.materialEducationHistory : hrApi.materialContactHistory;
  const [editing, setEditing] = useState(false);
  const [history, setHistory] = useState(false);
  const [validation, setValidation] = useState("");
  const attempt = useRef<{ content: string; id: string } | null>(null);
  const mutation = useMutation(deny);
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;

  function submit(values: FormValues) {
    const changes: Record<string, string> = {};
    for (const field of access.fields) {
      const value = (values[field.key] ?? "").trim();
      if (value === (field.value ?? "")) continue;
      if (!value) {
        setValidation("请填写" + field.label);
        return;
      }
      changes[field.key] = value;
    }
    if (Object.keys(changes).length === 0) {
      setValidation("请至少修改一项" + label);
      return;
    }
    setValidation("");
    const reason = values.reason.trim();
    const content = JSON.stringify([changes, reason, access.version]);
    if (attempt.current?.content !== content) {
      const id = createIdempotencyKey().replace(/^(\w{8})(\w{4})(\w{4})(\w{4})(\w{12})$/, "$1-$2-$3-$4-$5");
      attempt.current = { content, id };
    }
    const body = { changes, reason, expected_version: access.version, request_id: attempt.current.id };
    void mutation.run(() => save(intakeId, body), onSaved);
  }

  return <section aria-label={"入职" + label + "更正"}>
    <Space wrap>
      {!access.blocked_reason && !editing && <Button onClick={() => setEditing(true)}>更正{label}</Button>}
      {(access.has_history ?? access.version > 0) && <Button type="link" onClick={() => setHistory(!history)}>
        {history ? "收起更正记录" : education ? "查看学历与能力更正记录" : "查看更正记录"}
      </Button>}
    </Space>
    {access.blocked_reason && <Alert type="info" showIcon title={access.blocked_reason} />}
    {editing && <Form<FormValues> layout="vertical" disabled={mutation.pending || stale}
      initialValues={Object.fromEntries(access.fields.map(field => [field.key, field.value ?? ""]))} onFinish={submit}>
      {access.fields.map(field => <Form.Item key={field.key} name={field.key} label={field.label}
        extra={"needs_review" in field && field.needs_review ? "缺少有效值，请补齐" : undefined}>
        {"options" in field && field.options.length > 0
          ? <Select options={field.options.map(value => ({ value, label: value }))} />
          : <Input maxLength={field.max_length ?? undefined} />}
      </Form.Item>)}
      <Form.Item name="reason" label="更正原因" rules={[{ required: true, whitespace: true, message: "请填写更正原因" }]}>
        <Input.TextArea maxLength={300} />
      </Form.Item>
      {(validation || mutation.error) && <Alert type={stale ? "warning" : "error"} showIcon title={validation || mutation.error?.message} />}
      <Space>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>保存更正</Button>
        {stale ? <Button disabled={false} onClick={reload}>重新读取资料</Button> :
          <Button onClick={() => { setEditing(false); setValidation(""); }}>取消</Button>}
      </Space>
    </Form>}
    {history && <CorrectionHistory intakeId={intakeId} readHistory={readHistory} />}
  </section>;
}

function CorrectionHistory({ intakeId, readHistory }: {
  intakeId: number; readHistory: typeof hrApi.materialContactHistory;
}) {
  const [page, setPage] = useState(1);
  const load = useCallback((signal: AbortSignal) => readHistory(intakeId, (page - 1) * 20, signal), [intakeId, page, readHistory]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  if (state.error) return <ResourceState error={state.error} reload={state.reload} />;
  if (!state.data) return <Spin />;
  return <section aria-label="更正记录">
    {state.data.items.map(row => <div key={row.version}>
      <Typography.Text strong>{formatDateTime(row.created_at)} · {row.actor_name}</Typography.Text>
      <ul>{row.changes.map(change => <li key={change.label}>
        {change.label}：{change.before || "未填写"} → {change.after}
      </li>)}</ul>
      <Typography.Paragraph>更正原因：{row.reason}</Typography.Paragraph>
    </div>)}
    <Pagination hideOnSinglePage showSizeChanger={false} current={page} pageSize={20}
      total={state.data.count} onChange={setPage} />
  </section>;
}
