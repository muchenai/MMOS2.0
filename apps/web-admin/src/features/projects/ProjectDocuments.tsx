import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { Alert, Button, Checkbox, Form, Input, Modal, Typography } from "antd";
import { CalendarOutlined, ExportOutlined, FileTextOutlined, TableOutlined } from "@ant-design/icons";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { startupApi } from "./startupApi";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { safeLink } from "./fieldDefinitions";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { OutputSourceModal } from "../output/OutputSourceModal";
import { refreshTodos } from "../todos/api";
import { ApiError, type Schema } from "./api";
import "./project-documents.css";
import { ProjectIncentivePlans } from "../project-incentives/ProjectIncentivePlans";
const conditions: Record<string, string> = { MANAGEMENT: "管理文档", OUTPUT: "产出表", QUOTATION: "报价" };

function DocumentsEditor({ detail, onSaved, onDenied, onCancel, cancelRef }: { detail: Schema["ProjectStartupOut"]; onSaved: (detail: Schema["ProjectStartupOut"]) => void; onDenied: (error: Error) => void; onCancel: () => void; cancelRef: Ref<{ cancel: () => void }> }) {
  const [form] = Form.useForm<{ url: string }>();
  const [modal, modalContext] = Modal.useModal();
  const mutation = useMutation(onDenied);
  const repair = useMutation(onDenied);
  const [managementDirty, setManagementDirty] = useState(false);
  const [managementConfirmed, setManagementConfirmed] = useState(false);
  const [projectVersion, setProjectVersion] = useState(detail.project_version);
  const [conflictResolved, setConflictResolved] = useState(false);
  const management = detail.management_document_url || detail.links.MANAGEMENT?.url || "";
  const needsManagementConfirmation = detail.can_submit_management && detail.missing_conditions.includes("MANAGEMENT") && Boolean(management.trim());
  const command = useRef<{ signature: string; key: string } | null>(null);
  const pending = mutation.pending || repair.pending;
  const dirty = managementDirty;
  const canSave = dirty || managementConfirmed;
  const cancel = () => {
    if (pending) return;
    if (!dirty) { onCancel(); return; }
    modal.confirm({ title: "放弃未保存的资料？", content: "本次修改不会保存。", okText: "放弃修改", cancelText: "继续编辑", onOk: onCancel });
  };
  useImperativeHandle(cancelRef, () => ({ cancel }));
  const save = () => { setConflictResolved(false); void mutation.run(async () => {
    const changes: Pick<Schema["StartupDocumentsInput"], "management_url"> = {};
    if ((managementDirty || managementConfirmed) && detail.can_submit_management) {
      const values = await form.validateFields();
      changes.management_url = values.url.trim();
    }
    if (!changes.management_url) throw new Error("请先修改或确认需要保存的资料");
    const body = { version: projectVersion, ...changes };
    const signature = JSON.stringify(body);
    if (command.current?.signature !== signature) command.current = { signature, key: createIdempotencyKey() };
    return startupApi.saveDocuments(detail.project_id, { ...body, idempotency_key: command.current.key });
  }, onSaved); };
  const refreshVersions = () => void repair.run(async () => {
    const next = await startupApi.detail(detail.project_id);
    if ((managementDirty || managementConfirmed) && !next.can_submit_management) throw new ApiError(403, "当前已无管理文档维护权限");
    setProjectVersion(next.project_version);
    command.current = null;
    setConflictResolved(true);
  }, () => undefined);
  return <>
    {modalContext}
    <div className="project-documents-body">
      {detail.quotation_deferred && !detail.has_effective_quote && <Alert type="warning" title="待补报价 · 验收前补齐" />}
      {detail.project_status === "WAITING_START" && <Alert type="info" showIcon title="启动条件全部满足后自动启动" description={detail.missing_conditions.length ? `待完成：${detail.missing_conditions.map(key => conditions[key] ?? key).join("、")}` : undefined} />}
      {detail.progression_status === "FAILED" && <Alert type="warning" title="资料已保存，流程更新未完成" description={canSave ? "有待保存的资料，请先保存或取消，再重试流程更新。" : "无需重新填写资料，可单独重试流程更新。"} action={detail.can_retry ? <Button loading={repair.pending} disabled={canSave || mutation.pending} onClick={() => void repair.run(() => startupApi.retry(detail.project_id), onSaved)}>重试更新</Button> : undefined} />}
      {repair.error && <Alert type="error" title={repair.error.message} />}
      <section className="project-documents-section" aria-labelledby="management-document-heading">
        <Typography.Title level={5} id="management-document-heading">管理文档</Typography.Title>
        {detail.can_submit_management ? <Form form={form} layout="vertical" disabled={pending} initialValues={{ url: management }} onValuesChange={(_, values) => { setManagementDirty(values.url.trim() !== management); setManagementConfirmed(false); }}>
          <Form.Item label="项目管理文档链接" name="url" rules={[{ required: true, whitespace: true, message: "请填写链接" }, { type: "url", message: "请填写有效链接" }, { pattern: /^https?:\/\//i, message: "仅支持 HTTP(S) 链接" }]}><Input maxLength={2000} placeholder="https://" /></Form.Item>
          {needsManagementConfirmation && !managementDirty && <Alert type="info" showIcon title="当前链接尚未提交为本轮启动资料" description={<Checkbox checked={managementConfirmed} disabled={pending} onChange={event => setManagementConfirmed(event.target.checked)}>确认使用此链接作为本轮启动管理文档</Checkbox>} />}
        </Form> : <><div>{safeLink(management) ? <a href={management} target="_blank" rel="noreferrer">查看当前管理文档</a> : "尚未填写管理文档"}</div><Typography.Text type="secondary">当前不可修改，请由项目所属 PM 维护。</Typography.Text></>}
      </section>
      {mutation.error && !conflictResolved && <Alert type="error" showIcon title={mutation.error.message} action={mutation.error instanceof ApiError && mutation.error.status === 409 ? <Button loading={repair.pending} disabled={mutation.pending} onClick={refreshVersions}>刷新版本并保留输入</Button> : undefined} />}
    </div>
    <div className="project-documents-footer">
      <Typography.Text type="secondary">{dirty ? "有未保存的修改" : managementConfirmed ? "管理文档已确认，保存后提交" : needsManagementConfirmation ? "确认管理文档链接或修改资料后保存" : "修改管理文档后保存"}</Typography.Text>
      <div><Button aria-label="取消" disabled={pending} onClick={cancel}>取消</Button><Button type="primary" loading={mutation.pending} disabled={!canSave || repair.pending} onClick={save}>保存资料</Button></div>
    </div>
  </>;
}

export function ProjectDocuments({
  projectId,
  projectCode,
  projectName,
  onChanged,
  onDenied,
  focusKind,
  openManagementRequest,
  onAutoOpenConsumed,
  onManagementOpenConsumed,
}: {
  projectId: number;
  projectCode?: string;
  projectName?: string;
  onChanged: () => void;
  onDenied: (error: Error) => void;
  focusKind?: "MANAGEMENT" | "OUTPUT";
  openManagementRequest?: { projectId: number; seq: number } | null;
  onAutoOpenConsumed?: () => void;
  onManagementOpenConsumed?: (request: { projectId: number; seq: number }) => void;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => startupApi.detail(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const repair = useMutation(error => { state.deny(error); onDenied(error); });
  const matchingManagementRequest =
    openManagementRequest &&
    openManagementRequest.projectId === projectId &&
    openManagementRequest.seq > 0
      ? openManagementRequest
      : null;
  const [trackedProjectId, setTrackedProjectId] = useState(projectId);
  const [handledManagementSeq, setHandledManagementSeq] = useState(
    matchingManagementRequest ? matchingManagementRequest.seq : 0,
  );
  const [open, setOpen] = useState(focusKind === "MANAGEMENT" || Boolean(matchingManagementRequest));
  const [outputOpen, setOutputOpen] = useState(focusKind === "OUTPUT");
  const [saved, setSaved] = useState<Schema["ProjectStartupOut"]>();
  const refreshAfterClose = useRef(false);
  const editor = useRef<{ cancel: () => void }>(null);
  if (trackedProjectId !== projectId) {
    setTrackedProjectId(projectId);
    setHandledManagementSeq(matchingManagementRequest ? matchingManagementRequest.seq : 0);
    setOpen(focusKind === "MANAGEMENT" || Boolean(matchingManagementRequest));
    setOutputOpen(focusKind === "OUTPUT");
    setSaved(undefined);
  } else if (matchingManagementRequest && matchingManagementRequest.seq !== handledManagementSeq) {
    setHandledManagementSeq(matchingManagementRequest.seq);
    if (!repair.pending) setOpen(true);
  }
  useEffect(() => { if (focusKind) onAutoOpenConsumed?.(); }, [focusKind, onAutoOpenConsumed]);
  useEffect(() => {
    if (matchingManagementRequest) onManagementOpenConsumed?.(matchingManagementRequest);
  }, [matchingManagementRequest, onManagementOpenConsumed]);
  useEffect(() => { const close = () => { setOpen(false); setOutputOpen(false); setSaved(undefined); }; window.addEventListener(PERMISSIONS_CHANGED_EVENT, close); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); }, []);
  const denied = (error: Error) => { setOpen(false); setOutputOpen(false); setSaved(undefined); state.deny(error); onDenied(error); };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const detail = saved || state.data;
  const output = detail.links?.OUTPUT;
  const management = detail.management_document_url || detail.links.MANAGEMENT?.url || "";
  const saveCompleted = (next: Schema["ProjectStartupOut"]) => {
    setSaved(next);
    refreshAfterClose.current = true;
    setOpen(false);
  };
  return <section className="project-documents" aria-label="项目文档">
    {!open && detail.progression_status === "FAILED" && <Alert type="warning" showIcon title="资料已保存，流程更新未完成" description="无需重新填写资料。" action={detail.can_retry ? <Button loading={repair.pending} onClick={() => void repair.run(() => startupApi.retry(projectId), next => { setSaved(next); refreshTodos(); onChanged(); })}>重试更新</Button> : undefined} />}
    {!open && repair.error && <Alert type="error" showIcon title={repair.error.message} />}
    {!open && detail.project_status === "WAITING_START" && detail.missing_conditions.length > 0 && <Alert type="info" showIcon title={`待完成：${detail.missing_conditions.map(key => conditions[key] ?? key).join("、")}`} />}
    <section className="project-documents-panel" aria-label="项目资料">
      <header className="project-documents-panel-heading"><h3>项目资料</h3></header>
      <dl className="project-documents-resources">
        <div>
          <dt><FileTextOutlined aria-hidden />管理文档</dt>
          <dd>
            {safeLink(management)
              ? <a href={management} target="_blank" rel="noreferrer">打开管理文档 <ExportOutlined aria-hidden /></a>
              : <span>{management ? "管理文档链接不可用" : "尚未填写管理文档"}</span>}
            <Button size="small" disabled={repair.pending} onClick={() => { if (!repair.pending) setOpen(true); }}>维护文档</Button>
          </dd>
        </div>
        <div>
          <dt><TableOutlined aria-hidden />产出表</dt>
          <dd>{detail.can_view_output
            ? <Button size="small" disabled={repair.pending} onClick={() => setOutputOpen(true)}>{detail.can_manage_output ? "配置产出表" : "查看产出表"}</Button>
            : output?.source_kind === "FILE" ? <span>已上传产出文件：{output.file_name || "文件"}</span>
            : safeLink(output?.url || "") ? <a href={output?.url} target="_blank" rel="noreferrer">查看当前产出表 <ExportOutlined aria-hidden /></a>
            : <span>{output?.url ? "产出表链接不可用" : "尚未配置产出来源"}</span>}</dd>
        </div>
        <div>
          <dt><CalendarOutlined aria-hidden />出勤表</dt>
          <dd>{safeLink(detail.latest_attendance_url || "")
            ? <a href={detail.latest_attendance_url} target="_blank" rel="noreferrer">查看最近出勤表 <ExportOutlined aria-hidden /></a>
            : <span>{detail.latest_attendance_url ? "出勤表链接不可用" : "暂无出勤表链接"}</span>}</dd>
        </div>
      </dl>
    </section>
    <ProjectIncentivePlans key={projectId} projectId={projectId} onDenied={onDenied} />
    {outputOpen && detail.can_view_output && <OutputSourceModal projectId={projectId} projectCode={projectCode} projectName={projectName} initialUrl={detail.links.OUTPUT?.url}
      editable={detail.can_manage_output} onClose={() => setOutputOpen(false)} onDenied={denied}
      onSaved={() => { setOutputOpen(false); setSaved(undefined); state.reload(); onChanged(); }} />}
    <Modal title="维护文档" open={open} destroyOnHidden footer={null} width={960} className="project-documents-modal" style={{ maxWidth: "calc(100vw - 24px)" }} onCancel={() => editor.current?.cancel()} afterClose={() => { if (refreshAfterClose.current) { refreshAfterClose.current = false; refreshTodos(); onChanged(); } }}>
      {open && <DocumentsEditor cancelRef={editor} detail={detail} onSaved={saveCompleted} onDenied={denied} onCancel={() => setOpen(false)} />}
    </Modal>
  </section>;
}
