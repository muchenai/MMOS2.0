import { canOpenOriginal } from "../../shared/finance/fieldAccess";
import { useEffect, useRef } from 'react';
import { Button, Tag } from 'antd';
import type { Schema } from '../projects/api';
import { useMutation } from '../projects/useResource';
import { contractsApi } from './api';

type Attachment = Schema['ContractDetail']['attachments'][number];
type Props = { contractId: number; attachments: Attachment[]; reload: () => void; onDenied: (error: Error) => void };
const statusLabels: Record<string, string> = { PENDING: '等待归档', RUNNING: '归档中', READY: '已归档', FAILED: '归档失败' };
const previewTypes = new Set(['application/pdf', 'image/jpeg', 'image/png', 'image/gif', 'image/webp']);

function fileLink(value: string | null, contractId: number, attachmentId: number) {
  if (!value) return undefined;
  try {
    const url = new URL(value, window.location.origin);
    const path = `/api/v1/annotation-projects/contracts/${contractId}/attachments/${attachmentId}`;
    return url.origin === window.location.origin && !url.username && !url.password && url.pathname === path
      ? `${url.pathname}${url.search}` : undefined;
  } catch { return undefined; }
}

function fileSize(size: number | null) {
  if (size === null) return '大小未知';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${Number((size / 1024).toFixed(1))} KB`;
  return `${Number((size / (1024 * 1024)).toFixed(1))} MB`;
}

function AttachmentRow({ contractId, attachment, reload, onDenied }: Omit<Props, 'attachments'> & { attachment: Attachment }) {
  const mutation = useMutation(onDenied);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const ready = attachment.status === 'READY' && canOpenOriginal(attachment.field_access, attachment.field_key);
  const download = ready ? fileLink(attachment.download_url, contractId, attachment.id) : undefined;
  const preview = ready && previewTypes.has(attachment.content_type ?? "") ? fileLink(attachment.preview_url, contractId, attachment.id) : undefined;
  return <li className="contract-attachment">
    <div className="contract-attachment-heading"><span>{attachment.name}</span><Tag color={ready ? 'success' : attachment.status === 'FAILED' ? 'error' : 'default'}>{statusLabels[attachment.status ?? ""] ?? attachment.status}</Tag></div>
    <div className="contract-attachment-actions"><span>{fileSize(attachment.size)}</span>
      {preview && <a href={preview} target="_blank" rel="noreferrer" aria-label={`查看 ${attachment.name}`}>查看</a>}
      {download && <a href={download} download aria-label={`下载 ${attachment.name}`}>下载</a>}
      {attachment.current && attachment.status === 'FAILED' && attachment.can_retry && <Button size="small" loading={mutation.pending} aria-label={`重试归档 ${attachment.name}`} onClick={() => {
        void mutation.run(() => {
          const controller = new AbortController();
          request.current = controller;
          return contractsApi.retryAttachment(contractId, attachment.id, controller.signal);
        }, reload);
      }}>重试归档</Button>}
    </div>
    {attachment.status === 'FAILED' && <p className="contract-attachment-error">{attachment.error_message || '请联系来源管理员检查附件读取权限和归档服务后重试。'}{attachment.error_code && `（${attachment.error_code}）`}</p>}
    {mutation.error && <p role="alert" className="contract-attachment-error">{mutation.error.message}</p>}
  </li>;
}

export function ContractAttachments({ attachments, ...props }: Props) {
  const current = attachments.filter(attachment => attachment.current && canOpenOriginal(attachment.field_access, attachment.field_key));
  const historical = attachments.filter(attachment => !attachment.current && canOpenOriginal(attachment.field_access, attachment.field_key) && attachment.status === 'READY');
  const rows = (items: Attachment[]) => <ul className="contract-attachments">{items.map(attachment => <AttachmentRow key={`${props.contractId}:${attachment.id}`} {...props} attachment={attachment} />)}</ul>;
  return <>{current.length > 0 && rows(current)}{historical.length > 0 && <details className="contract-attachment-history"><summary>历史附件（{historical.length}）</summary>{rows(historical)}</details>}</>;
}
