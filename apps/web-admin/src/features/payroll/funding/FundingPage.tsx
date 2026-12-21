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
import { salaryIssueLabel, trialColumns } from '../monthlyTrialColumns';
import { fundingApi, saveWorkbook, type FundingGroup, type FundingWorkbook } from './fundingApi';

const extraLabels: Record<string, string> = { employer_social: '单位社保', employer_fund: '单位公积金', income_tax: '个税', employer_liability: '雇主责任险' };
const display = (v: string | null | undefined) => v ?? '—';
function groupId(row: FundingGroup) { return `${row.scope}:${row.entity_id ?? 'unassigned'}`; }

function fundingLabel(label: string) {
  return salaryIssueLabel(label)
    .replace('一期已就绪奖励台账', '已确认的奖励记录')
    .replace('上月同人锁账', '该员工上月归档工资')
    .replace('无当期确认及上月同人基线', '本月未确认，且无该员工上月数据可参考')
    .replace('封口计薪核准件', '已确认的计薪记录')
    .replace('附带项：', '其他备资项目：')
    .replace('月中切点', '月中变更日期');
}

function combinedSocialAndFund(extras: Record<string, string | null | undefined>): string | null {
  if (!('employer_social' in extras) || !('employer_fund' in extras)) return null;
  const soc = extras.employer_social;
  const fund = extras.employer_fund;
  if (soc == null || fund == null) return null;
  const sum = Number(soc) + Number(fund);
  return Number.isFinite(sum) ? sum.toFixed(2) : null;
}

function Breakdown({ row }: { row: FundingGroup }) {
  const combined = combinedSocialAndFund(row.extras);
  return <Space orientation="vertical">
    <span>已算出应发小计：{display(row.known_gross)}；已算出代扣小计：{display(row.known_withheld)}；已算出实发小计：{display(row.known_net)}。小计只包含已有数据，不代表全员最终金额。</span>
    <span>已算出项目明细：{Object.entries(row.components).map(([key, value]) => `${trialColumns[key] ?? key} ${value}`).join('；') || '暂无'}</span>
    <span>数据来源：{Object.entries(row.sources).map(([label, n]) => `${fundingLabel(label)} ${n} 人`).join('；') || '暂无'}</span>
    <span>待补：{Object.entries(row.pending).map(([label, n]) => `${fundingLabel(label)}（${n}）`).join('；') || '未发现缺项'}</span>
    {Object.keys(row.extras).length > 0 && <span>其他备资项目：{[...('employer_social' in row.extras && 'employer_fund' in row.extras ? [`单位五险一金合计：${combined ?? '待补'}`] : []), ...Object.entries(row.extras).map(([key, value]) => `${extraLabels[key] ?? key}：${value ?? '待补'}`)].join('；')}</span>}
  </Space>;
}

function Groups({ id, onDenied }: { id: number; onDenied: OnPayrollDenied }) {
  const view = usePayrollRead(useCallback((signal: AbortSignal) => fundingApi.detail(id, signal), [id]), onDenied);
  if (!view.data || view.error) return <ResourceState error={view.error} reload={view.reload} />;
  const data = view.data;
  return <>
    <Typography.Paragraph>备资版本 V{data.version} · 上月对比版本：{data.previous_version ? `V${data.previous_version}` : '暂无'} · 本月正式版：{data.locked_version ? `V${data.locked_version}` : '尚未归档'}（单位：元）</Typography.Paragraph>
    <Table<FundingGroup> size="small" rowKey={groupId} dataSource={data.groups} pagination={false} scroll={{ x: 1200 }}
      expandable={{ expandedRowRender: row => <Breakdown row={row} /> }} columns={[
        { title: '范围', dataIndex: 'name' },
        { title: '数据齐全人数 / 总人数', render: (_, row) => `${row.ready_people} / ${row.people}` },
        { title: '预估应发', dataIndex: 'gross', render: display },
        { title: '预估代扣', dataIndex: 'withheld', render: display },
        { title: '预估实发', dataIndex: 'net', render: display },
        { title: '已算出实发小计', dataIndex: 'known_net', render: display },
        { title: '上月实发金额', dataIndex: 'prior_net', render: display },
        { title: '较上月增减金额', dataIndex: 'change', render: display },
        { title: '较上月增减比例', dataIndex: 'change_percent', render: (v: string | null) => v == null ? '—' : `${v}%` },
        { title: '本月正式实发', dataIndex: 'actual_net', render: display },
        { title: '正式与预估差额', dataIndex: 'variance', render: display },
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
    setFeedback(`已导出 ${file.filename} · 记录号 #${file.audit_id}${file.digest ? ` · 审批核对码 ${file.digest}` : ''}`);
    list.reload();
  };
  return <ScrollableListPage title="发薪备资与审批表" filters={<Space wrap>
    <DatePicker aria-label="工资归属月" picker="month" allowClear={false} value={dayjs(`${month}-01`)} onChange={v => v && onMonth(v.format('YYYY-MM'))} />
    {canView && <Select aria-label="备资版本" style={{ minWidth: 236 }} placeholder="暂无备资记录" value={version?.id} onChange={id => setSelected(id)} options={list.data?.items.map(item => ({ value: item.id, label: `V${item.version} · ${formatDateTime(item.created_at)}` }))} />}
    {canGenerate && <Button type="primary" disabled={action.pending} onClick={() => void action.run(key => fundingApi.generate(month, key), out => { setSelected(out.id); setFeedback(`备资预估 V${out.version} 已生成`); list.reload(); })}>生成备资预估</Button>}
    {canExport && <Button disabled={!version || action.pending} onClick={() => version && void action.run(() => fundingApi.export(version.id), downloaded)}>导出备资表（Excel）</Button>}
    {canAttach && <Button disabled={action.pending} onClick={() => void action.run(() => fundingApi.approval(month), downloaded)}>导出审批用工资表</Button>}
    {canView && <Button onClick={list.reload}>刷新</Button>}
  </Space>}>
    <Space orientation="vertical" style={{ width: '100%' }}>
      <Alert type="info" showIcon title="每月 8–9 日可测算上月发薪所需资金，无需等待考勤封口。" description="空白表示数据待补，不代表 0。数据不全时只显示已算出的小计。审批用工资表仅供审批，不能用于银行打款。" />
      {action.error && <Alert type="error" showIcon title={action.error.message} />}
      {feedback && <Alert type="success" showIcon title={feedback} />}
      {list.data?.notices.map(n => <Alert key={n.id} type="info" title={n.kind === 'ESTIMATE' ? (version ? '本月备资预估已生成，数据更新后可重新测算。' : '可以生成本月备资预估了。') : '待关联飞书薪资审批单以完成归档。'} action={n.state === 'FAILED' ? <Button size="small" disabled={action.pending} onClick={() => void action.run(() => fundingApi.retry(n.id), () => { setFeedback('已申请重发提醒'); list.reload(); })}>重发提醒</Button> : undefined} />)}
      {canView && (list.error || !list.data ? <ResourceState error={list.error} reload={list.reload} /> : version ? <Groups key={version.id} id={version.id} onDenied={onDenied} /> : <Typography.Paragraph>本月暂无备资记录</Typography.Paragraph>)}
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
