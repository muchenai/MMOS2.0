import { useCallback, useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Modal, Select, Space, Table } from 'antd';
import { downloadPayrollFile } from '../downloadPayrollFile';
import { ResourceState } from '../../projects/ResourceState';
import { usePayrollCommand, usePayrollRead, type OnPayrollDenied } from '../monthlyTrialRequests';
import { payslipsApi as api, type BankOption, type Job } from './api';

const kindLabel: Record<string, string> = { BANK: '发薪表', TAX: '旧版个税申报表', SINGLE: '单人工资条', ZIP: '工资条压缩包', EXCEL: '工资条汇总明细' };
const exportErrors: Record<string, string> = {
  BROKER_UNAVAILABLE: '导出服务暂不可用', LEASE_EXHAUSTED: '生成超时，已达到重试上限', LEASE_LOST: '任务已超时',
  AUTHORIZATION_REVOKED: '导出权限已撤销', SOURCE_UNAVAILABLE: '工资数据暂不可用',
  CLOSE_OR_CONFIG_CHANGED: '工资版本或导出设置已变更', FILE_GENERATION_FAILED: '文件生成失败',
  MISSING_ALLOCATION: '缺少分摊记录', INCOMPLETE_ALLOCATION: '分摊明细不全', UNBALANCED_ALLOCATION: '分摊金额核对不一致',
  UNKNOWN_TAX_TYPE: '报税类型未确认', NEGATIVE_PAYMENT: '发薪金额为负',
  MISSING_FROZEN_IDENTITY: '缺少已核对的证件信息', MISSING_FROZEN_BANK: '缺少已核对的银行信息',
  EMPTY_SCOPE: '暂无可导出的人员', FONT_UNAVAILABLE: '文件字体不可用', FONT_MISSING_GLYPH: '文件字体无法显示部分字符',
  INVALID_FORMAT: '文件格式不支持', EXPORT_TOO_LARGE: '导出文件过大', ENCRYPTION_UNAVAILABLE: '文件加密服务暂不可用',
};


type Props = { month: string; bank: boolean; closeId?: number | null; onDenied: OnPayrollDenied };
type ExportProps = Pick<Props, 'month' | 'onDenied'> & { reload: () => void };
const states: Record<string, string> = { QUEUED: '排队中', RUNNING: '生成中', READY: '可下载', FAILED: '生成失败' };

function BulkExport({ closeId, reload, onDenied }: Pick<Props, 'closeId' | 'onDenied'> & { reload: () => void }) {
  const [department, setDepartment] = useState('');
  const [format, setFormat] = useState<'PDF' | 'PNG'>('PDF');
  const write = usePayrollCommand(onDenied);
  function submit(kind: 'EXCEL' | 'ZIP') {
    if (!closeId) return;
    return write.send(`${closeId}/${kind}/${format}/${department}`, key => api.export({
      close_id: closeId, kind, file_format: kind === 'EXCEL' ? 'XLSX' : format,
      department: department.trim(), idempotency_key: key,
    }), reload);
  }
  return <Space wrap>
    <Input aria-label="批量导出部门" placeholder="部门全称（留空为全月）" maxLength={300} value={department} onChange={e => setDepartment(e.target.value)} />
    <Select aria-label="批量文件格式" value={format} onChange={setFormat} options={[{ value: 'PDF' }, { value: 'PNG' }]} />
    {(['ZIP', 'EXCEL'] as const).map(k => <Button key={k} disabled={!closeId || write.pending} onClick={() => void submit(k)}>{kindLabel[k]}</Button>)}
    {write.error && <Alert type="error" title={write.error.message} />}
  </Space>;
}

const optionId = (item: BankOption) => item.close_id ? `close-${item.close_id}` : `trial-${item.calculation_id}`;

function BankExport({ month, onDenied, reload }: ExportProps) {
  const options = usePayrollRead(useCallback((signal: AbortSignal) => api.bankOptions(month, signal), [month]), onDenied);
  const [entity, setEntity] = useState<number>();
  const [choice, setChoice] = useState<string>();
  const [confirm, setConfirm] = useState(false);
  const [approval, setApproval] = useState('');
  const [reason, setReason] = useState('');
  const write = usePayrollCommand(onDenied);
  if (!options.data) return <ResourceState error={options.error} reload={options.reload} />;
  const entities = new Map(options.data.items.map(item => [item.entity_id, item.entity_name]));
  const versions = options.data.items.filter(item => item.entity_id === entity);
  const selected = versions.find(item => optionId(item) === choice);
  function reset() {
    setConfirm(false);
    setApproval('');
    setReason('');
    write.reset();
  }
  function submit(item: BankOption) {
    const target = item.close_id
      ? { close_id: item.close_id, approval_ref: '' }
      : { month, calculation_id: item.calculation_id, approval_ref: approval.trim(), reason: reason.trim() };
    const request = { kind: 'BANK' as const, entity_id: item.entity_id, historical: item.historical, ...target };
    void write.send(JSON.stringify(request), key => api.settle({ ...request, idempotency_key: key }), () => {
      reset();
      if (!item.close_id) { setChoice(undefined); options.reload(); }
      reload();
    });
  }
  return <Space orientation="vertical" style={{ width: '100%' }}>
    <Space wrap>
      <Select aria-label="发薪主体" placeholder="发薪主体" style={{ width: 240 }} value={entity}
        options={Array.from(entities, ([value, label]) => ({ value, label }))}
        onChange={v => { setEntity(v); setChoice(undefined); reset(); }} disabled={write.pending} />
      <Select aria-label="批次版本" placeholder="批次版本" style={{ width: 190 }} value={choice}
        options={versions.map(v => ({ value: optionId(v), label: `V${v.version} · ${v.historical ? '历史版本' : v.close_id ? '已归档' : '待归档'}` }))}
        onChange={v => { setChoice(v); reset(); }} disabled={!entity || write.pending} />
      <Button disabled={write.pending} onClick={() => { reset(); setChoice(undefined); setEntity(undefined); options.reload(); }}>刷新批次</Button>
      <Button type="primary" disabled={!selected || !!selected.issues.length || (!selected.close_id && !selected.calculation_id)}
        loading={write.pending && !confirm} onClick={() => {
          if (selected) {
            if (!selected.close_id || selected.historical) setConfirm(true);
            else submit(selected);
          }
        }}>{selected?.historical ? '重导历史版' : '导出发薪表'}</Button>
    </Space>
    {!options.data.items.length && <Alert type="info" title="暂无发薪批次" />}
    {write.error && !confirm && <Alert type="error" title={write.error.message} />}
    {selected && <>
      <Descriptions size="small" items={[
        { key: 'month', label: '归属月', children: month },
        { key: 'people', label: '人数', children: selected.people },
        { key: 'total', label: '实发合计', children: selected.total },
      ]} />
      {!!selected.issues.length && <Alert type="error" showIcon title={selected.issues.join('、')} />}
      <Table size="small" rowKey="person_id" dataSource={selected.rows} pagination={{ pageSize: 10, showSizeChanger: false }}
        locale={{ emptyText: '暂无发薪明细' }} columns={[
          { title: '人员姓名', dataIndex: 'name' }, { title: '银行', dataIndex: 'bank_name' },
          { title: '卡号（尾号）', render: (_, row) => row.bank_last4 ? `**** ${row.bank_last4}` : '—' },
          { title: '金额', dataIndex: 'amount', align: 'right' },
        ]} />
      {confirm && <Modal open title={selected.historical ? '确认重导历史版本' : '确认归档并导出发薪表'}
        confirmLoading={write.pending} onCancel={() => { if (!write.pending) reset(); }}
        okText={selected.historical ? '确认重导' : '确认归档'} onOk={() => submit(selected)}
        okButtonProps={{ disabled: !selected.close_id && !approval.trim() }}>
        <p>{selected.entity_name} · {month} · V{selected.version} · {selected.people} 人 · {selected.total} 元</p>
        {!selected.close_id && <Form layout="vertical" disabled={write.pending}>
          <Form.Item required label="飞书终审通过单号"><Input aria-label="飞书终审通过单号" maxLength={200} value={approval} onChange={e => setApproval(e.target.value)} /></Form.Item>
          <Form.Item label="归档确认说明"><Input.TextArea aria-label="归档确认说明" maxLength={500} value={reason} onChange={e => setReason(e.target.value)} /></Form.Item>
        </Form>}
        {write.error && <Alert type="error" title={write.error.message} />}
      </Modal>}
    </>}
  </Space>;
}

export function PayExports({ month, bank, closeId, onDenied }: Props) {
  const jobs = usePayrollRead(useCallback((signal: AbortSignal) => api.jobs(month, bank, signal), [month, bank]), onDenied);
  const write = usePayrollCommand(onDenied);
  const available = (r: Job) => r.available && (bank ? r.kind === 'BANK' : r.close_id === closeId);
  return <Space orientation="vertical" style={{ width: '100%' }}>
    {bank ? <BankExport month={month} onDenied={onDenied} reload={jobs.reload} />
      : <BulkExport closeId={closeId} onDenied={onDenied} reload={jobs.reload} />}
    <Button onClick={jobs.reload}>刷新进度</Button>
    {write.error && <Alert type="error" title={write.error.message} />}
    {!jobs.data ? <ResourceState error={jobs.error} reload={jobs.reload} /> :
      <Table<Job> rowKey="id" size="small" pagination={{ pageSize: 10, showSizeChanger: false }}
        locale={{ emptyText: '暂无导出任务' }} dataSource={jobs.data.items} scroll={{ x: 850 }} columns={[
          { title: '任务', dataIndex: 'id' }, { title: '类型', render: (_, r) => kindLabel[r.kind] },
          { title: '发薪主体', hidden: !bank, render: (_, r) => r.entity_id && `#${r.entity_id}` },
          { title: '批次版本', render: (_, r) => `V${r.version}${r.historical ? ' 历史版' : ''}` },
          { title: '人数', dataIndex: 'people' }, { title: '金额', dataIndex: 'total', hidden: !bank },
          { title: '状态', render: (_, r) => available(r) ? states[r.state] ?? r.state : '已失效' },
          { title: '失败原因', render: (_, r) => r.error_code ? exportErrors[r.error_code] ?? `导出失败（${r.error_code}）` : '—' },
          { title: '操作', render: (_, r) => available(r) && (
            r.state === 'READY' ? <Button disabled={write.pending} onClick={() =>
              void write.run(() => api.download(r.id, bank), blob => downloadPayrollFile(blob, r.filename))}>下载文件</Button>
              : r.state === 'FAILED' && <Button disabled={write.pending || r.attempts >= 3} onClick={() =>
                void write.send(`retry:${r.id}`, key => api.retry(r.id, bank, key), jobs.reload)}>重试</Button>
          ) },
        ]} />}
  </Space>;
}
