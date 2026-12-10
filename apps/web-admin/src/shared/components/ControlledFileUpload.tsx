import { FilePreviewLink } from "../files/FilePreviewLink";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Space } from "antd";
import { PasteFileUpload, createSafeObjectUrl, revokeSafeObjectUrl } from "@mmos/ui";
import { erpApi } from "../api/client";
import { ApiError, result } from "../../features/projects/api";

type Purpose = "PROFIT" | "EVIDENCE" | "ACCEPTANCE" | "SIGNING" | "INVOICE";

const INVOICE_ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp";
const IMAGE_EXT = /\.(png|jpe?g|webp)$/i;
const INVOICE_EXT = /\.(pdf|png|jpe?g|webp)$/i;
const GENERAL_EXT = /\.(png|jpe?g|webp|pdf|xlsx|docx)$/i;
const IMAGE_MAX_BYTES = 2 * 1024 * 1024;
const DOCUMENT_MAX_BYTES = 20 * 1024 * 1024;

function acceptFor(purpose: Purpose) {
  if (purpose === "EVIDENCE") return ".png,.jpg,.jpeg,.webp";
  if (purpose === "INVOICE") return INVOICE_ACCEPT;
  return ".png,.jpg,.jpeg,.webp,.pdf,.xlsx,.docx";
}

function buttonLabelFor(purpose: Purpose) {
  if (purpose === "EVIDENCE") return "上传截图";
  if (purpose === "INVOICE") return "上传发票";
  return "上传文件";
}

function pasteZoneLabelFor(purpose: Purpose) {
  if (purpose === "EVIDENCE") return "验收截图粘贴区";
  if (purpose === "ACCEPTANCE") return "验收单粘贴区";
  if (purpose === "SIGNING") return "签单粘贴区";
  if (purpose === "PROFIT") return "利润测算粘贴区";
  return "发票粘贴区";
}

function validateControlledFile(purpose: Purpose, file: File): string | null {
  if (purpose === "EVIDENCE") {
    if (file.size > IMAGE_MAX_BYTES) return "验收依据截图不能超过 2MB";
    if (!IMAGE_EXT.test(file.name)) return "验收依据截图仅支持 PNG、JPG、WEBP";
    return null;
  }
  if (purpose === "INVOICE") {
    if (!INVOICE_EXT.test(file.name)) return "发票文件仅支持 PDF、PNG、JPG、WEBP";
    if (IMAGE_EXT.test(file.name) && file.size > IMAGE_MAX_BYTES) return "发票图片不能超过 2MB";
    if (file.size > DOCUMENT_MAX_BYTES) return "发票文件不能超过 20MB";
    return null;
  }
  if (!GENERAL_EXT.test(file.name)) return "仅支持 PNG、JPG、WEBP、PDF、XLSX、DOCX 文件";
  if (IMAGE_EXT.test(file.name) && file.size > IMAGE_MAX_BYTES) return "图片文件不能超过 2MB";
  if (file.size > DOCUMENT_MAX_BYTES) return "文件不能超过 20MB";
  return null;
}

export function ControlledFileUpload({
  projectId,
  purpose,
  value,
  originalName,
  onChange,
  disabled = false,
  onPendingChange,
  onDenied,
  defaultPasteTarget = false,
}: {
  projectId: number;
  purpose: Purpose;
  value: number | null;
  originalName?: string;
  onChange: (fileId: number | null) => void;
  disabled?: boolean;
  onPendingChange?: (pending: boolean) => void;
  onDenied?: (error: Error) => void;
  defaultPasteTarget?: boolean;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);

  const [uploadedMeta, setUploadedMeta] = useState<{
    id: number;
    name: string;
    previewUrl?: string;
  }>();

  useEffect(() => {
    const url = uploadedMeta?.previewUrl;
    return () => {
      revokeSafeObjectUrl(url);
    };
  }, [uploadedMeta?.previewUrl]);

  const filename = uploadedMeta && uploadedMeta.id === value ? uploadedMeta.name : originalName;
  const previewUrl =
    uploadedMeta && uploadedMeta.id === value ? uploadedMeta.previewUrl : undefined;

  const upload = async (file: File) => {
    if (pending) return;
    const validationError = validateControlledFile(purpose, file);
    if (validationError) {
      setError(validationError);
      return;
    }
    setPending(true);
    onPendingChange?.(true);
    setError("");
    const payload = new FormData();
    payload.append("file", file);
    payload.append("project_id", String(projectId));
    payload.append("purpose", purpose);
    try {
      const uploaded = await result(
        erpApi.POST("/api/v1/integrations/files", {
          body: { file: file.name, project_id: projectId, purpose },
          bodySerializer: () => payload,
        }),
      );
      if (!active.current) return;
      const isImage = file.type.startsWith("image/") || IMAGE_EXT.test(file.name);
      const nextPreviewUrl = isImage ? createSafeObjectUrl(file) : undefined;
      setUploadedMeta({
        id: uploaded.file_id,
        name: uploaded.original_name,
        previewUrl: nextPreviewUrl,
      });
      onChange(uploaded.file_id);
    } catch (cause) {
      if (!active.current) return;
      setError(cause instanceof Error ? cause.message : "文件上传失败");
      if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) onDenied?.(cause);
    } finally {
      if (active.current) {
        setPending(false);
        onPendingChange?.(false);
      }
    }
  };

  return (
    <Space orientation="vertical" size="small" style={{ width: "100%" }}>
      <PasteFileUpload
        accept={acceptFor(purpose)}
        buttonLabel={buttonLabelFor(purpose)}
        inputAriaLabel="上传受控文件"
        pasteZoneAriaLabel={pasteZoneLabelFor(purpose)}
        disabled={disabled}
        pending={pending}
        defaultPasteTarget={defaultPasteTarget}
        onFile={(file) => void upload(file)}
        onEmptyPaste={() => setError("剪贴板中未检测到可上传的图片或文件")}
      />
      {pending && <span role="status">正在上传文件…</span>}
      {value != null && (
        <div className="mmos-paste-upload-preview">
          {previewUrl && (
            <img
              className="mmos-paste-upload-thumb"
              src={previewUrl}
              alt={`${filename || `已关联附件 #${value}`} 缩略图`}
            />
          )}
          <FilePreviewLink fileId={value} label={filename || `已关联附件 #${value}`} />
          <Button
            size="small"
            disabled={disabled || pending}
            onClick={() => {
              setUploadedMeta(undefined);
              onChange(null);
            }}
          >
            移除
          </Button>
        </div>
      )}
      {error && <Alert showIcon type="error" title={error} />}
    </Space>
  );
}
