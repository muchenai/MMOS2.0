import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, App, Button, Form, Input, Modal, Space, Typography } from "antd";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { startupApi } from "./startupApi";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { safeLink } from "./fieldDefinitions";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { ProjectOutputConfig } from "./ProjectOutputConfig";
import { refreshTodos } from "../todos/api";
import type { Schema } from "./api";

function ManagementForm({ detail, onSaved, onDenied, onPending }: { detail: Schema["ProjectStartupOut"]; onSaved: () => void; onDenied: (error: Error) => void; onPending: (pending: boolean) => void }) {
  const mutation = useMutation(onDenied);
  const { message } = App.useApp();
  const command = useRef<{ url: string; key: string } | null>(null);
  useEffect(() => { onPending(mutation.pending); }, [mutation.pending, onPending]);
  return <Form layout="vertical" initialValues={{ url: detail.management_document_url || detail.links.MANAGEMENT?.url || "" }} onFinish={({ url }: { url: string }) => {
    const value = url.trim();
    if (!command.current || command.current.url !== value) command.current = { url: value, key: createIdempotencyKey() };
    void mutation.run(() => startupApi.submit(detail.project_id, { kind: "MANAGEMENT", url: value, version: detail.project_version, idempotency_key: command.current!.key }), () => { onSaved(); void message.success("管理文档已保存"); });
  }}>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    <Form.Item label="项目管理文档链接" name="url" rules={[{ required: true, whitespace: true, message: "请填写链接" }, { type: "url", message: "请填写有效链接" }, { pattern: /^https?:\/\//i, message: "仅支持 HTTP(S) 链接" }]}><Input disabled={mutation.pending} maxLength={2000} placeholder="https://" /></Form.Item>
    <Button htmlType="submit" loading={mutation.pending}>保存管理文档</Button>
  </Form>;
}

export function ProjectDocuments({ projectId, onChanged, onDenied, focusKind }: { projectId: number; onChanged: () => void; onDenied: (error: Error) => void; focusKind?: "MANAGEMENT" | "OUTPUT" }) {
  const state = useResource(useCallback((signal: AbortSignal) => startupApi.detail(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const [open, setOpen] = useState(Boolean(focusKind));
  const changedInDialog = useRef(false);
  const [managementPending, setManagementPending] = useState(false);
  const [outputPending, setOutputPending] = useState(false);
  useEffect(() => { const close = () => setOpen(false); window.addEventListener(PERMISSIONS_CHANGED_EVENT, close); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); }, []);
  const denied = (error: Error) => { setOpen(false); state.deny(error); onDenied(error); };
  const repair = useMutation(denied);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const detail = state.data;
  const changed = () => { changedInDialog.current = true; refreshTodos(); state.reload(); };
  const management = detail.management_document_url || detail.links.MANAGEMENT?.url || "";
  const conditions: Record<string, string> = { MANAGEMENT: "管理文档", OUTPUT: "产出表", QUOTATION: "报价", SIGNING: "签单确认" };
  return <section aria-label="项目文档">
    <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 16 }}><Button onClick={() => setOpen(true)}>维护文档</Button></div>
    <dl className="pd-field-grid">
      <div className="pd-field"><dt>管理文档</dt><dd>{safeLink(management) ? <a href={management} target="_blank" rel="noreferrer">打开管理文档</a> : "—"}</dd></div>
      <div className="pd-field"><dt>激励方案</dt><dd>暂未接入</dd></div>
      <div className="pd-field"><dt>出勤表链接</dt><dd>{safeLink(detail.latest_attendance_url || "") ? <a href={detail.latest_attendance_url} target="_blank" rel="noreferrer">查看最近出勤表</a> : "—"}</dd></div>
    </dl>
    <Modal title="维护文档" open={open} destroyOnHidden footer={null} width={720} style={{ maxWidth: "calc(100vw - 32px)" }} onCancel={() => { if (!managementPending && !outputPending && !repair.pending) { setOpen(false); if (changedInDialog.current) { changedInDialog.current = false; onChanged(); } } }}>
      {open && <Space orientation="vertical" size="large" style={{ width: "100%" }}>
        {detail.project_status === "WAITING_START" && <Alert type="info" showIcon title="资料与适用签单条件齐全后自动启动" description={detail.missing_conditions.length ? `待完成：${detail.missing_conditions.map(key => conditions[key] ?? key).join("、")}` : undefined} />}
        {detail.progression_status === "FAILED" && <Alert type="warning" title="资料已保存，流程更新未完成" action={detail.can_retry ? <Button loading={repair.pending} onClick={() => void repair.run(() => startupApi.retry(projectId), changed)}>重试更新</Button> : undefined} />}
        {repair.error && <Alert type="error" title={repair.error.message} />}
        <section><Typography.Title level={5}>管理文档</Typography.Title>{detail.can_submit_management ? <ManagementForm key={management} detail={detail} onSaved={changed} onDenied={denied} onPending={setManagementPending} /> : <Typography.Text type="secondary">当前状态或权限不允许修改管理文档，请由项目所属 PM 维护。</Typography.Text>}</section>
        <ProjectOutputConfig projectId={projectId} embedded initialUrl={detail.links.OUTPUT?.url} onSaved={changed} onPendingChange={setOutputPending} />
      </Space>}
    </Modal>
  </section>;
}
