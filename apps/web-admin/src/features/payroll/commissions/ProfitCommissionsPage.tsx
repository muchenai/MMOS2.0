import { useEffect, useRef, useState } from 'react';
import { Alert, Button, DatePicker, Descriptions, Drawer, Empty, Modal, Select, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { ScrollableListPage } from '@mmos/ui';
import type { components } from '@mmos/api-client';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { erpApi } from '../../../shared/api/client';
import { ApiError, result, type Capabilities } from '../../projects/api';
import { COMMISSION_ROLE_LABELS as roles } from '../presentation';
import CommissionEditor from './CommissionEditor';

type S = components['schemas'];
type Batch = S['CommissionBatchOut'];
type Inputs = S['CommissionInputs'];
const root = '/api/v1/payroll/commissions/{month}' as const;
const costs: Record<string, string> = { employee_theory: '员工理论成本', part_time: '兼职实际支出', overage: '超量提成', subsidy: '项目补贴', performance: '项目专项绩效', other: '其他支出' };
const tabs = [{ key: 'parents', label: '主项目汇总' }, { key: 'lines', label: '单项目与开票明细' }, { key: 'people', label: '个人提成与绩效' }, { key: 'losses', label: 'PM 亏损台账' }, { key: 'allocations', label: '角色分配明细' }];
const amount = (v: string | null | undefined) => v ?? '待核实';
const errorText = (e: unknown) => e instanceof Error ? e.message : '请求失败，请刷新核对状态';
// 已保存的试算提示也可能包含旧列名或成本字段名，显示时保留原项目名称和行号。
function commissionIssueLabel(issue: string) {
  return issue
    .replace(/缺少核定成本：([a-z_、]+)$/, (_, keys: string) =>
      '缺少核定成本：' + keys.split('、').map(key => costs[key] ?? key).join('、'))
    .replace('缺少 AH 项目、保底或明确无提成的依据', '请补充项目提成、保底或无提成的依据')
    .replace('AH/AI', '项目提成或职能绩效')
    .replace('月薪供数精度或金额范围', '月薪允许的小数位数或金额范围')
    .replace('一期应急绩效发布件', '手工导入的应急绩效记录')
    .replace('核定工资事实', '已核对的工资记录')
    .replace('可发布的缺列', '可补充的工资项目');
}

const projectCols: ColumnsType<Batch['projects'][number]> = [
  { title: '单项目', key: 'name', render: (_, r) => `${r.name}（#${r.project_id}）` },
  { title: '不含税收入', dataIndex: 'income', render: amount }, { title: '税后利润', dataIndex: 'profit', render: amount }, { title: '利润率', dataIndex: 'margin', render: amount },
];
const lineCols: ColumnsType<Batch['lines'][number]> = [
  { title: '单项目', key: 'project', render: (_, r) => `${r.project_name}（#${r.project_id}）` },
  { title: '来源 / 明细行', key: 'line', render: (_, r) => `${r.source} / ${r.line}` }, { title: '归属日', dataIndex: 'day' },
  { title: '票面分摊', dataIndex: 'face' }, { title: '不含税收入', dataIndex: 'income', render: amount }, { title: '税后利润', dataIndex: 'profit', render: amount },
];

function Workbench({ capabilities, month, changeMonth }: { capabilities: Capabilities; month: string; changeMonth: (s: string) => void }) {
  const allowed = (op: string) => capabilities.operations?.[`payroll.${op}_profit_commissions`] === true;
  const [tab, setTab] = useState('parents');
  const [batch, setBatch] = useState<Batch | null>(null);
  const [current, setCurrent] = useState(0);
  const [version, setVersion] = useState<number | null>(null);
  const [busy, setBusy] = useState('read');
  const [error, setError] = useState('');
  const [editor, setEditor] = useState(false);
  const [confirmation, setConfirmation] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const key = useRef<{ fingerprint: string; uuid: string } | null>(null);
  const writeKey = (fingerprint: string) => {
    if (key.current?.fingerprint !== fingerprint) key.current = { fingerprint, uuid: createUuid() };
    return key.current.uuid;
  };
  const loadVersion = (selected: number | null) => {
    setBusy('read'); setError(''); setBatch(null); setVersion(selected); setRefresh(n => n + 1);
  };
  useEffect(() => {
    const ctrl = new AbortController();
    result(erpApi.GET(root, { params: { path: { month }, query: version ? { version } : {} }, signal: ctrl.signal }))
      .then(data => { if (!ctrl.signal.aborted) { setBatch(data); if (!version) setCurrent(data.version); } })
      .catch((e: unknown) => { if (!ctrl.signal.aborted) setError(errorText(e)); })
      .finally(() => { if (!ctrl.signal.aborted) setBusy(''); });
    return () => ctrl.abort();
  }, [month, refresh, version]);
  async function act(action: 'trial' | 'confirm' | 'export', inputs?: Inputs) {
    if (!batch || busy) return;
    setError(''); setBusy(action);
    try {
      const path = { month };
      if (action === 'export') {
        const file = await result(erpApi.GET('/api/v1/payroll/commissions/{month}/export', { params: { path } }));
        const url = URL.createObjectURL(new Blob([file.csv_content], { type: 'text/csv;charset=utf-8' }));
        const a = document.createElement('a'); a.href = url; a.download = file.filename; a.click(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      } else {
        const purpose = batch.project_version != null ? 'PERFORMANCE_COMPLETION' : 'PROJECT';
        const body = { expected_version: batch.version, purpose, idempotency_key: writeKey(JSON.stringify([action, purpose, month, batch.version, inputs])) } as const;
        const next = action === 'trial' ? await result(erpApi.POST('/api/v1/payroll/commissions/{month}/trial', { params: { path }, body: { ...body, inputs } }))
          : await result(erpApi.POST('/api/v1/payroll/commissions/{month}/confirm', { params: { path }, body }));
        setBatch(next); setCurrent(next.version); setEditor(false); setConfirmation(false); key.current = null;
      }
    } catch (e) {
      setError(errorText(e)); setConfirmation(false);
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) { setBatch(null); setEditor(false); }
    } finally { setBusy(''); }
  }
  const completion = batch?.project_version != null;
  const editable = !!batch && version === null;
  const awaitingConfirmation = editable && batch.status !== 'CONFIRMED';
  return <ScrollableListPage title="项目利润提成" tabs={tabs} activeKey={tab} onTabChange={setTab}
    actions={<Space wrap>
      {editable && allowed('manage') && <Button onClick={() => setEditor(true)} disabled={!!busy}>{completion ? '补充职能绩效' : '录入数据并试算'}</Button>}
      {awaitingConfirmation && allowed('confirm') && <Button type="primary" onClick={() => setConfirmation(true)} disabled={!!busy || !batch?.can_confirm}>{completion ? '确认发布补充' : '确认入账'}</Button>}
      {completion && allowed('export') && <Button onClick={() => void act('export')} disabled={!!busy}>导出提成表（CSV）</Button>}
    </Space>}
    filters={<Space wrap><label>工资归属月 <DatePicker picker="month" allowClear={false} disabled={!!busy} value={dayjs(month)} onChange={v => v && changeMonth(v.format('YYYY-MM'))} /></label>
      <Select aria-label="试算版本" value={version || 0} style={{ width: 148 }} disabled={!!busy} onChange={v => loadVersion(v || null)}
        options={[{ value: 0, label: '最新版本' }, ...Array.from({ length: current }, (_, i) => ({ value: current - i, label: `查看 V${current - i}` }))]} />
      <Button disabled={!!busy} onClick={() => loadVersion(version)}>刷新</Button>
      {batch && <><Tag>{completion && batch.version !== batch.project_version ? (batch.status === 'CONFIRMED' ? '补充已发布' : '补充待确认') : ({ PENDING: '待试算', REVIEW: '试算核对中', CONFIRMED: '已确认入账' })[batch.status]} · V{batch.version}</Tag>
        <Typography.Text type="secondary">开票：{batch.period_start}（含）至 {batch.period_end_exclusive}（不含）</Typography.Text></>}
    </Space>}>
    {error && <Alert type="error" showIcon title={error} />}
    {completion && <Alert type="info" showIcon title={`项目提成已在 V${batch?.project_version} 确认入账，补充绩效不会重复计算提成`} description="请对照本月算薪名单，补录缺少的项目提成或职能绩效。原表中没有的员工可按工号补录。空白不代表 0。" />}
    {!!batch?.issues.length && <Alert type="warning" showIcon title={`还有 ${batch.issues.length} 项问题待处理，暂不能确认`} description={<ul>{batch.issues.map(i => <li key={i}>{commissionIssueLabel(i)}</li>)}</ul>} />}
    {(!batch || batch.status === 'PENDING') && <Empty description={busy ? '正在读取提成批次' : '暂无试算记录'} />}
    {batch && batch.status !== 'PENDING' && <>
      {tab === 'parents' && <Table rowKey="parent_id" dataSource={batch.parents} columns={[
        { title: '主项目', dataIndex: 'name' }, { title: '不含税收入', dataIndex: 'income', render: amount }, { title: '税后利润', dataIndex: 'profit', render: amount },
      ]} expandable={{ expandedRowRender: p => <Table rowKey="project_id" size="small" pagination={false} columns={projectCols} dataSource={batch.projects.filter(v => v.parent_id === p.parent_id)} /> }} />}
      {tab === 'lines' && <Table rowKey="line" dataSource={batch.lines} columns={lineCols} scroll={{ x: 800 }} expandable={{ expandedRowRender: r => <>
        <Descriptions size="small" bordered items={[{ key: 'subject', label: '验收 / 试标依据', children: r.subject }, { key: 'time', label: '交付期间', children: `${r.period_start || '未知'} 至 ${r.period_end || '未知'}` },
          { key: 'tax', label: '开票计税方式', children: ({ EXCLUSIVE: '税外加税', INCLUSIVE: '含税', NO_INVOICE: '失败试标无票' })[r.tax_basis as 'INCLUSIVE' | 'EXCLUSIVE' | 'NO_INVOICE'] || '未知' },
          ...Object.entries(r.costs).map(([k,v]) => ({ key: k, label: costs[k] || k, children: amount(v) }))]} />
        <Typography.Paragraph>来源：{r.sources.join('；')}</Typography.Paragraph></> }} />}
      {tab === 'people' && <Table rowKey="person_id" dataSource={batch.results} scroll={{ x: 800 }} columns={[
        { title: '人员', render: (_, r) => `${r.name} · ${r.employee_no}（#${r.person_id}）` }, { title: '各角色提成', render: (_, r) => Object.entries(r.components).map(([k,v]) => `${roles[k] || k}：${v}`).join('；') || '—' },
        { title: '折算后保底金额', dataIndex: 'guarantee', render: amount }, { title: '经理提成参考值', dataIndex: 'manager_sample', render: v => v ?? '不参与计算' },
        { title: '项目提成（取较高值）', render: (_, r) => amount(r.salary_columns.AH) }, { title: '职能绩效', render: (_, r) => amount(r.salary_columns.AI) },
      ]} expandable={{ expandedRowRender: r => <Typography.Text>{r.basis.join('；') || '见关联开票与角色分配'}</Typography.Text> }} />}
      {tab === 'losses' && <Table rowKey="person_id" dataSource={batch.losses} scroll={{ x: 800 }} columns={[
        { title: 'PM 人员', render: (_, r) => r.name ? `${r.name} · ${r.employee_no}（#${r.person_id}）` : r.person_id }, { title: '期初亏损', dataIndex: 'opening', render: amount }, { title: '本人利润', dataIndex: 'profit' },
        { title: '月利润率', dataIndex: 'mpr', render: v => v ?? '无收入' }, { title: '提成比例', dataIndex: 'rate' }, { title: '抵扣', dataIndex: 'offset', render: amount },
        { title: '期末亏损', dataIndex: 'closing', render: amount }, { title: '本人提成', dataIndex: 'commission', render: amount }, { title: '余额依据', dataIndex: 'basis' },
      ]} />}
      {tab === 'allocations' && <Table rowKey={r => `${r.line}:${r.role}:${r.person_id}`} dataSource={batch.allocations} columns={[
        { title: '开票/试标/评审', dataIndex: 'source' }, { title: '分配行', dataIndex: 'line' }, { title: '角色', dataIndex: 'role', render: (r: string) => roles[r] || r },
        { title: '人员', render: (_, r) => r.name ? `${r.name} · ${r.employee_no}（#${r.person_id}）` : r.person_id }, { title: '最终核定金额', dataIndex: 'amount' }, { title: '分配或调整依据', dataIndex: 'basis' },
      ]} />}
    </>}
    <Drawer title={completion ? '补充本月提成与绩效' : '录入提成试算数据'} open={editor && editable && allowed('manage')} onClose={() => !busy && setEditor(false)} size="large" destroyOnHidden>
      {error && <Alert type="error" title={error} />}
      {batch && <CommissionEditor initial={completion && batch.status === 'CONFIRMED' ? {} : batch.inputs} completion={completion} month={month} lines={batch.lines} busy={!!busy} submit={v => void act('trial', v)} />}
    </Drawer>
    <Modal open={confirmation} title={completion ? '确认发布绩效补充？' : '确认将提成结果写入月薪？'} okText={completion ? '确认发布补充' : '确认入账'} cancelText="返回核对" confirmLoading={busy === 'confirm'} onOk={() => void act('confirm')} onCancel={() => !busy && setConfirmation(false)}>
      {month} · V{batch?.version}：{completion ? '只将本次补充的金额计入月薪，原项目提成和亏损记录保持不变。' : '将记录开票和人员分配情况，结转 PM 亏损，并将已核定的金额计入月薪。'}确认后本版本不可修改。
    </Modal>
  </ScrollableListPage>;
}

export default function ProfitCommissionsPage({ capabilities }: { capabilities: Capabilities | null }) {
  const [month, setMonth] = useState(() => dayjs().format('YYYY-MM'));
  if (capabilities?.operations?.['payroll.view_profit_commissions'] !== true) return <Alert type="warning" title="无权查看项目利润提成" />;
  return <Workbench key={month} month={month} capabilities={capabilities} changeMonth={setMonth} />;
}
