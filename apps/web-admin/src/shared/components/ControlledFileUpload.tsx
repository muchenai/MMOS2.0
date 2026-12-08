import { FilePreviewLink } from "../files/FilePreviewLink";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Space } from "antd";
import { UploadOutlined } from "@ant-design/icons";
import { erpApi } from "../api/client";
import { ApiError, result } from "../../features/projects/api";

type Purpose = "PROFIT" | "EVIDENCE" | "ACCEPTANCE" | "SIGNING" | "INVOICE";

const INVOICE_ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp";

function acceptFor(purpose: Purpose) {
  if (purpose === "EVIDENCE") return ".png,.jpg,.jpeg,.webp";
  if (purpose === "INVOICE") return INVOICE_ACCEPT;
  return ".png,.jpg,.jpeg,.webp,.pdf,.xlsx,.docx";
}

export function ControlledFileUpload({ projectId, purpose, value, originalName, onChange, disabled = false, onPendingChange, onDenied }: {
  projectId: number;
  purpose: Purpose;
  value: number | null;
  originalName?: string;
  onChange: (fileId: number | null) => void;
  disabled?: boolean;
  onPendingChange?: (pending: boolean) => void;
  onDenied?: (error: Error) => void;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const [uploadedName, setUploadedName] = useState<{ id: number; name: string }>();
  const filename = uploadedName && uploadedName.id === value ? uploadedName.name : originalName;
  const upload = async (file: File) => {
    if (pending) return;
    if (purpose === "EVIDENCE" && file.size > 2 * 1024 * 1024) { setError("验收依据截图不能超过 2MB"); return; }
    if (purpose === "EVIDENCE" && !/\.(png|jpe?g|webp)$/i.test(file.name)) { setError("验收依据截图仅支持 PNG、JPG、WEBP"); return; }
    if (purpose === "INVOICE" && !/\.(pdf|png|jpe?g|webp)$/i.test(file.name)) { setError("发票文件仅支持 PDF、PNG、JPG、WEBP"); return; }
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
      if (!active.current) return;
      setUploadedName({ id: uploaded.file_id, name: uploaded.original_name });
      onChange(uploaded.file_id);
    } catch (cause) {
      if (!active.current) return;
      setError(cause instanceof Error ? cause.message : "文件上传失败");
      if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) onDenied?.(cause);
    } finally { if (active.current) { setPending(false); onPendingChange?.(false); } }
  };
  return <Space orientation="vertical" size="small">
    <Button icon={<UploadOutlined aria-hidden />} disabled={disabled || pending} onClick={() => input.current?.click()}>{purpose === "EVIDENCE" ? "上传截图" : purpose === "INVOICE" ? "上传发票" : "上传文件"}</Button>
    <input ref={input} aria-label="上传受控文件" type="file" hidden style={{ display: "none" }} disabled={disabled || pending} accept={acceptFor(purpose)} onChange={(event) => { const file = event.target.files?.[0]; if (file) void upload(file); event.target.value = ""; }} />
    {pending && <span role="status">正在上传文件…</span>}
    {value != null && <Space wrap><FilePreviewLink fileId={value} label={filename || `已关联附件 #${value}`} /><Button size="small" disabled={disabled || pending} onClick={() => onChange(null)}>移除</Button></Space>}
    {error && <Alert showIcon type="error" title={error} />}
  </Space>;
}
