import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, DatePicker, Descriptions, Drawer, Input, InputNumber, Popconfirm, Select, Space, Table, Tag, Typography } from 'antd';
import { PageState, ScrollableListPage } from '@mmos/ui';
import dayjs from 'dayjs';
import { employmentTypeLabel } from '../../hr/employmentTypeLabels';
import { AUTH_EXPIRED_EVENT } from '../../../shared/api/client';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { ApiError, type Capabilities } from '../../projects/api';
import { canOperate, PERMISSIONS_CHANGED_EVENT } from '../../projects/permissions';
import { ResourceState } from '../../projects/ResourceState';
import { useMutation } from '../../projects/useResource';
import { type OnPayrollDenied, usePayrollRead } from '../monthlyTrialRequests';
import { payslipsApi as api, type Employee, type Entry, type Internal, type Job } from './api';

type Scope = { view: boolean; manage: boolean; summary: boolean; export: boolean; settle: boolean };
type Props = { month: string; scope: Scope; onDenied: OnPayrollDenied };
const stateLabel: Record<string, string> = { PENDING: '待生成', GENERATED: '待导出', EXPORTED: '已导出', DELIVERED: '已送达', DISPUTED: '员工有异议', QUEUED: '排队中', RUNNING: '生成中', READY: '可下载', FAILED: '生成失败', OPEN: '登记异议', RESOLVE: '处理异议' };
const employment: Record<string, string> = { EMPLOYED: '在职', LEAVING: '离职中', LEFT: '已离职', PENDING_ONBOARDING: '待入职' };
const kindLabel: Record<string, string> = { BANK: '银行发薪表', TAX: '个税申报表', SINGLE: '单人工资条', ZIP: '工资条压缩包', EXCEL: '工资条汇总明细' };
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

function useWrite(onDenied: OnPayrollDenied) {
  const mutation = useMutation(onDenied);
  const last = useRef<{ signature: string; key: string } | undefined>(undefined);
  const send = <T,>(signature: string, fn: (key: string) => Promise<T>, success: (out: T) => void) => {
    if (last.current?.signature !== signature) last.current = { signature, key: createUuid() };
    const key = last.current.key;
    return mutation.run(() => fn(key), data => { last.current = undefined; success(data); });
  };
  return { ...mutation, send };
}
function Failure({ error }: { error?: Error }) {
  return error ? <Alert type="error" showIcon title={error.message} /> : null;
}

function Detail({ entry, internal, current, onClose, reload, onDenied }: { entry: Entry; internal: boolean; current: boolean; onClose: () => void; reload: () => void; onDenied: OnPayrollDenied }) {
  const detail = usePayrollRead<Employee | Internal>(useCallback((signal: AbortSignal) => internal ? api.reconcile(entry.id, signal) : api.preview(entry.id, signal), [entry.id, internal]), onDenied);
  const [note, setNote] = useState('');
  const write = useWrite(onDenied);
  const audit = detail.data && 'events' in detail.data ? detail.data : undefined;
  const event = audit?.state === 'EXPORTED' ? 'DELIVERED' : audit?.state === 'DELIVERED' ? 'OPEN' : audit?.state === 'DISPUTED' ? 'RESOLVE' : undefined;
  return <Drawer open title={`${internal ? '内部核对' : '员工版预览'} · ${entry.employee_no}`} onClose={onClose} size="large">
    {!detail.data ? <ResourceState error={detail.error} reload={detail.reload} /> : <Space orientation="vertical" style={{ width: '100%' }}>
      <Typography.Title level={4}>{detail.data.month} 工资条 · V{detail.data.version}{detail.data.version > 1 ? ' 更正版' : ''}</Typography.Title>
      {detail.data.reason && <Typography.Text>{detail.data.reason}</Typography.Text>}
      {detail.data.groups.map(g => <Descriptions key={g.title} bordered size="small" title={g.title} items={g.items.map(i => ({ key: i.key, label: i.label, children: i.key === 'G' ? employmentTypeLabel(i.value) : i.value }))} />)}
      {audit && <><Alert showIcon type="info" title={`补发应报税差额 ${audit.as_difference}（仅供财务和人事核对，员工工资条不展示）`} description={audit.internal_reason} />
        <Typography.Title level={5}>导出、送达与异议记录</Typography.Title>
        {audit.events.map((e, i) => <div key={`${e.at}/${i}`}>{e.at} · {stateLabel[e.action] ?? e.action} · 操作人 #{e.actor_id} {e.note}</div>)}
        {!audit.events.length && <Typography.Text type="secondary">暂无办理记录</Typography.Text>}
        {current && event && entry.slip_id && <><Input.TextArea maxLength={500} aria-label="线下办理备注" placeholder={event === 'DELIVERED' ? '送达说明（选填）' : '请填写员工异议或处理结果'} value={note} onChange={e => setNote(e.target.value)} />
          <Button disabled={event !== 'DELIVERED' && !note.trim()} loading={write.pending} onClick={() => {
            const id = entry.slip_id;
            if (id) void write.send(`${id}:${event}:${note}`, key => api.register(entry.id, { expected_slip_id: id, action: event, note: note.trim(), idempotency_key: key }), () => { setNote(''); detail.reload(); reload(); });
          }}>{event === 'DELIVERED' ? '登记已送达' : event === 'OPEN' ? '登记线下异议' : '确认异议已处理'}</Button></>}
      </>}
      <Failure error={write.error} />
    </Space>}
  </Drawer>;
}

function Entries({ month, scope, closeId, ready, onDenied, openJobs, onMaterialized }: Props & { closeId: number | null; ready: boolean; openJobs: () => void; onMaterialized: () => void }) {
  const [search, setSearch] = useState(''); const [department, setDepartment] = useState('');
  const [employmentStatus, setEmploymentStatus] = useState<string>(); const [version, setVersion] = useState<number | null>(null);
  const [page, setPage] = useState(1); const [selected, setSelected] = useState<{ entry: Entry; internal: boolean }>();
  const [format, setFormat] = useState<'PDF' | 'PNG'>('PDF'); const [notice, setNotice] = useState('');
  const ledger = usePayrollRead(useCallback((signal: AbortSignal) => api.entries({ month, search, department, employment_status: employmentStatus, version: version ?? undefined, offset: (page - 1) * 30, limit: 30 }, signal), [month, search, department, employmentStatus, version, page]), onDenied);
  const write = useWrite(onDenied);
  const gen = (all: boolean) => ready && write.send(
    `gen:${closeId ?? month}:${all}`,
    key => api.generate(closeId ? { close_id: closeId, all_staff: all, idempotency_key: key } : { month, all_staff: all, idempotency_key: key }),
    out => { setNotice(`本次生成 ${out.count} 份工资条。`); onMaterialized(); ledger.reload(); },
  );
  const filtered = () => { setPage(1); setSelected(undefined); };
  return <Space orientation="vertical" style={{ width: '100%' }}>
    <Space wrap>
      <Input.Search aria-label="姓名或员工编号" placeholder="姓名或员工编号" allowClear onSearch={v => { setSearch(v.trim()); filtered(); }} />
      <Input.Search aria-label="部门" placeholder="部门全称" allowClear onSearch={v => { setDepartment(v.trim()); filtered(); }} />
      <Select aria-label="在职状态" placeholder="在职状态" style={{ width: 120 }} allowClear value={employmentStatus} onChange={v => { setEmploymentStatus(v); filtered(); }} options={Object.entries(employment).map(([value, label]) => ({ value, label }))} />
      {scope.manage && <InputNumber aria-label="历史版本" placeholder="历史版本号" min={1} precision={0} value={version} onChange={v => { setVersion(v); filtered(); }} />}
      {scope.manage && ready && version == null && <><Button type="primary" disabled={write.pending} onClick={() => void gen(false)}>生成工资条</Button><Popconfirm title="确认为本月全部员工重新生成工资条吗？" onConfirm={() => void gen(true)}><Button disabled={write.pending}>全员重新生成</Button></Popconfirm></>}
      {scope.export && <Select aria-label="工资条个人文件格式" value={format} onChange={setFormat} options={[{ value: 'PDF' }, { value: 'PNG' }]} />}
    </Space>
    {version != null && <Alert type="info" title={`当前仅查看历史版本 V${version}，不可导出或登记。`} />}
    {notice && <Alert type="success" title={notice} />}<Failure error={write.error} />
    {!ledger.data ? <ResourceState error={ledger.error} reload={ledger.reload} /> : <Table<Entry> size="small" rowKey="id" dataSource={ledger.data.items} scroll={{ x: 950 }} pagination={{ current: page, pageSize: 30, total: ledger.data.count, showSizeChanger: false, onChange: p => { setPage(p); setSelected(undefined); } }} columns={[
      { title: '员工编号', dataIndex: 'employee_no' }, { title: '姓名', dataIndex: 'name' }, { title: '部门', dataIndex: 'department' }, { title: '在职状态', render: (_, r) => employment[r.employment_status] ?? r.employment_status },
      { title: '工资条版本', render: (_, r) => r.version ? `V${r.version}` : '—' }, { title: '状态', render: (_, r) => stateLabel[r.state] ?? r.state },
      { title: '操作', render: (_, r) => r.slip_id && <Space wrap>{version == null && closeId && <Button size="small" onClick={() => setSelected({ entry: r, internal: false })}>员工版预览</Button>}
        {scope.manage && <Button size="small" onClick={() => setSelected({ entry: r, internal: true })}>内部核对/登记送达</Button>}
        {scope.export && closeId && version == null && <Button size="small" disabled={write.pending} onClick={() => void write.send(`single:${closeId}:${r.slip_id}:${format}`, key => api.export({ close_id: closeId, person_id: r.person_id, department: '', kind: 'SINGLE', file_format: format, idempotency_key: key }), openJobs)}>导出单人 {format}</Button>}</Space> },
    ]} />}
    {selected && <Detail key={`${selected.entry.id}:${selected.internal}`} {...selected} current={version == null && !!closeId} onClose={() => setSelected(undefined)} onDenied={onDenied} reload={ledger.reload} />}
  </Space>;
}

function Summary({ month, onDenied }: Pick<Props, 'month' | 'onDenied'>) {
  const data = usePayrollRead(useCallback((signal: AbortSignal) => api.summary(month, signal), [month]), onDenied);
  if (!data.data) return <ResourceState error={data.error} reload={data.reload} />;
  const s = data.data;
  return <Descriptions title={`${s.month} 全月薪资汇总（V${s.version}）`} bordered items={[
    { key: 'people', label: '人数', children: s.people }, { key: 'taxable', label: '报税工资合计', children: s.AU },
    { key: 'deductions', label: '代扣合计', children: s.BA }, { key: 'net', label: '实发工资合计', children: s.BB },
    ...Object.entries(s.states).map(([k, v]) => ({ key: k, label: stateLabel[k] ?? k, children: `${v} 人` })),
  ]} />;
}

function Jobs({ month, formal, closeId, ready, onDenied, onMaterialized }: { month: string; formal: boolean; closeId: number | null; ready: boolean; onDenied: OnPayrollDenied; onMaterialized: () => void }) {
  const jobs = usePayrollRead(useCallback((signal: AbortSignal) => api.jobs(month, formal, signal), [month, formal]), onDenied);
  const [department, setDepartment] = useState(''); const [format, setFormat] = useState<'PDF' | 'PNG'>('PDF');
  const write = useWrite(onDenied);
  const canRequest = formal ? ready : Boolean(closeId);
  function submit(kind: 'BANK' | 'TAX' | 'EXCEL' | 'ZIP') {
    if (kind === 'BANK' || kind === 'TAX') {
      if (!ready) return;
      return write.send(`${closeId ?? month}/${kind}`, key => api.settle(
        closeId ? { close_id: closeId, kind, idempotency_key: key } : { month, kind, idempotency_key: key },
      ), () => { onMaterialized(); jobs.reload(); });
    }
    if (!closeId) return;
    return write.send(`${closeId}/${kind}/${format}/${department}`, key => api.export({
      close_id: closeId, kind, file_format: kind === 'EXCEL' ? 'XLSX' : format, department: department.trim(), idempotency_key: key,
    }), jobs.reload);
  }
  return <Space orientation="vertical" style={{ width: '100%' }}>
    <Typography.Paragraph>{formal ? '按已核对的工资数据和核准模板生成表格。导出文件不会触发银行打款或税务申报。' : '部门留空时导出全月数据。压缩包包含每人工资条和 Excel 汇总表。单人工资条可在「员工工资条」中导出。'}</Typography.Paragraph>
    <Space wrap>{!formal && <><Input aria-label="批量导出部门" placeholder="部门全称（留空为全月）" maxLength={300} value={department} onChange={e => setDepartment(e.target.value)} /><Select aria-label="批量文件格式" value={format} onChange={setFormat} options={[{ value: 'PDF' }, { value: 'PNG' }]} /></>}
      {(formal ? ['BANK', 'TAX'] as const : ['ZIP', 'EXCEL'] as const).map(k => <Button key={k} disabled={!canRequest || write.pending} onClick={() => void submit(k)}>{formal && '导出'}{kindLabel[k]}</Button>)}
      <Button onClick={jobs.reload}>刷新进度</Button></Space>
    <Failure error={write.error} />
    {!jobs.data ? <ResourceState error={jobs.error} reload={jobs.reload} /> : <Table<Job> rowKey="id" size="small" pagination={false} dataSource={jobs.data.items} scroll={{ x: 650 }} columns={[
      { title: '任务', dataIndex: 'id' }, { title: '类型', render: (_, r) => kindLabel[r.kind] }, { title: '范围', render: (_, r) => `${r.people} 人` },
      { title: '状态', render: (_, r) => r.close_id !== closeId ? '已过期（请重新生成）' : stateLabel[r.state] }, { title: '失败原因', dataIndex: 'error_code', render: code => code ? exportErrors[code] ?? `导出失败（${code}）` : '—' },
      { title: '操作', render: (_, r) => r.close_id === closeId && (r.state === 'READY' ? <Button disabled={write.pending} onClick={() => void write.run(() => api.download(r.id, formal), blob => {
        const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = r.filename; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      })}>下载文件</Button> : <Button disabled={write.pending || r.attempts >= 3} onClick={() => void write.send(`retry:${r.id}`, key => api.retry(r.id, formal, key), jobs.reload)}>重试</Button>) },
    ]} />}
  </Space>;
}

function Workspace({ month, scope, onMonth, onDenied }: Props & { onMonth: (v: string) => void }) {
  const period = usePayrollRead(useCallback((signal: AbortSignal) => api.period(month, signal), [month]), onDenied);
  const tabs = [...(scope.view || scope.manage ? [{ key: 'entries', label: '员工工资条' }] : []), ...(scope.summary ? [{ key: 'summary', label: '全月汇总' }] : []), ...(scope.export ? [{ key: 'jobs', label: '工资条导出' }] : []), ...(scope.settle ? [{ key: 'settlements', label: '发薪与报税表' }] : [])];
  const [tab, setTab] = useState(tabs[0].key);
  const closeId = period.data?.close_id ?? null;
  const ready = Boolean(closeId || period.data?.ready);
  const periodTag = !period.data ? null : (
    period.data.state === 'LOCKED' || (closeId && !period.data.state)
      ? `已归档 V${period.data.version}`
      : ready
        ? `可生成 V${period.data.version}`
        : '待算薪核对'
  );
  return <ScrollableListPage title="每月工资条" tabs={tabs} activeKey={tab} onTabChange={setTab} filters={<Space wrap><DatePicker picker="month" aria-label="工资归属月" value={dayjs(`${month}-01`)} allowClear={false} onChange={d => d && onMonth(d.format('YYYY-MM'))} /><Button onClick={period.reload}>刷新状态</Button>
    {periodTag && <Tag color={ready ? 'processing' : 'default'}>{periodTag}</Tag>}</Space>}>
    {!period.data ? <ResourceState error={period.error} reload={period.reload} /> : <>
      {!ready && <Alert type="info" showIcon title="请先在「月薪核对归档」完成本月算薪核对，再生成工资条或导出发薪与报税表。" />}
      {tab === 'entries' && <Entries key={String(closeId ?? ready)} month={month} scope={scope} closeId={closeId} ready={ready} onDenied={onDenied} openJobs={() => setTab('jobs')} onMaterialized={period.reload} />}
      {tab === 'summary' && ready && <Summary month={month} onDenied={onDenied} />}
      {(tab === 'jobs' || tab === 'settlements') && <Jobs key={`${tab}:${closeId ?? 'calc'}`} month={month} formal={tab === 'settlements'} closeId={closeId} ready={ready} onDenied={onDenied} onMaterialized={period.reload} />}
    </>}
  </ScrollableListPage>;
}

export default function PayslipsPage({ capabilities }: { capabilities: Capabilities }) {
  const [month, setMonth] = useState(() => dayjs().subtract(1, 'month').format('YYYY-MM'));
  const [denied, setDenied] = useState<Error>(); const [rev, setRev] = useState(0);
  useEffect(() => {
    const refresh = () => setRev(n => n + 1); const expire = () => setDenied(new ApiError(401, undefined));
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, refresh); window.addEventListener(AUTH_EXPIRED_EVENT, expire);
    return () => { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refresh); window.removeEventListener(AUTH_EXPIRED_EVENT, expire); };
  }, []);
  const has = (p: string) => canOperate(capabilities, `payroll.${p}`);
  const scope = { view: has('view_payslips'), manage: has('manage_payslips'), summary: has('view_payslip_summary'), export: has('export_payslips'), settle: has('export_salary_settlement') };
  if (!Object.values(scope).some(Boolean)) return <PageState state="forbidden" />;
  if (denied) return <ResourceState error={denied} reload={() => setDenied(undefined)} />;
  return <Workspace key={`${month}:${Object.values(scope).join(':')}:${rev}`} month={month} onMonth={setMonth} scope={scope} onDenied={setDenied} />;
}
