import { useCallback, useEffect, useState } from 'react';
import { Button, Descriptions, Input, Select, Space, Table, Tag, Typography } from 'antd';
import { ResourceState } from '../../projects/ResourceState';
import { downloadPayrollFile } from '../downloadPayrollFile';
import { usePayrollCommand, usePayrollRead, type OnPayrollDenied } from '../monthlyTrialRequests';
import { filingApi, type FilingEntity, type FilingFile, type FilingRow } from './api';
import { FilingEditor } from './FilingEditor';

type Access = { month: string; onDenied: OnPayrollDenied };
type FileProps = Access & { file: FilingFile; entity: FilingEntity; reload: () => void };
const status = { PENDING: '待核对', CONFIRMED: '已确认', STALE: '待重核', READY: '可生成', EXPORTED: '已导出' };
const jobs = { QUEUED: '排队中', RUNNING: '生成中', READY: '可下载', FAILED: '生成失败' };
const incomeTypes = ['工资薪金', '连续劳务', '非连续劳务', '一次性补偿'];

function FileJob({ month, entity, file, jobId, reload, generate, pending, onDenied }: FileProps & {
  jobId: number; generate: () => void; pending: boolean;
}) {
  const { data, error, reload: refresh } = usePayrollRead(useCallback((signal: AbortSignal) =>
    filingApi.status(jobId, signal), [jobId]), onDenied);
  const download = usePayrollCommand(onDenied);
  const [polls, setPolls] = useState(0);
  const paused = polls >= 30;
  const processing = data?.state === 'QUEUED' || data?.state === 'RUNNING';
  function resume() {
    setPolls(0);
    refresh();
  }
  useEffect(() => {
    if (!processing || paused) return;
    const timer = setTimeout(() => {
      setPolls(value => value + 1);
      refresh();
    }, 2000);
    return () => clearTimeout(timer);
  }, [data, processing, paused, refresh]);
  if (error) return <Space>{error.message}<Button size="small" onClick={resume}>刷新状态</Button></Space>;
  if (!data) return <>读取中</>;
  return <Space wrap>
    <span>#{data.id} · {jobs[data.state]}</span>
    {data.state === 'FAILED' && <Typography.Text type="danger">{data.error}</Typography.Text>}
    {paused && processing && <Button size="small" onClick={resume}>刷新状态</Button>}
    {entity.can_prepare && (!processing || paused) &&
      <Button size="small" disabled={download.pending} loading={pending} onClick={generate}>重新生成</Button>}
    {entity.can_export && data.state === 'READY' && <Button size="small" disabled={pending} loading={download.pending} onClick={() =>
      void download.run(() => filingApi.download(jobId), blob => {
        downloadPayrollFile(blob, `${month}-${entity.id}-${file.tax_type}-申报.xls`);
        reload();
      })}>下载底表</Button>}
    {download.error && <Typography.Text type="danger">{download.error.message}</Typography.Text>}
  </Space>;
}

function FileAction(props: FileProps) {
  const { entity, month, file, onDenied } = props;
  const [jobId, setJobId] = useState(file.job_id);
  const command = usePayrollCommand(onDenied);
  if (file.state === 'PENDING' || file.issues.length || (!entity.can_prepare && !entity.can_export)) return <>—</>;
  function generate() {
    void command.send(file.digest, idempotency_key => filingApi.generate({
      month, entity_id: entity.id, tax_type: file.tax_type, digest: file.digest, idempotency_key,
    }), out => setJobId(out.id));
  }
  return <Space wrap>
    {jobId ? <FileJob key={jobId} {...props} jobId={jobId} generate={generate} pending={command.pending} />
      : entity.can_prepare ? <Button size="small" loading={command.pending} onClick={generate}>生成底表</Button> : '待生成'}
    {command.error && <Typography.Text type="danger">{command.error.message}</Typography.Text>}
  </Space>;
}

export function TaxFiling({ month, onDenied }: Access) {
  const ledger = usePayrollRead(useCallback((signal: AbortSignal) => filingApi.read(month, signal), [month]), onDenied);
  const [entity, setEntity] = useState<number>();
  const [income, setIncome] = useState<string>();
  const [state, setState] = useState<string>();
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<FilingRow>();
  const data = ledger.data;
  if (!data) return <ResourceState error={ledger.error} reload={ledger.reload} />;
  const entities = new Map(data.entities.map(e => [e.id, e]));
  const name = (id: number | null) => id ? entities.get(id)?.name ?? `主体 #${id}` : '待核对';
  const matches = (id: number | null, type: string) => (!entity || entity === id) && (!income || income === type);
  const files = data.files.filter(f => matches(f.entity_id, f.tax_type));
  const rows = data.items.filter(r =>
    (!state || r.state === state) && (r.name.includes(query) || r.employee_no.includes(query)) && (
      (r.parts.length ? r.parts.some(part => matches(part.entity_id, part.tax_type)) : matches(r.entity_id, r.tax_type)) ||
      (Number(r.aq) > 0 && (r.state !== 'CONFIRMED' || Number(r.compensation) > 0) &&
        matches(r.compensation_entity_id ?? r.entity_id, '一次性补偿'))
    ));
  function reload() {
    setEditing(undefined);
    ledger.reload();
  }
  return <div className="erp-scroll-list-scroll-body">
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
      <Space wrap align="center" size={12}>
        <Select allowClear aria-label="报税主体" placeholder="报税主体" style={{ width: 240 }} value={entity} onChange={setEntity}
          options={data.entities.map(e => ({ value: e.id, label: e.name }))} />
        <Select allowClear aria-label="收入情形" placeholder="收入情形" style={{ width: 160 }} value={income} onChange={setIncome}
          options={incomeTypes.map(value => ({ value }))} />
      </Space>
      <Button onClick={reload}>刷新资料</Button>
    </div>
    <Table<FilingFile> size="small" rowKey={f => `${f.entity_id}-${f.tax_type}`} dataSource={files} scroll={{ x: 990 }}
      locale={{ emptyText: '暂无报税底表' }} pagination={{ pageSize: 8, showSizeChanger: false }} columns={[
        { title: '报税主体', width: 160, render: (_, f) => name(f.entity_id) },
        { title: '收入情形', dataIndex: 'tax_type', width: 120 },
        { title: '人数', dataIndex: 'people', width: 80, align: 'right' },
        { title: '收入合计', dataIndex: 'total', width: 120, align: 'right' },
        { title: '资料状态', width: 100, render: (_, f) => <Tag color={f.state === 'PENDING' ? 'orange' : 'green'}>{status[f.state]}</Tag> },
        { title: '异常', render: (_, f) => f.issues.length ? `${f.issues.length} 项 · ${f.issues.join('、')}` : '—' },
        { title: '文件版本及操作', width: 220, render: (_, f) => {
          const scope = entities.get(f.entity_id);
          return scope && <FileAction key={f.digest} file={f} entity={scope} month={month} onDenied={onDenied} reload={reload} />;
        } },
      ]} />
    {data.entities.some(e => e.can_prepare) && <>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, paddingTop: 8, borderTop: '1px solid var(--mmos-divider)' }}>
        <Typography.Text strong>申报分项</Typography.Text>
        <Space wrap align="center" size={12}>
          <Input.Search allowClear aria-label="姓名或员工编号" placeholder="姓名或员工编号" style={{ width: 220 }} onSearch={value => setQuery(value.trim())} />
          <Select allowClear aria-label="确认状态" placeholder="确认状态" style={{ width: 140 }} value={state} onChange={setState}
            options={(['PENDING', 'STALE', 'CONFIRMED'] as const).map(value => ({ value, label: status[value] }))} />
        </Space>
      </div>
      <Table<FilingRow> rowKey="person_id" size="small" dataSource={rows} scroll={{ x: 1440 }}
        pagination={{ defaultPageSize: 20, showSizeChanger: true }} locale={{ emptyText: '暂无申报人员' }}
        expandable={{ expandedRowRender: row => <div className="mmos-expanded-row">
          <Descriptions size="small" items={[
            { key: 'doc', label: '证件类型', children: row.document_type || '待核对' },
            { key: 'source', label: '单报扣减分项', children: row.compensation_entity_id
              ? [name(row.compensation_entity_id), row.compensation_tax_type, row.compensation_project].filter(Boolean).join(' · ') : '—' },
            { key: 'reason', label: '确认说明', children: row.reason || '—' },
            { key: 'history', label: '确认记录', span: 3, children: row.history.length ? <Table
              rowKey="version" size="small" pagination={false} dataSource={row.history} columns={[
                { title: '版本', render: (_, v) => 'V' + v.version },
                { title: '确认人', render: (_, v) => v.confirmed_by_name || '#' + v.confirmed_by_id },
                { title: '确认时间', render: (_, v) => new Date(v.confirmed_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) },
                { title: '报税工资', dataIndex: 'au' }, { title: '离职赔偿金', dataIndex: 'aq' },
                { title: '单报金额', render: (_, v) => v.compensation ?? '—' },
                { title: '申报分项', render: (_, v) => v.parts.map((part, i) =>
                  <div key={i}>{[name(part.entity_id), part.tax_type, part.project, part.amount].filter(Boolean).join(' · ')}</div>) },
                { title: '确认说明', render: (_, v) => v.reason || '—' },
              ]} /> : '—' },
          ]} />
        </div> }}
        columns={[
          { title: '姓名', dataIndex: 'name', width: 100 },
          { title: '员工编号', dataIndex: 'employee_no', width: 150, onCell: () => ({ style: { whiteSpace: 'nowrap' } }) },
          { title: '证件尾号', width: 96, render: (_, r) => r.document_tail.slice(-4) || '—' },
          { title: '报税工资', width: 112, render: (_, r) => r.au ?? '—', align: 'right' },
          { title: '离职赔偿金', dataIndex: 'aq', width: 112, align: 'right' },
          { title: '单报金额', width: 104, align: 'right', render: (_, r) => r.compensation ?? (Number(r.aq) > 0 ? '待确认' : '—') },
          { title: '普通收入分项', width: 250, render: (_, r) => r.parts.length ? r.parts.map((part, i) =>
            <div key={i}>{[name(part.entity_id), part.tax_type, part.project, part.amount].filter(Boolean).join(' · ')}</div>)
            : [name(r.entity_id), r.tax_type].filter(Boolean).join(' · ') },
          { title: '状态', width: 116, render: (_, r) => `${status[r.state]}${r.version ? ` · V${r.version}` : ''}` },
          { title: '异常', width: 260, render: (_, r) => r.issues.join('、') || '—' },
          { title: '操作', fixed: 'right', width: 116, render: (_, r) => r.can_edit &&
            <Button size="small" onClick={() => setEditing(r)}>{r.version ? '更正申报' : '核对分项'}</Button> },
        ]} />
      {editing && <FilingEditor row={editing} ledger={data} close={() => setEditing(undefined)} reload={reload} onDenied={onDenied} />}
    </>}
  </div>;
}
