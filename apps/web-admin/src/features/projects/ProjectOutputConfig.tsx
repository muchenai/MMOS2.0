import { useCallback, useEffect, useState } from "react";
import { App, Button, Card, Modal } from "antd";
import { outputApi } from "../output/api";
import { OutputSourceForm, OutputSourceSummary } from "../output/OutputSourceForm";
import { useResource } from "./useResource";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { refreshTodos } from "../todos/api";
import { ResourceState } from "./ResourceState";
export function ProjectOutputConfig({ projectId, onSaved, focusEditor = false }: { projectId: number; onSaved?: () => void; focusEditor?: boolean }) {
  const [open, setOpen] = useState(focusEditor);
  const { message } = App.useApp();
  useEffect(() => { const clear = () => setOpen(false); window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); }, []);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.config(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const config = state.data;
  return <Card title="产出表" size="small" extra={config.can_edit && <Button size="small" onClick={() => setOpen(true)}>{config.status === "CONFIGURED" ? "修改产出表" : "配置产出表"}</Button>}>
    <OutputSourceSummary config={config} />
    <Modal title="配置产出表" open={open} destroyOnHidden footer={null} width={640} style={{ maxWidth: "calc(100vw - 32px)" }} onCancel={() => setOpen(false)}>
      {open && <OutputSourceForm key={config.version} config={config} onDenied={error => { setOpen(false); state.deny(error); }} onSaved={() => { setOpen(false); refreshTodos(); state.reload(); onSaved?.(); void message.success("产出表已保存"); }} />}
    </Modal>
  </Card>;
}
