import { reasonTextAreaProps } from "@mmos/ui";
import { useRef, useState, type ReactNode } from "react";
import { Alert, Button, Form, Input, Modal, Space } from "antd";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { erpApi } from "../../shared/api/client";
import { ApiError, result, type Schema } from "./api";

type Command = Schema["DeliveryAction"]["action"];
const labels: Record<Command, string> = {
  PAUSE: "项目暂停",
  RESUME: "项目恢复",
  CONFIRM_OPERATING: "确认仍进行中",
};

export function ProjectLifecycle({ projectId, projectVersion, onChanged, onDenied, actions, renderActions }: { renderActions?: (items: { key: string; label: string; disabled: boolean; onClick: () => void }[]) => ReactNode; actions: readonly Command[]; projectVersion: number; flowRevision?: number; executionPlan?: string; projectId: number; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [command, setCommand] = useState<Command | null>(null);
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const requestKey = useRef(createIdempotencyKey());
  const [error, setError] = useState("");
  const [form] = Form.useForm<Schema["DeliveryAction"]>();
  if (command && !actions.includes(command)) setCommand(null);
  const submit = async (values: Partial<Schema["DeliveryAction"]>, action = command) => {
    if (!action || !actions.includes(action) || pending.current) return;
    pending.current = true;
    setSaving(true); setError("");
    try {
      await result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/delivery-action", {
        params: { path: { project_id: projectId } },
        body: { reason: "", ...values, action, version: projectVersion, idempotency_key: requestKey.current },
      }));
      setCommand(null); onChanged();
    } catch (caught) {
      if (caught instanceof ApiError && [401, 403, 404].includes(caught.status)) { onDenied(caught); setCommand(null); }
      else setError(caught instanceof Error ? caught.message : "操作失败，请重试");
    } finally { pending.current = false; setSaving(false); }
  };
  const items = actions.filter(action => labels[action]).map(action => ({
    key: action, label: labels[action], disabled: saving, onClick: () => {
      requestKey.current = createIdempotencyKey();
      if (["RESUME", "CONFIRM_OPERATING"].includes(action)) { void submit({}, action); return; }
      form.resetFields(); setError(""); setCommand(action);
    },
  }));
  return <>
    {error && !command && <Alert type="error" title={error} />}
    {renderActions ? renderActions(items) : <Space wrap>{items.map(item => <Button key={item.key} disabled={item.disabled} onClick={item.onClick}>{item.label}</Button>)}</Space>}
    <Modal title={command ? labels[command] : "项目流转"} open={Boolean(command)} onCancel={() => !saving && setCommand(null)} onOk={() => form.submit()} confirmLoading={saving} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={submit}>
        {error && <Alert type="error" title={error} />}
        <Form.Item name="reason" label="暂停原因" rules={[{ required: true, whitespace: true, message: "请填写暂停原因" }]}><Input.TextArea {...reasonTextAreaProps} rows={3} /></Form.Item>
      </Form>
    </Modal>
  </>;
}
