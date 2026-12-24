import { useRef, useState } from 'react';
import { Alert, Button, Card, Space, Typography } from 'antd';
import type { components } from '@mmos/api-client';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';

type Lines = components['schemas']['CommissionBatchOut']['lines'];
type CostReceipt = components['schemas']['CommissionCostReceipt'];

const apiAny = erpApi as unknown as {
  GET: (path: string, init?: Record<string, unknown>) => Promise<{ data?: unknown; error?: unknown; response: Response }>;
  POST: (path: string, init?: Record<string, unknown>) => Promise<{ data?: unknown; error?: unknown; response: Response }>;
};

export default function CostEvidenceImport({
  month,
  lines,
  onReady,
  onBusy,
}: {
  month: string;
  lines: Lines;
  onReady: (sha: string) => void;
  onBusy: (busy: boolean) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'warning' | 'error'; message: string } | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const requestKey = useRef<{ sig: string; uuid: string } | null>(null);

  const missingCount = new Set(
    lines
      .filter(row => Object.values(row.costs).some(v => v === null))
      .map(row => row.subject),
  ).size;

  async function downloadExcelTemplate() {
    if (downloading || uploading) return;
    setDownloading(true);
    setFeedback(null);
    try {
      const blob = (await result(
        apiAny.GET('/api/v1/payroll/commissions/{month}/cost-evidence/template', {
          params: { path: { month } },
          parseAs: 'blob',
          cache: 'no-store',
        }),
      )) as Blob;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${month}-待核定成本模板.xlsx`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setFeedback({ type: 'error', message: e instanceof Error ? e.message : '模板下载失败，请稍后重试' });
    } finally {
      setDownloading(false);
    }
  }

  async function uploadExcel() {
    if (!file || uploading) return;
    setUploading(true);
    onBusy(true);
    setFeedback(null);
    try {
      if (!/\.xlsx$/i.test(file.name)) {
        throw new Error('请选择标准 Excel（.xlsx）模板文件');
      }
      if (file.size <= 0 || file.size > 1_048_576) {
        throw new Error('成本 Excel 文件需非空且不超过 1MB');
      }
      const sig = `${file.name}:${file.size}:${file.lastModified}`;
      if (requestKey.current?.sig !== sig) {
        requestKey.current = { sig, uuid: createUuid() };
      }
      const receipt = (await result(
        apiAny.POST('/api/v1/payroll/commissions/{month}/cost-evidence/upload', {
          params: { path: { month }, query: { idempotency_key: requestKey.current.uuid } },
          body: { file: file.name },
          bodySerializer: () => {
            const form = new FormData();
            form.append('file', file, file.name);
            return form;
          },
        }),
      )) as CostReceipt;
      onReady(receipt.sha256);
      setFeedback({
        type: 'success',
        message: `已核验 ${receipt.row_count} 条待核定成本记录，保存试算后将自动采用。`,
      });
    } catch (e) {
      setFeedback({ type: 'error', message: e instanceof Error ? e.message : '上传失败，请核对表格内容后重试' });
    } finally {
      setUploading(false);
      onBusy(false);
    }
  }

  return (
    <Card size="small" title="步骤一：导入待核定成本表（Excel）" style={{ marginBottom: 16 }}>
      <Space orientation="vertical" size={10} style={{ width: '100%' }}>
        <Typography.Text type="secondary">
          请下载标准 Excel（.xlsx）模板，按本次验收或试标的完整交付期间填写空白成本项（请勿仅填单张发票分摊额，0 元项也须注明依据）。
          {missingCount > 0 ? ` 当前有 ${missingCount} 个验收/试标批次待补成本。` : ''}
        </Typography.Text>
        <input
          ref={picker}
          type="file"
          hidden
          style={{ display: 'none' }}
          aria-label="选择核定成本文件"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={e => {
            const picked = e.target.files?.[0] || null;
            e.target.value = '';
            setFile(picked);
            setFeedback(null);
          }}
        />
        <Space wrap align="center">
          <Button loading={downloading} disabled={uploading} onClick={() => void downloadExcelTemplate()}>
            下载待核定成本模板（Excel）
          </Button>
          <Button disabled={uploading || downloading} onClick={() => picker.current?.click()}>
            {file ? '重新选择 Excel 文件' : '选择 Excel 文件'}
          </Button>
          <Button type="primary" disabled={!file || downloading} loading={uploading} onClick={() => void uploadExcel()}>
            上传并核验成本表
          </Button>
          {file && <Typography.Text type="secondary">已选：{file.name}</Typography.Text>}
        </Space>
        {feedback && <Alert showIcon type={feedback.type} title={feedback.message} />}
      </Space>
    </Card>
  );
}
