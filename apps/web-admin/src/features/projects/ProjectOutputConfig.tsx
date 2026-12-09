import { useCallback, useEffect, useState } from "react";
import { Button, Card, Space } from "antd";
import { outputApi } from "../output/api";
import { OutputSourceSummary, type OutputSourceInitialStep } from "../output/OutputSourceForm";
import { OutputSourceModal } from "../output/OutputSourceModal";
import { useResource } from "./useResource";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { ResourceState } from "./ResourceState";

export function ProjectOutputConfig({ projectId, projectCode, projectName, onSaved, focusEditor = false, initialUrl, onDenied }: {
  projectId: number; projectCode?: string; projectName?: string; onSaved?: () => void; focusEditor?: boolean; initialUrl?: string; onDenied?: (error: Error) => void;
}) {
  const [modalStep, setModalStep] = useState<OutputSourceInitialStep | null>(focusEditor ? "source" : null);
  useEffect(() => { const clear = () => setModalStep(null); window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); }, []);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.config(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const config = state.data;
  const hasSavedSource = ["CONFIGURED", "NEEDS_VALIDATION"].includes(config.status) && Boolean(config.kind === "FILE" ? config.file_id : config.table_url);
  const needsMappingAttention = Boolean(config.missing_columns?.length) || config.schema_status === "FAILED";
  return <Card title="产出表" size="small" extra={<Space size={8} wrap>
    {config.can_edit && hasSavedSource && (
      <Button size="small" type={needsMappingAttention ? "primary" : "default"} onClick={() => setModalStep("mapping")}>
        字段映射
      </Button>
    )}
    <Button size="small" onClick={() => setModalStep("source")}>
      {config.can_edit ? config.status === "CONFIGURED" ? "修改产出表" : "配置产出表" : "查看产出表"}
    </Button>
  </Space>}>
    <OutputSourceSummary config={config} />
    {modalStep && <OutputSourceModal projectId={projectId} projectCode={projectCode} projectName={projectName} initialUrl={initialUrl} initialStep={modalStep} onClose={() => setModalStep(null)}
      onDenied={error => { setModalStep(null); state.deny(error); onDenied?.(error); }}
      onSaved={() => { setModalStep(null); state.reload(); onSaved?.(); }} />}
  </Card>;
}
