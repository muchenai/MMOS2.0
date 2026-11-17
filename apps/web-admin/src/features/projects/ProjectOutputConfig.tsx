import { useCallback, useEffect, useState } from "react";
import { Button, Card } from "antd";
import { outputApi } from "../output/api";
import { OutputSourceSummary } from "../output/OutputSourceForm";
import { OutputSourceModal } from "../output/OutputSourceModal";
import { useResource } from "./useResource";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { ResourceState } from "./ResourceState";

export function ProjectOutputConfig({ projectId, projectCode, projectName, onSaved, focusEditor = false, initialUrl, onDenied }: {
  projectId: number; projectCode?: string; projectName?: string; onSaved?: () => void; focusEditor?: boolean; initialUrl?: string; onDenied?: (error: Error) => void;
}) {
  const [open, setOpen] = useState(focusEditor);
  useEffect(() => { const clear = () => setOpen(false); window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); }, []);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.config(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const config = state.data;
  return <Card title="产出表" size="small" extra={<Button size="small" onClick={() => setOpen(true)}>{config.can_edit ? config.status === "CONFIGURED" ? "修改产出表" : "配置产出表" : "查看产出表"}</Button>}>
    <OutputSourceSummary config={config} />
    {open && <OutputSourceModal projectId={projectId} projectCode={projectCode} projectName={projectName} initialUrl={initialUrl} onClose={() => setOpen(false)}
      onDenied={error => { setOpen(false); state.deny(error); onDenied?.(error); }}
      onSaved={() => { setOpen(false); state.reload(); onSaved?.(); }} />}
  </Card>;
}
