import { useRef, useState, type ReactNode } from "react";
import { Alert, App, Button, Checkbox, Form, Input, Modal, Space } from "antd";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { erpApi } from "../../shared/api/client";
import { ApiError, result, type Schema } from "./api";

type Command = Schema["DeliveryAction"]["action"];
const labels: Record<Command, string> = {
  ESTABLISH: "", START: "开始执行", FINAL_REVIEW: "发起最终验收",
  REOPEN: "退回执行", SETTLE: "进入结算", CLOSE: "确认结项",
  PAUSE: "项目暂停", RESUME: "项目恢复", UPDATE_PLAN: "补充执行计划",
  STAGE_DELIVER: "阶段交付", FINAL_DELIVER: "最终交付", CONFIRM_OPERATING: "确认仍进行中",
};
const urlRules = [{ required: true, message: "请填写资料链接" }, { type: "url" as const, message: "请填写有效的 HTTP(S) 链接" }];

export function ProjectLifecycle({ projectId, projectVersion, flowRevision = 1, executionPlan = "", onChanged, onDenied, actions, renderActions }: { renderActions?: (items: { key: string; label: string; disabled: boolean; onClick: () => void }[]) => ReactNode; actions: readonly Command[]; projectVersion: number; flowRevision?: number; executionPlan?: string; projectId: number; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [command, setCommand] = useState<Command | null>(null);
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const requestKey = useRef(createIdempotencyKey());
  const [error, setError] = useState("");
  const [form] = Form.useForm<Schema["DeliveryAction"]>();
  const { message } = App.useApp();
  if (command && !actions.includes(command)) setCommand(null);
  const submit = async (values: Partial<Schema["DeliveryAction"]>, action = command) => {
    if (!action || !actions.includes(action) || pending.current) return;
    pending.current = true;
    setSaving(true); setError("");
    try {
      await result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/delivery-action", {
        params: { path: { project_id: projectId } },
        body: { reason: "", internal_approval_url: "", customer_confirmation_url: "", archive_url: "", scope_complete: false, project_plan: "", ...values, action, version: projectVersion, idempotency_key: flowRevision >= 7 ? requestKey.current : "" },
      }));
      message.success("项目状态已更新"); setCommand(null); onChanged();
    } catch (caught) {
      if (caught instanceof ApiError && [401, 403, 404].includes(caught.status)) { onDenied(caught); setCommand(null); }
      else setError(caught instanceof Error ? caught.message : "操作失败，请重试");
    } finally { pending.current = false; setSaving(false); }
  };
  const items = actions.filter(action => labels[action]).map(action => ({
    key: action, label: labels[action], disabled: saving, onClick: () => {
      requestKey.current = createIdempotencyKey();
      if ((action === "PAUSE" && flowRevision < 7) || ["RESUME", "CONFIRM_OPERATING", "STAGE_DELIVER", "FINAL_DELIVER"].includes(action)) { void submit({}, action); return; }
      form.resetFields(); setError(""); setCommand(action);
    },
  }));
  return <>
    {error && !command && <Alert type="error" title={error} />}
    {renderActions ? renderActions(items) : <Space wrap>{items.map(item => <Button key={item.key} disabled={item.disabled} onClick={item.onClick}>{item.label}</Button>)}</Space>}
    <Modal title={command ? labels[command] : "项目流转"} open={Boolean(command)} onCancel={() => !saving && setCommand(null)} onOk={() => form.submit()} confirmLoading={saving} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={submit}>
        {error && <Alert type="error" title={error} />}
        {command === "FINAL_REVIEW" && <Form.Item name="scope_complete" valuePropName="checked" rules={[{ validator: (_, value) => value ? Promise.resolve() : Promise.reject(new Error("请确认全部交付范围已提交")) }]}><Checkbox>全部交付范围已提交，进入最终验收</Checkbox></Form.Item>}
        {command === "UPDATE_PLAN" && <Form.Item name="project_plan" label="执行计划" initialValue={executionPlan} rules={[{ required: true, whitespace: true, message: "请填写执行计划" }]}><Input.TextArea maxLength={4000} rows={5} /></Form.Item>}
        {command === "CLOSE" && <>
          <Alert type="info" title="结项前将核对全部验收、开票、应收余额和未分配回款。" />
          <Form.Item name="archive_url" label="项目归档资料" rules={urlRules}><Input /></Form.Item>
        </>}
        <Form.Item name="reason" label={command === "PAUSE" ? "暂停原因" : "操作说明"} rules={[{ required: true, whitespace: true, message: command === "PAUSE" ? "请填写暂停原因" : "请填写操作说明" }]}><Input.TextArea showCount maxLength={1000} rows={3} /></Form.Item>
      </Form>
    </Modal>
  </>;
}
