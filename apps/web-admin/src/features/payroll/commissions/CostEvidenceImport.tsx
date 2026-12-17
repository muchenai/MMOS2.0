import { useRef, useState } from 'react';
import { Alert, Button, Space, Typography } from 'antd';
import type { components } from '@mmos/api-client';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';

type Lines = components['schemas']['CommissionBatchOut']['lines'];

function downloadTemplate(month: string, lines: Lines) {
  const subjects = new Map(lines.map(row => [row.subject, row]));
  const rows = [...subjects.values()].flatMap(row => {
    const missing = Object.entries(row.costs).filter(([, value]) => value === null);
    return missing.length ? [{ subject: row.subject, project_id: row.project_id, period_start: row.period_start, period_end: row.period_end, costs: Object.fromEntries(missing.map(([k]) => [k, ''])), basis: '' }] : [];
  });
  const template = { schema_version: 1, state: 'CONFIRMED', salary_month: month, source_ref: '', rows };
  const url = URL.createObjectURL(new Blob([JSON.stringify(template, null, 2)], { type: 'application/json' }));
  const a = document.createElement('a'); a.href = url; a.download = `${month}-待核成本模板.json`; a.click(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function CostEvidenceImport({ month, lines, onReady, knownDigest, onBusy }: { month: string; lines: Lines; onReady: (sha: string) => void; knownDigest: () => string | null | undefined; onBusy: (busy: boolean) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [status, setStatus] = useState('');
  const [loading, setLoading] = useState(false);
  const requestKey = useRef<{ sha: string; uuid: string } | null>(null);
  async function stage() {
    if (!file || loading) return;
    setLoading(true); onBusy(true); setStatus('');
    try {
      if (file.size > 1_048_576) throw new Error('核定成本文件不得超过 1 MiB');
      const raw = await file.arrayBuffer();
      const sha = crypto.subtle ? Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', raw)), b => b.toString(16).padStart(2, '0')).join('') : knownDigest();
      if (!sha) throw new Error('当前浏览器不能计算指纹，请先填写财务底表的 SHA-256，或在 HTTPS 环境办理。');
      const bytes = new Uint8Array(raw); let binary = '';
      for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
      if (requestKey.current?.sha !== sha) requestKey.current = { sha, uuid: createUuid() };
      const receipt = await result(erpApi.POST('/api/v1/payroll/commissions/{month}/cost-evidence', {
        params: { path: { month } }, body: { sha256: sha, content_base64: btoa(binary), idempotency_key: requestKey.current.uuid },
      }));
      onReady(receipt.sha256); setStatus(`已核验 ${receipt.row_count} 条来源，审计回执 #${receipt.audit_id}。保存试算后才会采用。`);
    } catch (e) { setStatus(e instanceof Error ? e.message : '未能暂存，请核对文件后重试'); }
    finally { setLoading(false); onBusy(false); }
  }
  return <Space orientation="vertical" style={{ marginBottom: 16 }}>
    <Typography.Text>核定成本使用 UTF-8 JSON。按本次验收完整交付期填写，不是本次开票分摊后的小计；没有发生额也须有核对依据。</Typography.Text>
    <Space wrap><Button onClick={() => downloadTemplate(month, lines)}>下载本期缺项模板</Button>
      <input type="file" aria-label="选择核定成本文件" accept=".json,application/json" onChange={e => { setFile(e.target.files?.[0] || null); setStatus(''); }} />
      <Button disabled={!file} loading={loading} onClick={() => void stage()}>核验并暂存成本文件</Button></Space>
    {status && <Alert title={status} type={status.startsWith('已核验') ? 'success' : 'warning'} />}
  </Space>;
}
