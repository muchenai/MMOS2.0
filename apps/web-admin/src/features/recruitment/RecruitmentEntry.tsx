import { useCallback, useRef, useState } from "react";
import { Alert, Button, Modal, Result } from "antd";
import { recruitmentApi, type RecruitmentRequest } from "./api";
import { RecruitmentRequestForm } from "./RecruitmentRequestForm";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";

export function RecruitmentEntry({ projectId, source, onSaved, label = "招聘提报" }: { onSaved?: (request: RecruitmentRequest) => void; label?: string; projectId?: number; source: "PROJECT" | "TRIAL" | "RECRUITMENT" }) {
  const [open, setOpen] = useState(false);
  const permissions = useResource(useCallback((signal: AbortSignal) => recruitmentApi.options(signal, source === "PROJECT" ? projectId : undefined, false), [projectId, source]), { refreshOnPermissionsChanged: true });
  if (permissions.error instanceof ApiError && permissions.error.status === 403) return null;
  if (!permissions.data?.capabilities?.can_submit) return permissions.error ? <Alert type="error" title={permissions.error.message} action={<Button onClick={permissions.reload}>重新加载招聘入口</Button>} /> : null;
  return <><Button type="primary" onClick={() => setOpen(true)}>{label}</Button>
    <Modal title="招聘提报" open={open} width={960} footer={null} destroyOnHidden onCancel={() => setOpen(false)}>
      {open && <RecruitmentEditor projectId={projectId} source={source} onSaved={onSaved ? request => { setOpen(false); onSaved(request); } : undefined} />}
    </Modal></>;
}

export function RecruitmentEditor({ projectId, source = "RECRUITMENT", request, onSaved }: {
  projectId?: number; source?: "PROJECT" | "TRIAL" | "RECRUITMENT"; request?: RecruitmentRequest; onSaved?: (request: RecruitmentRequest) => void;
}) {
  const contextProjectId = source === "TRIAL" && !request ? undefined : projectId;
  const state = useResource(useCallback((signal: AbortSignal) => recruitmentApi.options(signal, contextProjectId), [contextProjectId]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const attempt = useRef<{ content: string; key: string } | null>(null);
  const [saved, setSaved] = useState<RecruitmentRequest>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (saved) return <Result status="success" title={`招聘提报 #${saved.id} 已保存`} subTitle="待招聘经理审批" extra={<Button href={`/recruitment-requests/${saved.id}`}>查看提报详情</Button>} />;
  if (!(request ? request.capabilities?.can_resubmit : state.data.capabilities?.can_submit)) return <Alert type="warning" title="当前无招聘提报权限" />;
  return <>
    {request && state.data.department_id !== request.form.department_id && <Alert type="warning" showIcon title="申请部门已变更，请复核当前部门适用字段" />}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    <RecruitmentRequestForm options={state.data} initial={request?.form} projectId={projectId} lockProject={contextProjectId !== undefined} pending={mutation.pending} onSubmit={form => {
      const content = JSON.stringify(form);
      if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      const originalSource = request?.source === "PROJECT" || request?.source === "TRIAL" ? request.source : source;
      const body = { form, context_project_id: contextProjectId, source: originalSource, idempotency_key: attempt.current.key };
      void mutation.run(() => request ? recruitmentApi.resubmit(request.id, { ...body, version: request.version }) : recruitmentApi.create(body), result => {
        attempt.current = null;
        if (onSaved) onSaved(result);
        else setSaved(result);
      });
    }} />
  </>;
}
