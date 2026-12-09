import { useCallback, useEffect, useRef, useState } from "react";
import { Modal } from "antd";
import { outputApi } from "./api";
import {
  OutputBasisNote,
  OutputSourceForm,
  OutputSourceSummary,
  type OutputSourceInitialStep,
} from "./OutputSourceForm";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ApiError } from "../projects/api";
import { refreshTodos } from "../todos/api";

export function OutputSourceModal({ projectId, projectCode, projectName, initialUrl, initialStep = "source", editable = true, onClose, onSaved, onDenied }: {
  projectId: number; projectCode?: string; projectName?: string; initialUrl?: string; initialStep?: OutputSourceInitialStep; editable?: boolean;
  onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.config(projectId, signal), [projectId]));
  const [modal, context] = Modal.useModal();
  const [dirty, setDirty] = useState(false);
  const confirmation = useRef<{ destroy: () => void } | null>(null);
  const [pending, setPending] = useState(false);
  useEffect(() => {
    const clear = () => { confirmation.current?.destroy(); onClose(); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, [modal, onClose]);
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  const cancel = () => {
    if (pending) return;
    if (!dirty) { onClose(); return; }
    confirmation.current = modal.confirm({ title: "放弃未保存的产出配置？", content: "本次修改不会保存。", okText: "放弃修改", cancelText: "继续编辑", onOk: onClose });
  };
  const config = state.data;
  return <>{context}<Modal title="产出来源配置" open destroyOnHidden footer={null} width={1000} className="output-source-modal"
    style={{ top: 24, maxWidth: "calc(100vw - 32px)" }}
    styles={{ body: { maxHeight: "calc(100dvh - 160px)", overflowY: "auto" } }}
    closable={!pending} mask={{ closable: !pending }} keyboard={!pending} onCancel={cancel}>
    <p>{[projectCode, projectName].filter(Boolean).join(" · ") || `项目 #${projectId}`}</p>
    {!config ? <ResourceState error={state.error} reload={state.reload} /> : editable && config.can_edit ? <>
      <OutputBasisNote config={config} />
      <OutputSourceForm
        key={`${config.version}:${initialStep}`}
        savedConfig={config}
        initialStep={initialStep}
        config={{ ...config, table_url: config.version === 0 ? initialUrl || config.table_url : config.table_url }}
        onDirtyChange={setDirty}
        onPendingChange={setPending}
        onDenied={onDenied}
        onSaved={() => { refreshTodos(); onSaved(); }}
      />
    </> : <OutputSourceSummary config={config} />}
    {dirty && <p>有未保存的修改</p>}
  </Modal></>;
}
