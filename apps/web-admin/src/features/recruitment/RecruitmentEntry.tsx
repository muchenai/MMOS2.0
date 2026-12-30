import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Alert, App, Button, Modal, Result, Skeleton } from "antd";
import { recruitmentApi, type RecruitmentOptions, type RecruitmentRequest } from "./api";
import { RecruitmentRequestForm } from "./RecruitmentRequestForm";
import { confirmDiscardIfDirty } from "./confirmDiscard";
import { deliveries, endReasons, statuses } from "./recruitmentLabels";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { spaLinkProps } from "../../shared/navigation/spaLink";

const SavedRequestDetail = lazy(() => import("./RecruitmentRequestDetail").then(module => ({ default: module.RecruitmentRequestDetail })));

export function RecruitmentEntry({ projectId, trialId, source, optionsData, onSaved, navigate, label = "招聘提报", reservePlaceholder = false }: { onSaved?: (request: RecruitmentRequest) => void; navigate?: (path: string) => void; label?: string; projectId?: number; trialId?: number; source: "PROJECT" | "TRIAL" | "RECRUITMENT"; optionsData?: RecruitmentOptions; reservePlaceholder?: boolean }) {
  const { modal } = App.useApp();
  const [open, setOpen] = useState(false);
  const [dirty, setDirty] = useState(false);
  const permissions = useResource(useCallback((signal: AbortSignal) => optionsData !== undefined ? Promise.resolve(optionsData) : trialId !== undefined ? recruitmentApi.options(signal, projectId, false, trialId) : recruitmentApi.options(signal, projectId, false), [optionsData, projectId, trialId]), { refreshOnPermissionsChanged: optionsData === undefined });
  if (permissions.loading && !permissions.data && reservePlaceholder) {
    return <Skeleton.Button active style={{ width: 88, height: 32, verticalAlign: "middle" }} />;
  }
  if (permissions.error instanceof ApiError && permissions.error.status === 403) return null;
  if (!permissions.data?.capabilities?.can_submit) return permissions.error ? <Alert type="error" title={permissions.error.message} action={<Button onClick={permissions.reload}>重新加载招聘入口</Button>} /> : null;
  const closeImmediately = () => {
    setDirty(false);
    setOpen(false);
  };
  const requestClose = () => confirmDiscardIfDirty(dirty, closeImmediately, modal);
  return <><Button type="primary" onClick={() => { setDirty(false); setOpen(true); }}>{label}</Button>
    {open && <Modal title="招聘提报" open width={960} footer={null} destroyOnHidden mask={{ closable: false }} onCancel={requestClose}>
      <RecruitmentEditor projectId={projectId} trialId={trialId} source={source} optionsData={optionsData} navigate={navigate} onDirtyChange={setDirty} onCancel={requestClose} onSaved={onSaved ? request => { setDirty(false); setOpen(false); onSaved(request); } : undefined} />
    </Modal>}</>;
}

export function RecruitmentEditor({ projectId, trialId, source = "RECRUITMENT", optionsData, request, onSaved, onCancel, onDirtyChange, navigate }: {
  projectId?: number; trialId?: number; source?: "PROJECT" | "TRIAL" | "RECRUITMENT"; optionsData?: RecruitmentOptions; request?: RecruitmentRequest; onSaved?: (request: RecruitmentRequest) => void; onCancel?: () => void; onDirtyChange?: (dirty: boolean) => void; navigate?: (path: string) => void;
}) {
  const hasFullOptions = Boolean(optionsData && Array.isArray(optionsData.positions));
  const state = useResource(useCallback((signal: AbortSignal) => hasFullOptions && optionsData ? Promise.resolve(optionsData) : trialId !== undefined ? recruitmentApi.options(signal, projectId, true, trialId) : recruitmentApi.options(signal, projectId), [hasFullOptions, optionsData, projectId, trialId]), { refreshOnPermissionsChanged: !hasFullOptions, preserveDataOnReload: true });
  const { reload } = state;
  const mutation = useMutation(state.deny);
  const attempt = useRef<{ content: string; key: string } | null>(null);
  const [saved, setSaved] = useState<RecruitmentRequest>();
  const [showDetail, setShowDetail] = useState(false);
  useEffect(() => {
    if (mutation.error instanceof ApiError && mutation.error.status === 409) {
      attempt.current = null;
      reload();
    }
  }, [mutation.error, reload]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (saved) {
    if (showDetail && projectId !== undefined) return <Suspense fallback={<Skeleton active />}><SavedRequestDetail id={saved.id} projectId={projectId} inDialog /></Suspense>;
    const ended = saved.status === "ENDED";
    const latestDelivery = saved.deliveries?.at(-1);
    const deliveryText = latestDelivery ? (deliveries[latestDelivery.status] ?? latestDelivery.status) : "待同步";
    return <Result status={ended ? "warning" : "success"}
      title={ended ? `招聘提报 #${saved.id} 已结束` : `招聘提报 #${saved.id} 已保存`}
      subTitle={ended ? (saved.end_reason ? (endReasons[saved.end_reason] ?? "已结束") : (statuses[saved.status] ?? "已结束")) : `状态：${statuses[saved.status] ?? saved.status} · 飞书同步状态：${deliveryText}`}
      extra={projectId !== undefined
        ? <Button onClick={() => setShowDetail(true)}>查看提报详情</Button>
        : <Button type={navigate ? "primary" : "default"} {...spaLinkProps(`/recruitment-requests/${saved.id}`, navigate)}>查看提报详情</Button>} />;
  }
  if (!(request ? request.capabilities?.can_resubmit : state.data.capabilities?.can_submit)) return <Alert type="warning" title="当前无招聘提报权限" />;
  const conditionalChanged = Boolean(request && state.data.conditional_fields?.some(field => !request.snapshot?.form || !(field in (request.snapshot.form as Record<string, unknown>))));
  return <>
    {request && (state.data.department_id !== request.form.department_id || conditionalChanged) && <Alert type="warning" showIcon title="申请部门或适用条件已变更，请复核当前部门适用字段" />}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    <RecruitmentRequestForm options={state.data} initial={request?.form} projectId={projectId} lockProject={projectId !== undefined} pending={mutation.pending} onCancel={onCancel} onDirtyChange={onDirtyChange} onSubmit={form => {
      const content = JSON.stringify(form);
      if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      const originalSource = request?.source === "PROJECT" || request?.source === "TRIAL" ? request.source : source;
      const body = { form, context_project_id: projectId, context_trial_id: trialId, source: originalSource, idempotency_key: attempt.current.key };
      void mutation.run(() => request ? recruitmentApi.resubmit(request.id, { ...body, version: request.version }) : recruitmentApi.create(body), result => {
        attempt.current = null;
        onDirtyChange?.(false);
        if (onSaved) onSaved(result);
        else setSaved(result);
      });
    }} />
  </>;
}
