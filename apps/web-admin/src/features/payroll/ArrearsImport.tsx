import { useRef, useState } from 'react';
import { Alert, Button, Modal, Space, Typography } from 'antd';
import { ApiError } from '../projects/api';
import { useMutation } from '../projects/useResource';
import { arrearsApi, type ArrearsReceipt } from './arrearsApi';
import { type OnPayrollDenied, usePayrollAction } from './monthlyTrialRequests';

type Props = { month: string; onDenied: OnPayrollDenied; onImported: () => void };

function ImportDialog({ month, onDenied, onImported, close }: Props & { close: () => void }) {
  const picker = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File>();
  const [invalid, setInvalid] = useState('');
  const [receipt, setReceipt] = useState<ArrearsReceipt>();
  const action = usePayrollAction(onDenied);
  const download = useMutation(onDenied);
  const busy = action.pending || download.pending;
  const conflict = action.error instanceof ApiError && action.error.status === 409;
  function getTemplate() {
    void download.run(arrearsApi.template, blob => {
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = '标准补发表.xlsx'; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }
  function submit() {
    if (!file || receipt) return;
    void action.run(key => arrearsApi.importFile(month, key, file), data => {
      setReceipt(data); setFile(undefined); onImported();
    });
  }
  return <Modal open title={`标准补发表导入 · ${month}`} onCancel={() => { if (!busy) close(); }}
    footer={<Space><Button disabled={busy} onClick={close}>{receipt ? '完成' : '取消'}</Button>
      {!receipt && <Button type="primary" loading={action.pending} disabled={!file || busy || conflict} onClick={submit}>确认整批导入</Button>}</Space>}>
    {receipt ? <Alert showIcon type="success" title={`批次 #${receipt.batch_id} 已导入 ${receipt.row_count} 行`} description={<>
      <p>已请求刷新 {receipt.month} 工资试算。</p><Typography.Text copyable style={{ overflowWrap: 'anywhere' }}>SHA-256：{receipt.source_sha256}</Typography.Text>
    </>} /> : <Space orientation="vertical" style={{ width: '100%' }}>
      <Typography.Paragraph>仅导入已封口且未锁账的工资月。按人员 ID 或准确工号匹配，每人一行。证件选填，填写时须为完整文本。仅更新 AR 补发和 AS 补发应报税，不改待岗补贴、离职赔偿及扣款。</Typography.Paragraph>
      <Typography.Paragraph>按月薪试算填写预期调整版本（未调整填 0）。金额须明确填写；非零项另填不带等号的已核四则。原 Excel 公式只留档，不参与计算。任一行未通过，整批不写入。</Typography.Paragraph>
      <Button disabled={busy} loading={download.pending} onClick={getTemplate}>下载模板及填写说明</Button>
      <input ref={picker} hidden type="file" aria-label="标准补发表文件" accept=".xlsx" disabled={busy} onChange={event => {
        const next = event.currentTarget.files?.[0];
        event.currentTarget.value = '';
        if (!next) return;
        action.reset();
        const valid = /\.xlsx$/i.test(next.name) && next.size > 0 && next.size <= 1024 * 1024;
        setInvalid(valid ? '' : '请选择非空且不超过 1 MiB 的 .xlsx 标准补发表'); setFile(valid ? next : undefined);
      }} />
      <Button disabled={busy} onClick={() => picker.current?.click()}>{file ? '重新选择补发表' : '选择补发表'}</Button>
      <Typography.Text type="secondary">{file ? '已选择 1 份工作簿' : '支持 .xlsx，最多 500 行、1 MiB。'}</Typography.Text>
      {invalid && <Alert showIcon type="warning" title={invalid} />}
      {download.error && <Alert showIcon type="error" title={download.error.message} />}
      {action.error && <Alert showIcon type="error" title={action.error.message} description={conflict ? '请核对批次或刷新工资试算中的版本，再选择修订后的补发表。' : undefined} />}
    </Space>}
  </Modal>;
}

export function ArrearsImport(props: Props) {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}>导入标准补发表</Button>
    {open && <ImportDialog {...props} close={() => setOpen(false)} />}</>;
}
