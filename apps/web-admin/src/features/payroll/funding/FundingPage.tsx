import { useCallback, useEffect, useState } from 'react';
import { PageState, ScrollableListPage } from '@mmos/ui';
import { Alert, Button, DatePicker, Select, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import { AUTH_EXPIRED_EVENT } from '../../../shared/api/client';
import { formatDateTime } from '../../../shared/presentation/dateTime';
import { ApiError, type Capabilities } from '../../projects/api';
import { canOperate, PERMISSIONS_CHANGED_EVENT } from '../../projects/permissions';
import { ResourceState } from '../../projects/ResourceState';
import { usePayrollAction, usePayrollRead, type OnPayrollDenied } from '../monthlyTrialRequests';
import { trialColumns } from '../monthlyTrialColumns';
import { fundingApi, saveWorkbook, type FundingGroup, type FundingWorkbook } from './fundingApi';

const extraLabels: Record<string, string> = { employer_social: '单位社保', employer_fund: '单位公积金', income_tax: '个税', employer_liability: '雇主责任险' };
const display = (v: string | null | undefined) => v ?? '—';
function groupId(row: FundingGroup) { return `${row.scope}:${row.entity_id ?? 'unassigned'}`; }

function Breakdown({ row }: { row: FundingGroup }) {
  return <Space orientation="vertical">
    <span>已知应发小计：{display(row.known_gross)}；已知代扣小计：{display(row.known_withheld)}；可估行实发小计：{display(row.known_net)}。这些小计不是全员完整金额。</span>
    <span>已就绪构成：{Object.entries(row.components).map(([key, value]) => `${trialColumns[key] ?? key} ${value}`).join('；') || '暂无'}</span>
    <span>取数来源：{Object.entries(row.sources).map(([label, n]) => `${label} ${n} 人`).join('；') || '暂无'}</span>
    <span>待补：{Object.entries(row.pending).map(([label, n]) => `${label}（${n}）`).join('；') || '未发现缺项'}</span>
    {Object.keys(row.extras).length > 0 && <span>附带项：{Object.entries(row.extras).map(([key, value]) => `${extraLabels[key] ?? key}：${value ?? '待补'}`).join('；')}</span>}
  </Space>;
}

function Groups({ id, onDenied }: { id: number; onDenied: OnPayrollDenied }) {
  const view = usePayrollRead(useCallback((signal: AbortSignal) => fundingApi.detail(id, signal), [id]), onDenied);
  if (!view.data || view.error) return <ResourceState error={view.error} reload={view.reload} />;
  const data = view.data;
  return <>
    <Typography.Paragraph>备资 V{data.version} · 上月基线：{data.previous_version ? `已锁 V${data.previous_version}` : '无有效锁账'} · 本月正式版：{data.locked_version ? `已锁 V${data.locked_version}` : '未锁或已反锁'}。金额单位：元。</Typography.Paragraph>
    <Table<FundingGroup> size="small" rowKey={groupId} dataSource={data.groups} pagination={false} scroll={{ x: 1200 }}
      expandable={{ expandedRowRender: row => <Breakdown row={row} /> }} columns={[
        { title: '范围', dataIndex: 'name' },
        { title: '收支齐备人数 / 范围人数', render: (_, row) => `${row.ready_people} / ${row.people}` },
        { title: '预估应发', dataIndex: 'gross', render: display },
        { title: '预估代扣', dataIndex: 'withheld', render: display },
        { title: '预估实发', dataIndex: 'net', render: display },
        { title: '可估行实发小计', dataIndex: 'known_net', render: display },
        { title: '上月已锁实发', dataIndex: 'prior_net', render: display },
        { title: '环比增减额', dataIndex: 'change', render: display },
        { title: '环比增减率', dataIndex: 'change_percent', render: (v: string | null) => v == null ? '—' : `${v}%` },
        { title: '本月已锁实发', dataIndex: 'actual_net', render: display },
        { title: '正式减预估', dataIndex: 'variance', render: display },
        ...Object.keys(data.groups[0]?.extras ?? {}).map(key => ({ key, title: extraLabels[key] ?? key, render: (_: unknown, row: FundingGroup) => display(row.extras[key]) })),
      ]} />
  </>;
}

type WorkspaceProps = { month: string; onMonth: (month: string) => void; canView: boolean; canGenerate: boolean; canExport: boolean; canAttach: boolean; onDenied: OnPayrollDenied };
function Workspace({ month, onMonth, canView, canGenerate, canExport, canAttach, onDenied }: WorkspaceProps) {
  const list = usePayrollRead(useCallback((signal: AbortSignal) => canView ? fundingApi.list(month, signal) : Promise.resolve({ items: [], notices: [] }), [month, canView]), onDenied);
  const action = usePayrollAction(onDenied);
  const [selected, setSelected] = useState<number>();
  const [feedback, setFeedback] = useState('');
  const version = list.data?.items.find(item => item.id === selected) ?? list.data?.items[0];
  const downloaded = (file: FundingWorkbook) => {
    saveWorkbook(file);
    setFeedback(`已导出 ${file.filename} · 审计 #${file.audit_id}${file.digest ? ` · 飞书终审关联摘要 ${file.digest}` : ''}`);
    list.reload();
  };
  return <ScrollableListPage title="薪资备资与审批核对" filters={<Space wrap>
    <DatePicker aria-label="工资归属月" picker="month" allowClear={false} value={dayjs(`${month}-01`)} onChange={v => v && onMonth(v.format('YYYY-MM'))} />
    {canView && <Select aria-label="备资版本" style={{ minWidth: 236 }} placeholder="暂无备资快照" value={version?.id} onChange={id => setSelected(id)} options={list.data?.items.map(item => ({ value: item.id, label: `V${item.version} · ${formatDateTime(item.created_at)}` }))} />}
    {canGenerate && <Button type="primary" disabled={action.pending} onClick={() => void action.run(key => fundingApi.generate(month, key), out => { setSelected(out.id); setFeedback(`备资快照 V${out.version} 已生成`); list.reload(); })}>生成新快照</Button>}
    {canExport && <Button disabled={!version || action.pending} onClick={() => version && void action.run(() => fundingApi.export(version.id), downloaded)}>导出备资 XLSX</Button>}
    {canAttach && <Button disabled={action.pending} onClick={() => void action.run(() => fundingApi.approval(month), downloaded)}>导出飞书审批附件</Button>}
    {canView && <Button onClick={list.reload}>刷新</Button>}
  </Space>}>
    <Space orientation="vertical" style={{ width: '100%' }}>
      <Alert type="info" showIcon title="每月 8–9 日可生成上月工资的备资预估，不需要等待出勤封口。" description="空白不等于零；缺数时仅展示已知小计。飞书附件来自当前固化试算，不是银行代发文件。" />
      {action.error && <Alert type="error" showIcon title={action.error.message} />}
      {feedback && <Alert type="success" showIcon title={feedback} />}
      {list.data?.notices.map(n => <Alert key={n.id} type="info" title={n.kind === 'ESTIMATE' ? (version ? '本月备资已生成，可根据新增事实重算。' : '本月备资预估已可生成。') : '待回填飞书终审单号并锁账。'} action={n.state === 'FAILED' ? <Button size="small" disabled={action.pending} onClick={() => void action.run(() => fundingApi.retry(n.id), () => { setFeedback('已申请补发原提醒'); list.reload(); })}>补发本人提醒</Button> : undefined} />)}
      {canView && (list.error || !list.data ? <ResourceState error={list.error} reload={list.reload} /> : version ? <Groups key={version.id} id={version.id} onDenied={onDenied} /> : <Typography.Paragraph>该归属月尚无备资快照。</Typography.Paragraph>)}
    </Space>
  </ScrollableListPage>;
}

export default function FundingPage({ capabilities }: { capabilities: Capabilities }) {
  const [month, setMonth] = useState(() => dayjs(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())).subtract(1, 'month').format('YYYY-MM'));
  const [denied, setDenied] = useState<Error>();
  const [revision, setRevision] = useState(0);
  const [canView, canGenerate, canExport, canAttach] = ['view_funding_estimates', 'generate_funding_estimates', 'export_funding_estimates', 'export_salary_approval_attachment'].map(code => canOperate(capabilities, `payroll.${code}`));
  useEffect(() => {
    const refresh = () => setRevision(v => v + 1);
    const expire = () => setDenied(new ApiError(401, undefined));
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
    window.addEventListener(AUTH_EXPIRED_EVENT, expire);
    return () => { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refresh); window.removeEventListener(AUTH_EXPIRED_EVENT, expire); };
  }, []);
  if (!canView && !canGenerate && !canAttach) return <PageState state="forbidden" />;
  if (denied) return <ResourceState error={denied} reload={() => setDenied(undefined)} />;
  return <Workspace key={`${month}/${revision}/${canView}/${canGenerate}/${canExport}/${canAttach}`} {...{ month, onMonth: setMonth, canView, canGenerate, canExport, canAttach, onDenied: setDenied }} />;
}
