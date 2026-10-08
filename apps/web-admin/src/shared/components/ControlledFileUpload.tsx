import { useState } from "react";
import { Alert, Button, Space } from "antd";
import { erpApi } from "../api/client";
import { result } from "../../features/projects/api";

type Purpose = "PROFIT" | "EVIDENCE" | "ACCEPTANCE";

export function ControlledFileUpload({ projectId, purpose, value, onChange, disabled = false, onPendingChange }: {
  projectId: number;
  purpose: Purpose;
  value: number | null;
  onChange: (fileId: number | null) => void;
  disabled?: boolean;
  onPendingChange?: (pending: boolean) => void;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const upload = async (file: File) => {
    if (pending) return;
    setPending(true); onPendingChange?.(true); setError("");
    const payload = new FormData();
    payload.append("file", file);
    payload.append("project_id", String(projectId));
    payload.append("purpose", purpose);
    try {
      const uploaded = await result(erpApi.POST("/api/v1/integrations/files", {
        body: { file: file.name, project_id: projectId, purpose },
        bodySerializer: () => payload,
      }));
      onChange(uploaded.file_id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "文件上传失败");
    } finally { setPending(false); onPendingChange?.(false); }
  };
  return <Space orientation="vertical" size="small">
    <input aria-label="上传受控文件" type="file" disabled={disabled || pending} accept={purpose === "EVIDENCE" ? ".png,.jpg,.jpeg,.webp" : ".png,.jpg,.jpeg,.webp,.pdf,.xlsx,.docx"} onChange={(event) => { const file = event.target.files?.[0]; if (file) void upload(file); event.target.value = ""; }} />
    {pending && <span role="status">正在上传文件…</span>}
    {value != null && <Space><a href={`/api/v1/integrations/files/${value}/download`} target="_blank" rel="noreferrer">已关联附件 #{value}</a><Button size="small" disabled={disabled || pending} onClick={() => onChange(null)}>移除</Button></Space>}
    {error && <Alert showIcon type="error" title={error} />}
  </Space>;
}
