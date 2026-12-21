import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Flex, Modal, Space, Typography } from "antd";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { externalPeopleApi } from "./api";

export function ProjectExternalPeopleTools({ projectId, onDenied, onApplied }: { projectId: number; onDenied: (error: Error) => void; onApplied: () => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => externalPeopleApi.reconcileCapabilities(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  const [open, setOpen] = useState(false);
  const capabilityDenied = state.error instanceof ApiError && [403, 404].includes(state.error.status);
  useEffect(() => {
    if (state.error instanceof ApiError && state.error.status === 401) onDenied(state.error);
  }, [state.error, onDenied]);
  if (capabilityDenied) return null;
  return <Flex wrap gap={8}>
    {state.data?.can_reconcile && <Button onClick={() => setOpen(true)}>历史外部人员补齐</Button>}
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {open && state.data?.can_reconcile && <ReconcileDialog key={projectId} projectId={projectId} onClose={() => setOpen(false)} onDenied={error => { setOpen(false); state.deny(error); if (error instanceof ApiError && error.status === 401) onDenied(error); }} onApplied={() => { setOpen(false); onApplied(); }} />}
  </Flex>;
}

function ReconcileDialog({ projectId, onClose, onDenied, onApplied }: { projectId: number; onClose: () => void; onDenied: (error: Error) => void; onApplied: () => void }) {
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof externalPeopleApi.reconcile>>>();
  const mutation = useMutation(onDenied);
  return <Modal open title="历史外部人员补齐" footer={null} onCancel={onClose}>
    <Typography.Paragraph>仅补齐当前项目已有的有效外部产出记录。先预览数量，确认后才应用。</Typography.Paragraph>
    {preview && <Alert type="info" showIcon title={`新建 ${preview.created} 人，关联 ${preview.linked} 条，跳过 ${preview.skipped} 条`} style={{ marginBottom: 16 }} />}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} style={{ marginBottom: 16 }} />}
    <Space wrap>
      <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => { setPreview(undefined); void mutation.run(() => externalPeopleApi.reconcile(projectId, { apply: false }), setPreview); }}>预览补齐</Button>
      {preview?.preview_token && !mutation.error && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => {
        const previewToken = preview.preview_token;
        if (!previewToken) return;
        void mutation.run(() => externalPeopleApi.reconcile(projectId, { apply: true, preview_token: previewToken }), result => { if (result.applied) onApplied(); else setPreview(result); });
      }}>确认应用补齐</Button>}
      <Button onClick={onClose}>取消</Button>
    </Space>
  </Modal>;
}
