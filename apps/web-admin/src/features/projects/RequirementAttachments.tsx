import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Flex, Image, Space, Typography, Upload } from "antd";
import { createUuid } from "../../shared/api/idempotencyKey";
import { erpApi } from "../../shared/api/client";
import { result } from "./api";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";

interface AttachmentProps {
  value?: number[];
  onChange?: (ids: number[]) => void;
  applicationId?: number;
  initiation?: boolean;
}

interface Entry {
  key: string;
  file?: File;
  fileId?: number;
  error?: string;
}

function Thumbnail({ file }: { file: File }) {
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") setUrl(reader.result);
    };
    reader.readAsDataURL(file);
    return () => reader.abort();
  }, [file]);
  return url ? <Image src={url} width={48} height={48} alt={file.name} style={{ objectFit: "cover" }} /> : null;
}

export function RequirementAttachments({ value = [], onChange, applicationId, initiation = false }: AttachmentProps) {
  const [entries, setEntries] = useState<Entry[]>(() => value.filter(Boolean).map(fileId => ({ key: String(fileId), fileId })));
  const active = useRef(entries);
  const [error, setError] = useState("");
  const update = (next: Entry[]) => {
    active.current = next;
    setEntries(next);
    onChange?.(next.map(row => row.fileId ?? 0));
  };
  const upload = async (entry: Entry, file: File) => {
    const patch = (fields: Partial<Entry>) => {
      if (active.current.some(row => row.key === entry.key)) {
        update(active.current.map(row => row.key === entry.key ? { ...row, ...fields } : row));
      }
    };
    patch({ error: undefined });
    const form = new FormData();
    form.append("file", file);
    try {
      const saved = await result(erpApi.POST("/api/v1/annotation-projects/requirement-attachments", {
        params: { query: { application_id: applicationId, initiation } },
        body: { file: file.name }, bodySerializer: () => form,
      }));
      patch({ fileId: saved.file_id });
    } catch (cause) {
      patch({ error: cause instanceof Error ? cause.message : "上传失败" });
    }
  };
  const queue = (file: File) => {
    if (active.current.length >= 10 || active.current.reduce((sum, row) => sum + (row.file?.size ?? 0), file.size) > 50 * 1024 * 1024) {
      setError("附件最多 10 件，合计 50 MB");
      return;
    }
    setError("");
    const entry = { key: createUuid(), file };
    update([...active.current, entry]);
    void upload(entry, file);
  };
  const move = (from: number, to: number) => {
    const next = [...entries];
    next.splice(to, 0, ...next.splice(from, 1));
    update(next);
  };
  return <Flex vertical gap={8} onPaste={event => {
    if (event.clipboardData.files.length) {
      event.preventDefault();
      Array.from(event.clipboardData.files).forEach(queue);
    }
  }}>
    <Upload.Dragger multiple showUploadList={false} accept=".png,.jpg,.jpeg,.webp,.pdf,.docx,.xlsx,.csv,.txt"
      beforeUpload={file => { queue(file); return Upload.LIST_IGNORE; }}>
      <span tabIndex={0}>选择、拖入或粘贴附件</span>
    </Upload.Dragger>
    {error && <Alert type="error" title={error} />}
    <Image.PreviewGroup>
      {entries.map((item, index) => <Space wrap key={item.key}>
        {item.file && <Thumbnail file={item.file} />}
        <span>{item.file?.name ?? "附件 " + item.fileId}</span>
        {!item.fileId && !item.error && <Typography.Text type="secondary">上传中</Typography.Text>}
        {item.error && item.file && <>
          <Typography.Text type="danger">{item.error}</Typography.Text>
          <Button size="small" onClick={() => item.file && void upload(item, item.file)}>重试</Button>
        </>}
        <Button size="small" disabled={!index} onClick={() => move(index, index - 1)}>上移</Button>
        <Button size="small" disabled={index === entries.length - 1} onClick={() => move(index, index + 1)}>下移</Button>
        <Button size="small" onClick={() => { setError(""); update(entries.filter(row => row !== item)); }}>移除</Button>
      </Space>)}
    </Image.PreviewGroup>
  </Flex>;
}

type FileSource = { requirementId: number; applicationId?: undefined; submissionRound?: undefined }
  | { applicationId: number; submissionRound?: number; requirementId?: number };

export function RequirementFiles({ requirementId, applicationId, submissionRound }: FileSource) {
  const state = useResource(useCallback((signal: AbortSignal) => applicationId !== undefined
    ? result(erpApi.GET("/api/v1/annotation-projects/applications/{application_id}/attachments", {
        params: { path: { application_id: applicationId }, query: { submission_round: submissionRound } }, signal,
      }), false)
    : result(erpApi.GET("/api/v1/annotation-projects/requirements/{requirement_id}/attachments", {
        params: { path: { requirement_id: requirementId } }, signal,
      })), [requirementId, applicationId, submissionRound]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const owner = applicationId !== undefined ? "applications/" + applicationId : "requirements/" + requirementId;
  return <Flex vertical gap={4}>{state.data.map(file => {
    const url = "/api/v1/annotation-projects/" + owner + "/attachments/" + file.file_id + "?preview=";
    const query = submissionRound === undefined ? "" : "&submission_round=" + submissionRound;
    return <Space key={file.file_id}>
      <span>{file.attachment_role === "ORIGINAL" ? "原件" : "补充件"}</span>
      <a href={url + "false" + query}>{file.name}</a>
      {(file.content_type.startsWith("image/") || file.content_type === "application/pdf") &&
        <a href={url + "true" + query} target="_blank" rel="noreferrer">预览</a>}
    </Space>;
  })}</Flex>;
}
