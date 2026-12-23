import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, DatePicker, Descriptions, Drawer, Empty, Modal, Select, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { ScrollableListPage } from '@mmos/ui';
import type { components } from '@mmos/api-client';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { erpApi } from '../../../shared/api/client';
import { ApiError, result, type Capabilities } from '../../projects/api';
import { COMMISSION_ROLE_LABELS as roles, formatPayrollMoney, formatPayrollPercent } from '../presentation';
import CommissionEditor from './CommissionEditor';

type S = components['schemas'];
type LineRow = S['CommissionBatchOut']['lines'][number] & {
  source_label?: string;
  line_label?: string;
  subject_label?: string;
  source_labels?: string[];
};
type LossRow = S['CommissionBatchOut']['losses'][number] & { basis_label?: string };
type ResultRow = S['CommissionBatchOut']['results'][number] & { basis_labels?: string[] };
type AllocationRow = S['CommissionBatchOut']['allocations'][number] & { source_label?: string; line_label?: string };
type Batch = Omit<S['CommissionBatchOut'], 'lines' | 'losses' | 'results' | 'allocations'> & {
  lines: LineRow[];
  losses: LossRow[];
  results: ResultRow[];
  allocations: AllocationRow[];
  issue_labels?: string[];
};
type Inputs = S['CommissionInputs'];

const root = '/api/v1/payroll/commissions/{month}' as const;
const costs: Record<string, string> = {
  employee_theory: '员工理论成本',
  part_time: '兼职实际支出',
  overage: '超量提成',
  subsidy: '项目补贴',
  performance: '项目专项绩效',
  other: '其他支出',
};
const tabs = [
  { key: 'parents', label: '主项目汇总' },
  { key: 'lines', label: '单项目与开票明细' },
  { key: 'people', label: '个人提成与绩效' },
  { key: 'losses', label: 'PM 亏损台账' },
  { key: 'allocations', label: '角色分配明细' },
];
const money = (v: string | null | undefined, empty = '待核实') => formatPayrollMoney(v, empty);
const pct = (v: string | number | null | undefined, empty = '待核实') => formatPayrollPercent(v, empty);
const errorText = (e: unknown) => (e instanceof Error ? e.message : '请求失败，请刷新核对状态');

function formatPeriod(start: string | null | undefined, end: string | null | undefined) {
  if (!start && !end) return '—';
  return `${start || '—'} 至 ${end || '—'}`;
}

function formatPerson(name: string | undefined, empNo: string | undefined) {
  if (name && empNo) return `${name} · ${empNo}`;
  return name || empNo || '—';
}

function humanizeToken(raw: string) {
  return raw
    .replace(/^invoice:\d+(?::v(\d+))?$/, (_, v) => (v ? `已开发票记录（第 ${v} 版）` : '已开发票记录'))
    .replace(/^allocation:\d+$/, '开票分摊明细')
    .replace(/^acceptance:\d+(?::v(\d+))?$/, (_, v) => (v ? `验收批次（第 ${v} 版）` : '验收批次'))
    .replace(/^trial:\d+(?::v(\d+))?$/, (_, v) => (v ? `失败试标（第 ${v} 版）` : '失败试标'))
    .replace(/^billing-request:\d+:pm:\d+$/, '开票申请单')
    .replace(/^weekly:\d+:v(\d+):calc\d+:.*$/, '经营周报（第 $1 版）')
    .replace(/^part-time:\d+:g\d+:.*$/, '兼职项目付款审批记录')
    .replace(/^role:\d+:([A-Z]+):\d+$/, (_, role: string) => `项目角色指派（${roles[role] || role}）`)
    .replace(/^project-pm:\d+:([^/]+)\/([^:]+):[^:]+:v\d+$/, '项目经理负责时段（$1 至 $2）')
    .replace(/^cost:[^:]*:(.+):[a-f0-9]{64}$/, '核定成本表（$1）')
    .replace(/^(phase1-)?loss:\d+:(\d{4}-\d{2})$/, (_, p1, m) => `结转自 ${m} ${p1 ? '历史一期' : ''}亏损台账`)
    .replace(/^payroll-profile-version:\d+$/, '薪资档案保底政策');
}

function formatAllocationBasis(basis: string) {
  return basis.replace(/个人归属利润 (-?\d+(?:\.\d+)?)/g, (_, num: string) => `个人归属利润 ${formatPayrollMoney(num, num)}`);
}

// 统一转译待处理异常并合并同项目/同类型的重复条目，避免暴露内部前缀与编号。
function commissionIssueLabel(issue: string) {
  return issue
    .replace(/^(?:allocation|trial):\d+（([^）]+)）：/, '$1：')
    .replace(/^(?:allocation|trial):\d+：/, '')
    .replace(/\b(?:acceptance|trial):\d+\b/g, token => humanizeToken(token))
    .replace(/缺少核定成本：([a-z_、]+)$/, (_, keys: string) =>
      '缺少核定成本：' + keys.split('、').map(key => costs[key] ?? key).join('、'))
    .replace('缺少 AH 项目、保底或明确无提成的依据', '请补充项目提成、保底或无提成的依据')
    .replace('AH/AI', '项目提成或职能绩效')
    .replace('月薪供数精度或金额范围', '月薪允许的小数位数或金额范围')
    .replace('一期应急绩效发布件', '手工导入的应急绩效记录')
    .replace('核定工资事实', '已核对的工资记录')
    .replace('可发布的缺列', '可补充的工资项目')
    .replace(/封口/g, '锁定');
}

function aggregateIssues(rawIssues: string[]): { text: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const item of rawIssues) {
    const label = commissionIssueLabel(item);
    counts.set(label, (counts.get(label) || 0) + 1);
  }
  return Array.from(counts.entries()).map(([text, count]) => ({ text, count }));
}

const projectCols: ColumnsType<Batch['projects'][number]> = [
  { title: '单项目', dataIndex: 'name', width: 320 },
  { title: '不含税收入', dataIndex: 'income', width: 180, align: 'right', render: v => money(v) },
  { title: '税后利润', dataIndex: 'profit', width: 180, align: 'right', render: v => money(v) },
  { title: '利润率', dataIndex: 'margin', width: 140, align: 'right', render: v => pct(v) },
];

const lineCols: ColumnsType<LineRow> = [
  { title: '单项目', dataIndex: 'project_name', width: 220 },
  {
    title: '开票 / 分摊来源',
    key: 'line',
    width: 280,
    render: (_, r) => {
      const src = r.source_label || humanizeToken(r.source);
      const ln = r.line_label || humanizeToken(r.line);
      return src === ln ? src : `${src} · ${ln}`;
    },
  },
  { title: '归属日', dataIndex: 'day', width: 120 },
  { title: '票面分摊', dataIndex: 'face', width: 130, align: 'right', render: v => money(v, '0.00') },
  { title: '不含税收入', dataIndex: 'income', width: 140, align: 'right', render: v => money(v) },
  { title: '税后利润', dataIndex: 'profit', width: 140, align: 'right', render: v => money(v) },
];

function Workbench({ capabilities, month, changeMonth }: { capabilities: Capabilities; month: string; changeMonth: (s: string) => void }) {
  const allowed = (op: string) => capabilities.operations?.[`payroll.${op}_profit_commissions`] === true;
  const [tab, setTab] = useState('parents');
  const [batch, setBatch] = useState<Batch | null>(null);
  const [current, setCurrent] = useState(0);
  const [version, setVersion] = useState<number | null>(null);
  const [busy, setBusy] = useState('read');
  const [pageError, setPageError] = useState('');
  const [drawerError, setDrawerError] = useState('');
  const [editor, setEditor] = useState(false);
  const [confirmation, setConfirmation] = useState(false);
  const [issuesExpanded, setIssuesExpanded] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const key = useRef<{ fingerprint: string; uuid: string } | null>(null);
  const writeKey = (fingerprint: string) => {
    if (key.current?.fingerprint !== fingerprint) key.current = { fingerprint, uuid: createUuid() };
    return key.current.uuid;
  };
  const loadVersion = (selected: number | null) => {
    setBusy('read');
    setPageError('');
    setBatch(null);
    setVersion(selected);
    setIssuesExpanded(false);
    setRefresh(n => n + 1);
  };
  useEffect(() => {
    const ctrl = new AbortController();
    result(erpApi.GET(root, { params: { path: { month }, query: version ? { version } : {} }, signal: ctrl.signal }))
      .then(data => {
        if (!ctrl.signal.aborted) {
          setBatch(data as Batch);
          if (!version) setCurrent(data.version);
        }
      })
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setPageError(errorText(e));
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setBusy('');
      });
    return () => ctrl.abort();
  }, [month, refresh, version]);

  async function act(action: 'trial' | 'confirm' | 'export', inputs?: Inputs) {
    if (!batch || busy) return;
    if (action === 'trial') {
      setDrawerError('');
    } else {
      setPageError('');
    }
    setBusy(action);
    try {
      const path = { month };
      if (action === 'export') {
        const file = await result(erpApi.GET('/api/v1/payroll/commissions/{month}/export', { params: { path } }));
        const url = URL.createObjectURL(new Blob([file.csv_content], { type: 'text/csv;charset=utf-8' }));
        const a = document.createElement('a');
        a.href = url;
        a.download = file.filename;
        a.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      } else {
        const purpose = batch.project_version != null ? 'PERFORMANCE_COMPLETION' : 'PROJECT';
        const body = {
          expected_version: batch.version,
          purpose,
          idempotency_key: writeKey(JSON.stringify([action, purpose, month, batch.version, inputs])),
        } as const;
        const next =
          action === 'trial'
            ? await result(erpApi.POST('/api/v1/payroll/commissions/{month}/trial', { params: { path }, body: { ...body, inputs } }))
            : await result(erpApi.POST('/api/v1/payroll/commissions/{month}/confirm', { params: { path }, body }));
        setBatch(next as Batch);
        setCurrent(next.version);
        setEditor(false);
        setDrawerError('');
        setConfirmation(false);
        key.current = null;
      }
    } catch (e) {
      const msg = errorText(e);
      if (action === 'trial') {
        setDrawerError(msg);
      } else {
        setPageError(msg);
      }
      setConfirmation(false);
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
        setBatch(null);
        setEditor(false);
        setPageError(msg);
      }
    } finally {
      setBusy('');
    }
  }

  const mergedIssues = useMemo(() => {
    const source = batch?.issue_labels?.length ? batch.issue_labels : batch?.issues ?? [];
    return aggregateIssues(source);
  }, [batch]);

  const completion = batch?.project_version != null;
  const editable = !!batch && version === null;
  const awaitingConfirmation = editable && batch.status !== 'CONFIRMED';
  const visibleIssues = issuesExpanded ? mergedIssues : mergedIssues.slice(0, 5);

  return (
    <ScrollableListPage
      title="项目利润提成"
      tabs={tabs}
      activeKey={tab}
      onTabChange={setTab}
      actions={
        <Space wrap>
          {editable && allowed('manage') && (
            <Button
              onClick={() => {
                setDrawerError('');
                setEditor(true);
              }}
              disabled={!!busy}
            >
              {completion ? '补充职能绩效' : '录入数据并试算'}
            </Button>
          )}
          {awaitingConfirmation && allowed('confirm') && (
            <Button type="primary" onClick={() => setConfirmation(true)} disabled={!!busy || !batch?.can_confirm}>
              {completion ? '确认发布补充' : '确认入账'}
            </Button>
          )}
          {completion && allowed('export') && (
            <Button onClick={() => void act('export')} disabled={!!busy}>
              导出提成表（CSV）
            </Button>
          )}
        </Space>
      }
      filters={
        <Space wrap align="center">
          <Space size={6} align="center">
            <span>工资归属月</span>
            <DatePicker
              aria-label="工资归属月"
              picker="month"
              allowClear={false}
              disabled={!!busy}
              value={dayjs(month)}
              onChange={v => v && changeMonth(v.format('YYYY-MM'))}
            />
          </Space>
          <Select
            aria-label="试算版本"
            value={version || 0}
            style={{ width: 148 }}
            disabled={!!busy}
            onChange={v => loadVersion(v || null)}
            options={[
              { value: 0, label: '最新版本' },
              ...Array.from({ length: current }, (_, i) => ({ value: current - i, label: `查看 V${current - i}` })),
            ]}
          />
          <Button disabled={!!busy} onClick={() => loadVersion(version)}>
            刷新
          </Button>
          {batch && (
            <>
              <Tag>
                {completion && batch.version !== batch.project_version
                  ? batch.status === 'CONFIRMED'
                    ? '补充已发布'
                    : '补充待确认'
                  : ({ PENDING: '待试算', REVIEW: '试算核对中', CONFIRMED: '已确认入账' })[batch.status]}{' '}
                · V{batch.version}
              </Tag>
              <Typography.Text type="secondary">
                开票：{batch.period_start}（含）至 {batch.period_end_exclusive}（不含）
              </Typography.Text>
            </>
          )}
        </Space>
      }
    >
      <div className="erp-scroll-list-scroll-body">
        {pageError && <Alert type="error" showIcon title={pageError} />}
        {completion && (
          <Alert
            type="info"
            showIcon
            title={`项目提成已在 V${batch?.project_version} 确认入账，补充绩效不会重复计算提成`}
            description="请对照本月算薪名单，补录缺少的项目提成或职能绩效。原表中没有的员工可按姓名或工号补录。空白不代表 0。"
          />
        )}
        {!!mergedIssues.length && (
          <Alert
            type="warning"
            showIcon
            title={
              <Space wrap size={12}>
                <span>还有 {mergedIssues.length} 项待处理问题，暂不能确认</span>
                {mergedIssues.length > 5 && (
                  <Button
                    type="link"
                    size="small"
                    style={{ padding: 0, height: 'auto' }}
                    onClick={() => setIssuesExpanded(prev => !prev)}
                  >
                    {issuesExpanded ? '收起异常列表' : `展开查看全部 ${mergedIssues.length} 项`}
                  </Button>
                )}
              </Space>
            }
            description={
              <div style={{ maxHeight: 200, overflowY: 'auto', paddingRight: 8 }}>
                <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                  {visibleIssues.map(item => (
                    <li key={item.text}>
                      {item.text}
                      {item.count > 1 ? `（涉及 ${item.count} 条明细）` : ''}
                    </li>
                  ))}
                </ul>
                {!issuesExpanded && mergedIssues.length > 5 && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    已折叠其余 {mergedIssues.length - 5} 项，点击上方「展开查看全部」可滚动查看。
                  </Typography.Text>
                )}
              </div>
            }
          />
        )}
        {(!batch || batch.status === 'PENDING') && (
          <div style={{ padding: '48px 0' }}>
            <Empty description={busy ? '正在读取提成批次' : '暂无试算记录'} />
          </div>
        )}
        {batch && batch.status !== 'PENDING' && (
          <>
            {tab === 'parents' && (
              <Table
                rowKey="parent_id"
                dataSource={batch.parents}
                scroll={{ x: 860 }}
                columns={[
                  { title: '主项目', dataIndex: 'name', width: 320 },
                  { title: '不含税收入', dataIndex: 'income', width: 180, align: 'right', render: v => money(v) },
                  { title: '税后利润', dataIndex: 'profit', width: 180, align: 'right', render: v => money(v) },
                  {
                    title: '综合利润率',
                    key: 'margin',
                    width: 140,
                    align: 'right',
                    render: (_, r) => {
                      if (r.income == null || r.profit == null) return '待核实';
                      const inc = Number(r.income);
                      if (!Number.isFinite(inc) || inc === 0) return '—';
                      return pct(Number(r.profit) / inc);
                    },
                  },
                ]}
                expandable={{
                  expandedRowRender: p => (
                    <div
                      className="mmos-expanded-row"
                      style={{ background: '#f8fafc', padding: '8px 12px', borderRadius: 6, border: '1px solid #e6edf5' }}
                    >
                      <Typography.Text type="secondary" style={{ display: 'block', marginBottom: 6, fontSize: 12 }}>
                        下属单项目明细
                      </Typography.Text>
                      <Table
                        rowKey="project_id"
                        size="small"
                        pagination={false}
                        columns={projectCols}
                        dataSource={batch.projects.filter(v => v.parent_id === p.parent_id)}
                      />
                    </div>
                  ),
                }}
              />
            )}
            {tab === 'lines' && (
              <Table
                rowKey="line"
                dataSource={batch.lines}
                columns={lineCols}
                scroll={{ x: 1050 }}
                expandable={{
                  expandedRowRender: r => (
                    <div className="mmos-expanded-row">
                      <Descriptions
                        size="small"
                        bordered
                        column={{ xs: 1, sm: 2, md: 3 }}
                        items={[
                          { key: 'subject', label: '验收 / 试标依据', children: r.subject_label || humanizeToken(r.subject) },
                          { key: 'time', label: '交付期间', children: formatPeriod(r.period_start, r.period_end) },
                          {
                            key: 'tax',
                            label: '开票计税方式',
                            children:
                              ({ EXCLUSIVE: '税外加税', INCLUSIVE: '含税', NO_INVOICE: '失败试标无票' })[
                                r.tax_basis as 'INCLUSIVE' | 'EXCLUSIVE' | 'NO_INVOICE'
                              ] || '—',
                          },
                          ...Object.entries(r.costs).map(([k, v]) => ({
                            key: k,
                            label: costs[k] || k,
                            children: money(v),
                          })),
                        ]}
                      />
                      <Typography.Paragraph style={{ marginTop: 8, marginBottom: 0 }}>
                        来源依据：
                        {(r.source_labels?.length ? r.source_labels : r.sources.map(humanizeToken)).join('；') || '—'}
                      </Typography.Paragraph>
                    </div>
                  ),
                }}
              />
            )}
            {tab === 'people' && (
              <Table
                rowKey="person_id"
                dataSource={batch.results}
                scroll={{ x: 960 }}
                columns={[
                  { title: '人员', key: 'person', width: 200, render: (_, r) => formatPerson(r.name, r.employee_no) },
                  {
                    title: '各角色提成',
                    key: 'components',
                    width: 240,
                    render: (_, r) =>
                      Object.entries(r.components)
                        .map(([k, v]) => `${roles[k] || k}：${money(v, '0.00')}`)
                        .join('；') || '—',
                  },
                  { title: '折算后保底金额', dataIndex: 'guarantee', width: 140, align: 'right', render: v => money(v) },
                  {
                    title: '经理提成参考值',
                    dataIndex: 'manager_sample',
                    width: 140,
                    align: 'right',
                    render: v => (v != null ? money(v) : '不参与计算'),
                  },
                  { title: '项目提成（取较高值）', key: 'ah', width: 160, align: 'right', render: (_, r) => money(r.salary_columns.AH) },
                  { title: '职能绩效', key: 'ai', width: 130, align: 'right', render: (_, r) => money(r.salary_columns.AI) },
                ]}
                expandable={{
                  expandedRowRender: r => (
                    <div className="mmos-expanded-row">
                      <Typography.Text>
                        {(r.basis_labels?.length ? r.basis_labels : r.basis.map(humanizeToken)).join('；') || '见关联开票与角色分配'}
                      </Typography.Text>
                    </div>
                  ),
                }}
              />
            )}
            {tab === 'losses' && (
              <Table
                rowKey="person_id"
                dataSource={batch.losses}
                scroll={{ x: 1080 }}
                columns={[
                  { title: 'PM 人员', key: 'pm', width: 190, render: (_, r) => formatPerson(r.name, r.employee_no) },
                  { title: '期初亏损', dataIndex: 'opening', width: 120, align: 'right', render: v => money(v) },
                  { title: '本人利润', dataIndex: 'profit', width: 120, align: 'right', render: v => money(v, '0.00') },
                  { title: '月利润率', dataIndex: 'mpr', width: 110, align: 'right', render: v => (v != null ? pct(v) : '无收入') },
                  { title: '提成比例', dataIndex: 'rate', width: 110, align: 'right', render: v => pct(v, '0.00%') },
                  { title: '抵扣', dataIndex: 'offset', width: 120, align: 'right', render: v => money(v) },
                  { title: '期末亏损', dataIndex: 'closing', width: 120, align: 'right', render: v => money(v) },
                  { title: '本人提成', dataIndex: 'commission', width: 120, align: 'right', render: v => money(v) },
                  { title: '余额依据', key: 'basis', width: 200, render: (_, r) => r.basis_label || humanizeToken(r.basis) },
                ]}
              />
            )}
            {tab === 'allocations' && (
              <Table
                rowKey={r => `${r.line}:${r.role}:${r.person_id}`}
                dataSource={batch.allocations}
                scroll={{ x: 960 }}
                columns={[
                  { title: '开票/试标/评审', key: 'source', width: 200, render: (_, r) => r.source_label || humanizeToken(r.source) },
                  { title: '分配行', key: 'line', width: 220, render: (_, r) => r.line_label || humanizeToken(r.line) },
                  { title: '角色', dataIndex: 'role', width: 110, render: (r: string) => roles[r] || r },
                  { title: '人员', key: 'person', width: 180, render: (_, r) => formatPerson(r.name, r.employee_no) },
                  { title: '最终核定金额', dataIndex: 'amount', width: 130, align: 'right', render: v => money(v, '0.00') },
                  { title: '分配或调整依据', dataIndex: 'basis', width: 240, render: (v: string) => formatAllocationBasis(v) },
                ]}
              />
            )}
          </>
        )}
      </div>
      <Drawer
        title={completion ? '补充本月提成与绩效' : '录入提成试算数据'}
        open={editor && editable && allowed('manage')}
        onClose={() => {
          if (!busy) {
            setEditor(false);
            setDrawerError('');
          }
        }}
        size="large"
        destroyOnHidden
      >
        {drawerError && <Alert type="error" showIcon title={drawerError} style={{ marginBottom: 12 }} />}
        {batch && (
          <CommissionEditor
            initial={completion && batch.status === 'CONFIRMED' ? {} : batch.inputs}
            completion={completion}
            month={month}
            lines={batch.lines}
            busy={!!busy}
            submit={v => void act('trial', v)}
          />
        )}
      </Drawer>
      <Modal
        open={confirmation}
        title={completion ? '确认发布绩效补充？' : '确认将提成结果写入月薪？'}
        okText={completion ? '确认发布补充' : '确认入账'}
        cancelText="返回核对"
        confirmLoading={busy === 'confirm'}
        onOk={() => void act('confirm')}
        onCancel={() => !busy && setConfirmation(false)}
      >
        {month} · V{batch?.version}：
        {completion
          ? '只将本次补充的金额计入月薪，原项目提成和亏损记录保持不变。'
          : '将记录开票和人员分配情况，结转 PM 亏损，并将已核定的金额计入月薪。'}
        确认后本版本不可修改。
      </Modal>
    </ScrollableListPage>
  );
}

export default function ProfitCommissionsPage({ capabilities }: { capabilities: Capabilities | null }) {
  const [month, setMonth] = useState(() => dayjs().format('YYYY-MM'));
  if (capabilities?.operations?.['payroll.view_profit_commissions'] !== true) {
    return <Alert type="warning" title="无权查看项目利润提成" />;
  }
  return <Workbench key={month} month={month} capabilities={capabilities} changeMonth={setMonth} />;
}
