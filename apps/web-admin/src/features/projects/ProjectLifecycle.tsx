import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, App, Button, Checkbox, Form, Input, Modal, Space } from "antd";
import { erpApi } from "../../shared/api/client";
import { ApiError, result, type Schema } from "./api";
import { useResource } from "./useResource";

type Command = Schema["DeliveryAction"]["action"];
const labels: Record<Command, string> = {
  ESTABLISH: "", START: "开始执行", FINAL_REVIEW: "发起最终验收",
  REOPEN: "退回执行", SETTLE: "进入结算", CLOSE: "确认结项",
  PAUSE: "项目暂停", RESUME: "项目恢复", UPDATE_PLAN: "补充执行计划",
};
const urlRules = [{ required: true, message: "请填写资料链接" }, { type: "url" as const, message: "请填写有效的 HTTP(S) 链接" }];

export function ProjectLifecycle({ projectId, onChanged, onDenied, actions }: { actions?: readonly Command[]; projectId: number; onChanged: () => void; onDenied: (error: Error) => void }) {
  const loader = useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement-summary", { params: { path: { project_id: projectId } }, signal })), [projectId]);
  const state = useResource(loader);
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  const [command, setCommand] = useState<Command | null>(null);
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const [error, setError] = useState("");
  const [form] = Form.useForm<Schema["DeliveryAction"]>();
  const { message } = App.useApp();
  const submit = async (values: Partial<Schema["DeliveryAction"]>, action = command) => {
    if (!action || !state.data || pending.current) return;
    pending.current = true;
    setSaving(true); setError("");
    try {
      await result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/delivery-action", {
        params: { path: { project_id: projectId } },
        body: { reason: "", internal_approval_url: "", customer_confirmation_url: "", archive_url: "", scope_complete: false, project_plan: "", ...values, action, version: state.data.project_version },
      }));
      message.success("项目状态已更新"); setCommand(null); state.reload(); onChanged();
    } catch (caught) {
      if (caught instanceof ApiError && [401, 403, 404].includes(caught.status)) { state.deny(caught); onDenied(caught); setCommand(null); }
      else setError(caught instanceof Error ? caught.message : "操作失败，请重试");
    } finally { pending.current = false; setSaving(false); }
  };
  if (!state.data) return state.error ? <Alert type="error" title="项目流转信息加载失败" action={<Button onClick={state.reload}>重试</Button>} /> : null;
  return <>
    {error && !command && <Alert type="error" title={error} />}
    <Space wrap>{state.data.lifecycle_actions.filter((value) => !actions || actions.includes(value as Command)).map((value) => {
      const action = value as Command;
      return labels[action] ? <Button key={action} disabled={saving} onClick={() => {
        if (action === "PAUSE" || action === "RESUME") { void submit({}, action); return; }
        form.resetFields(); setError(""); setCommand(action);
      }}>{labels[action]}</Button> : null;
    })}</Space>
    <Modal title={command ? labels[command] : "项目流转"} open={Boolean(command)} onCancel={() => !saving && setCommand(null)} onOk={() => form.submit()} confirmLoading={saving} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={submit}>
        {error && <Alert type="error" title={error} />}
        {command === "FINAL_REVIEW" && <Form.Item name="scope_complete" valuePropName="checked" rules={[{ validator: (_, value) => value ? Promise.resolve() : Promise.reject(new Error("请确认全部交付范围已提交")) }]}><Checkbox>全部交付范围已提交，进入最终验收</Checkbox></Form.Item>}
        {command === "UPDATE_PLAN" && <Form.Item name="project_plan" label="执行计划" initialValue={state.data.execution_plan || ""} rules={[{ required: true, whitespace: true, message: "请填写执行计划" }]}><Input.TextArea maxLength={4000} rows={5} /></Form.Item>}
        {command === "CLOSE" && <>
          <Alert type="info" title="结项前将核对全部验收、开票、应收余额和未分配回款。" />
          <Form.Item name="archive_url" label="项目归档资料" rules={urlRules}><Input /></Form.Item>
        </>}
        <Form.Item name="reason" label="操作说明" rules={[{ required: true, whitespace: true, message: "请填写操作说明" }]}><Input.TextArea maxLength={2000} rows={3} /></Form.Item>
      </Form>
    </Modal>
  </>;
}
