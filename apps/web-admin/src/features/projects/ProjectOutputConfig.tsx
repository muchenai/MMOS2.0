import { useCallback, useEffect, useState, type Ref } from "react";
import { App, Button, Card, Modal } from "antd";
import { outputApi } from "../output/api";
import { OutputSourceForm, OutputSourceSummary, type OutputSourceDraft } from "../output/OutputSourceForm";
import { useResource } from "./useResource";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { refreshTodos } from "../todos/api";
import { ResourceState } from "./ResourceState";
export function ProjectOutputConfig({ projectId, onSaved, focusEditor = false, embedded = false, initialUrl, onPendingChange, draftRef, onDirtyChange, onDenied, disabled }: { projectId: number; onSaved?: () => void; focusEditor?: boolean; embedded?: boolean; initialUrl?: string; onPendingChange?: (pending: boolean) => void; draftRef?: Ref<OutputSourceDraft>; onDirtyChange?: (dirty: boolean) => void; onDenied?: (error: Error) => void; disabled?: boolean }) {
  const [open, setOpen] = useState(focusEditor);
  const { message } = App.useApp();
  useEffect(() => { const clear = () => setOpen(false); window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); }, []);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.config(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const config = state.data;
  if (embedded) return <section aria-label="产出表配置"><h3>产出表</h3>{config.can_edit
    ? <OutputSourceForm key={config.version} config={{ ...config, table_url: config.version === 0 ? initialUrl || "" : config.table_url }} draftRef={draftRef} onDirtyChange={onDirtyChange} disabled={disabled} onPendingChange={onPendingChange} onDenied={error => { state.deny(error); onDenied?.(error); }} onSaved={() => { refreshTodos(); state.reload(); onSaved?.(); void message.success("产出来源配置已保存"); }} />
    : <OutputSourceSummary config={config} />}</section>;
  return <Card title="产出表" size="small" extra={config.can_edit && <Button size="small" onClick={() => setOpen(true)}>{config.status === "CONFIGURED" ? "修改产出表" : "配置产出表"}</Button>}>
    <OutputSourceSummary config={config} />
    <Modal title="配置产出表" open={open} destroyOnHidden footer={null} width={640} style={{ maxWidth: "calc(100vw - 32px)" }} onCancel={() => setOpen(false)}>
      {open && <OutputSourceForm key={config.version} config={config} onDenied={error => { setOpen(false); state.deny(error); }} onSaved={() => { setOpen(false); refreshTodos(); state.reload(); onSaved?.(); void message.success("产出表已保存"); }} />}
    </Modal>
  </Card>;
}
