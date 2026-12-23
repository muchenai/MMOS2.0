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
  return <Modal open title={`批量导入补发表 · ${month}`} onCancel={() => { if (!busy) close(); }}
    footer={<Space><Button disabled={busy} onClick={close}>{receipt ? '完成' : '取消'}</Button>
      {!receipt && <Button type="primary" loading={action.pending} disabled={!file || busy || conflict} onClick={submit}>确认导入</Button>}</Space>}>
    {receipt ? <Alert showIcon type="success" title={`批次 #${receipt.batch_id} 已导入 ${receipt.row_count} 行`} description={
      <p style={{ margin: 0 }}>已成功导入 {receipt.month} 补发数据并刷新本月工资试算。</p>
    } /> : <Space orientation="vertical" style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        title="操作指引"
        description={
          <ol style={{ margin: '4px 0 0', paddingLeft: 18 }}>
            <li>仅支持考勤已确认锁定、且月薪尚未归档的月份导入。</li>
            <li>请先下载标准模板，按员工编号每人填写一行；本次导入仅更新「补发金额」和「补发应报税金额」。</li>
            <li>调整版本请参照月薪试算当前版本填写（未调整过填 0）；金额不为 0 时需填写不带等号的计算式（例如 <code>200+50</code>）。</li>
            <li>校验为整批生效：如任意一行填写有误，整批均不会入账，修改后重新上传即可。</li>
          </ol>
        }
      />
      <Button disabled={busy} loading={download.pending} onClick={getTemplate}>下载模板及填写说明</Button>
      <input ref={picker} hidden style={{ display: 'none' }} type="file" aria-label="补发表文件" accept=".xlsx" disabled={busy} onChange={event => {
        const next = event.currentTarget.files?.[0];
        event.currentTarget.value = '';
        if (!next) return;
        action.reset();
        const valid = /\.xlsx$/i.test(next.name) && next.size > 0 && next.size <= 1024 * 1024;
        setInvalid(valid ? '' : '请选择非空且不超过 1MB 的 .xlsx 补发表'); setFile(valid ? next : undefined);
      }} />
      <Button disabled={busy} onClick={() => picker.current?.click()}>{file ? '重新选择补发表' : '选择补发表'}</Button>
      <Typography.Text type="secondary">{file ? '已选 1 个 Excel 文件' : '支持 .xlsx 文件，最多 500 行，大小不超过 1MB。'}</Typography.Text>
      {invalid && <Alert showIcon type="warning" title={invalid} />}
      {download.error && <Alert showIcon type="error" title={download.error.message} />}
      {action.error && <Alert showIcon type="error" title={action.error.message} description={conflict ? '请核对批次或刷新月薪试算，再选择修改后的补发表。' : undefined} />}
    </Space>}
  </Modal>;
}

export function ArrearsImport(props: Props) {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}>导入补发表</Button>
    {open && <ImportDialog {...props} close={() => setOpen(false)} />}</>;
}
