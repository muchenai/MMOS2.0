import { useCallback, useEffect, useState } from 'react';
import { PageState, ScrollableListPage } from '@mmos/ui';
import { Alert, Button, Collapse, DatePicker, Empty, Select, Space, Table, Tooltip, Typography } from 'antd';
import dayjs from 'dayjs';
import { AUTH_EXPIRED_EVENT } from '../../../shared/api/client';
import { formatDateTime } from '../../../shared/presentation/dateTime';
import { ApiError, type Capabilities } from '../../projects/api';
import { canOperate, PERMISSIONS_CHANGED_EVENT } from '../../projects/permissions';
import { ResourceState } from '../../projects/ResourceState';
import { usePayrollAction, usePayrollRead, type OnPayrollDenied } from '../monthlyTrialRequests';
import { salaryIssueLabel, trialColumns } from '../monthlyTrialColumns';
import { formatPayrollMoney } from '../presentation';
import { fundingApi, saveWorkbook, type FundingGroup, type FundingWorkbook } from './fundingApi';

const extraLabels: Record<string, string> = { employer_social: '单位社保', employer_fund: '单位公积金', income_tax: '个税', employer_liability: '雇主责任险' };
const displayMoney = (v: string | null | undefined) => formatPayrollMoney(v);
const displayGroupName = (name: string) => (name === '主体待核' ? '发薪主体待核对' : name);
function groupId(row: FundingGroup) { return `${row.scope}:${row.entity_id ?? 'unassigned'}`; }

function fundingLabel(label: string) {
  return salaryIssueLabel(label)
    .replace('当期未封口融合', '本月考勤数据（待锁定）')
    .replace('当期未锁定融合', '本月考勤数据（待锁定）')
    .replace('封口考勤缺行', '已锁定考勤缺少该员工记录')
    .replace('考勤锁定考勤缺行', '已锁定考勤缺少该员工记录')
    .replace('封口考勤', '本月已锁定考勤')
    .replace('考勤锁定考勤', '本月已锁定考勤')
    .replace('上月已对账实缴基线', '参考上月已核实实缴金额')
    .replace('上月已确认实缴基线', '参考上月已确认实缴金额')
    .replace('上月已确认月账基线', '参考上月已确认月度账单')
    .replace('非五险参保人群置零', '未参保五险人员按 0 元计')
    .replace('非公积金缴存人群置零', '未缴存公积金人员按 0 元计')
    .replace('在缴参保档案基数估算', '按在缴公积金档案基数估算')
    .replace('在保人数×核定月保费估算', '按在保人数与核定月保费估算')
    .replace('本主体无在保线下实习生置零', '本主体无在保线下实习生按 0 元计')
    .replace('一期已就绪奖励台账', '已确认的奖励记录')
    .replace('上月同人锁账', '该员工上月归档工资')
    .replace('无当期确认及上月同人基线', '本月未确认，且无该员工上月数据可参考')
    .replace('封口计薪核准件', '已确认的计薪记录')
    .replace('考勤锁定计薪核准件', '已确认的计薪记录')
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
  const componentEntries = Object.entries(row.components);
  const sourceEntries = Object.entries(row.sources);
  const pendingEntries = Object.entries(row.pending);
  const extraEntries = Object.entries(row.extras);

  return (
    <div className="mmos-expanded-row" style={{ width: '100%', maxWidth: '100%' }}>
      <Space orientation="vertical" size="small" style={{ width: '100%', maxWidth: '100%' }}>
        <Typography.Text style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
          已算出应发小计：<strong>{displayMoney(row.known_gross)}</strong>；已算出代扣小计：<strong>{displayMoney(row.known_withheld)}</strong>；已算出实发小计：<strong>{displayMoney(row.known_net)}</strong>。
          <Typography.Text type="secondary">（小计仅包含已有数据，不代表全员最终金额）</Typography.Text>
        </Typography.Text>

        <Collapse
          size="small"
          defaultActiveKey={['pending', 'sources']}
          items={[
            {
              key: 'pending',
              label: `待补项明细（${pendingEntries.length} 项）`,
              children: pendingEntries.length > 0 ? (
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {pendingEntries.map(([label, n]) => (
                    <li key={label} style={{ overflowWrap: 'anywhere', whiteSpace: 'normal' }}>
                      {fundingLabel(label)}（{n}）
                    </li>
                  ))}
                </ul>
              ) : (
                <Typography.Text type="secondary">未发现缺项</Typography.Text>
              ),
            },
            {
              key: 'sources',
              label: `数据来源说明（${sourceEntries.length} 类）`,
              children: sourceEntries.length > 0 ? (
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {sourceEntries.map(([label, n]) => (
                    <li key={label} style={{ overflowWrap: 'anywhere', whiteSpace: 'normal' }}>
                      {fundingLabel(label)}：{n} 人
                    </li>
                  ))}
                </ul>
              ) : (
                <Typography.Text type="secondary">暂无</Typography.Text>
              ),
            },
            {
              key: 'components',
              label: `已算出项目明细（${componentEntries.length} 项）`,
              children: componentEntries.length > 0 ? (
                <ul style={{ margin: 0, paddingLeft: 18, columns: componentEntries.length > 6 ? 2 : 1 }}>
                  {componentEntries.map(([key, value]) => (
                    <li key={key} style={{ overflowWrap: 'anywhere', whiteSpace: 'normal' }}>
                      {trialColumns[key] ?? key}：{formatPayrollMoney(value)} 元
                    </li>
                  ))}
                </ul>
              ) : (
                <Typography.Text type="secondary">暂无</Typography.Text>
              ),
            },
            ...(extraEntries.length > 0 ? [{
              key: 'extras',
              label: '其他备资项目',
              children: (
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {'employer_social' in row.extras && 'employer_fund' in row.extras && (
                    <li>单位五险一金合计：{combined ? `${formatPayrollMoney(combined)} 元` : '待补'}</li>
                  )}
                  {extraEntries.map(([key, value]) => (
                    <li key={key}>
                      {extraLabels[key] ?? key}：{value != null ? `${formatPayrollMoney(value)} 元` : '待补'}
                    </li>
                  ))}
                </ul>
              ),
            }] : []),
          ]}
        />
      </Space>
    </div>
  );
}

function Groups({ id, onDenied }: { id: number; onDenied: OnPayrollDenied }) {
  const view = usePayrollRead(useCallback((signal: AbortSignal) => fundingApi.detail(id, signal), [id]), onDenied);
  if (!view.data || view.error) return <ResourceState error={view.error} reload={view.reload} />;
  const data = view.data;
  const extraKeys = Object.keys(data.groups[0]?.extras ?? {});
  const totalWidth = 1480 + extraKeys.length * 130;
  return <>
    <Typography.Text type="secondary" style={{ display: 'block', paddingInline: 2 }}>
      备资版本 V{data.version} · 上月对比版本：{data.previous_version ? `V${data.previous_version}` : '暂无'} · 本月正式版：{data.locked_version ? `V${data.locked_version}` : '尚未归档'}（单位：元）
    </Typography.Text>
    <Table<FundingGroup> size="small" rowKey={groupId} dataSource={data.groups} pagination={false} scroll={{ x: totalWidth }}
      expandable={{ expandedRowRender: row => <Breakdown row={row} /> }} columns={[
        { title: '范围', dataIndex: 'name', width: 160, render: (v: string) => displayGroupName(v) },
        { title: '数据齐全人数 / 总人数', width: 148, align: 'right', render: (_, row) => `${row.ready_people} / ${row.people}` },
        { title: '预估应发', dataIndex: 'gross', width: 120, align: 'right', render: displayMoney },
        { title: '预估代扣', dataIndex: 'withheld', width: 120, align: 'right', render: displayMoney },
        { title: '预估实发', dataIndex: 'net', width: 120, align: 'right', render: displayMoney },
        { title: '已算出实发小计', dataIndex: 'known_net', width: 132, align: 'right', render: displayMoney },
        { title: '上月实发金额', dataIndex: 'prior_net', width: 124, align: 'right', render: displayMoney },
        { title: '较上月增减金额', dataIndex: 'change', width: 132, align: 'right', render: displayMoney },
        { title: '较上月增减比例', dataIndex: 'change_percent', width: 132, align: 'right', render: (v: string | null) => v == null ? '—' : `${formatPayrollMoney(v)}%` },
        { title: '本月正式实发', dataIndex: 'actual_net', width: 124, align: 'right', render: displayMoney },
        { title: '正式与预估差额', dataIndex: 'variance', width: 132, align: 'right', render: displayMoney },
        ...extraKeys.map(key => ({
          key,
          title: extraLabels[key] ?? key,
          width: 126,
          align: 'right' as const,
          render: (_: unknown, row: FundingGroup) => displayMoney(row.extras[key]),
        })),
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
  const noRecord = canView && !version;
  const downloaded = (file: FundingWorkbook) => {
    saveWorkbook(file);
    setFeedback(`已导出 ${file.filename} · 记录号 #${file.audit_id}${file.digest ? ` · 审批核对码 ${file.digest}` : ''}`);
    list.reload();
  };
  return <ScrollableListPage title="发薪备资预估" filters={
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, width: '100%' }}>
      <Space wrap align="center">
        <DatePicker aria-label="工资归属月" picker="month" allowClear={false} value={dayjs(`${month}-01`)} onChange={v => v && onMonth(v.format('YYYY-MM'))} />
        {canView && <Select aria-label="备资版本" style={{ minWidth: 236 }} placeholder="暂无备资记录" value={version?.id} onChange={id => setSelected(id)} options={list.data?.items.map(item => ({ value: item.id, label: `V${item.version} · ${formatDateTime(item.created_at)}` }))} />}
      </Space>
      <Space wrap align="center">
        {canGenerate && <Button type="primary" disabled={action.pending} onClick={() => void action.run(key => fundingApi.generate(month, key), out => { setSelected(out.id); setFeedback(`备资预估 V${out.version} 已生成`); list.reload(); })}>生成备资预估</Button>}
        {canExport && (
          <Tooltip title={!version ? '本月暂无备资记录，请先生成备资预估' : ''}>
            <span><Button disabled={!version || action.pending} onClick={() => version && void action.run(() => fundingApi.export(version.id), downloaded)}>导出备资表（Excel）</Button></span>
          </Tooltip>
        )}
        {canAttach && (
          <Tooltip title={noRecord ? '本月暂无备资记录，请先生成备资预估或完成算薪核对' : ''}>
            <span><Button disabled={noRecord || action.pending} onClick={() => void action.run(() => fundingApi.approval(month), downloaded)}>导出审批用工资表</Button></span>
          </Tooltip>
        )}
        {canView && <Button onClick={list.reload}>刷新</Button>}
      </Space>
    </div>
  }>
    <div className="erp-scroll-list-scroll-body">
      <Alert type="info" showIcon title="每月 8–9 日可测算上月发薪所需资金，无需等待考勤确认完成。" description="横线（—）表示数据待补，不代表 0。数据不全时只显示已算出的小计。审批用工资表仅供审批，不能用于银行打款。" />
      {action.error && <Alert type="error" showIcon title={action.error.message} />}
      {feedback && <Alert type="success" showIcon title={feedback} />}
      {list.data?.notices.map(n => <Alert key={n.id} type="info" title={n.kind === 'ESTIMATE' ? (version ? '本月备资预估已生成，数据更新后可重新测算。' : '可以生成本月备资预估了。') : '待关联飞书薪资审批单以完成归档。'} action={n.state === 'FAILED' ? <Button size="small" disabled={action.pending} onClick={() => void action.run(() => fundingApi.retry(n.id), () => { setFeedback('已申请重发提醒'); list.reload(); })}>重发提醒</Button> : undefined} />)}
      {canView && (
        list.error || !list.data ? (
          <ResourceState error={list.error} reload={list.reload} />
        ) : version ? (
          <Groups key={version.id} id={version.id} onDenied={onDenied} />
        ) : (
          <div style={{ paddingBlock: 48, textAlign: 'center' }}>
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本月暂无备资记录，可点击上方「生成备资预估」开始测算" />
          </div>
        )
      )}
    </div>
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
