import { conclusionLabels, costStatusLabel, paymentStatusLabel, readStatusLabels } from '../finance-approvals/presentation';
import { processingStateLabel } from './presentation';
import { financeReturnTo, withFinanceReturnTo } from '../../shared/navigation/financeNavigation';
import { useCallback, useState } from 'react';
import { Alert, Button, Input, Select, Space, Table, Tabs, Typography } from 'antd';
import type { Capabilities } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { settlementApi, type SettlementQuery } from './api';
import { canRefreshSettlements } from './access';
import { PartTimeSettlementPeople } from './PartTimeSettlementPeople';
import { PartTimeSettlementDetail } from './PartTimeSettlementDetail';
export const settlementBase = '/finance/part-time-settlements';
type Props = {
  path: string;
  capabilities: Capabilities;
  navigate: (path: string) => void
};
export default function PartTimeSettlementsPage(props: Props) {
  const [tab, setTab] = useState('records');
  const [query, setQuery] = useState<SettlementQuery>({ search: '', offset: 0, limit: 20 });
  const [people, setPeople] = useState({ search: '', status: undefined as string | undefined, offset: 0 });
  const match = /^\/finance\/part-time-settlements\/(\d+)$/.exec(props.path);
  if (match) return <PartTimeSettlementDetail key={`${match[1]}:${JSON.stringify(props.capabilities)}`} recordId={Number(match[1])} {...props} navigate={path => props.navigate(path === settlementBase ? financeReturnTo(settlementBase) : path)} />;
  return <SettlementList {...props} tab={tab} setTab={setTab} query={query} setQuery={setQuery} people={people} setPeople={setPeople} />;
}
function SettlementList({ capabilities, navigate, tab, setTab, query, setQuery, people, setPeople }: Props & { tab: string; setTab: (tab: string) => void; query: SettlementQuery; setQuery: React.Dispatch<React.SetStateAction<SettlementQuery>>; people: { search: string; status: string | undefined; offset: number }; setPeople: React.Dispatch<React.SetStateAction<{ search: string; status: string | undefined; offset: number }>> }) {
  const [draft, setDraft] = useState(query.search ?? '');
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.list(query, signal), [query]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const [queued, setQueued] = useState(false);
  const filter = (key: keyof SettlementQuery, value: string | undefined) => setQuery(current => ({ ...current, [key]: value, offset: 0 }));
  return <Space orientation='vertical' style={{ width: '100%' }} size='large'>
    <Typography.Title level={2}>兼职结算</Typography.Title>
    {canRefreshSettlements(capabilities) && <Button loading={mutation.pending} onClick={() => void mutation.run(() => settlementApi.refresh(createIdempotencyKey()), () => {
      setQueued(true);
      state.reload();
    })}>刷新来源</Button>}
    {queued && <Alert type='info' title='已提交' />}{mutation.error && <Alert type='error' title={mutation.error.message} />}
    <Tabs activeKey={tab} onChange={setTab} items={[{ key: 'records', label: '付款记录' },
    { key: 'people', label: '人员明细' }]} />
    {tab === 'people' ? <PartTimeSettlementPeople capabilities={capabilities} navigate={navigate} savedQuery={people} onQueryChange={setPeople} /> : <>
      <Space wrap>
        <Input.Search aria-label='搜索结算' role='searchbox' value={draft} onChange={event => setDraft(event.target.value)} enterButton={<Button aria-label='搜索'>搜索</Button>} onSearch={value => filter('search', value.trim())} />
        <Select aria-label='审批状态' placeholder='审批状态' allowClear value={query.approval_status} onChange={value => filter('approval_status', value)} options={[{ value: 'APPROVED', label: '已通过' },
        { value: 'PENDING', label: '审批中' },
        { value: 'REJECTED', label: '已拒绝' },
        { value: 'REVERTED', label: '已撤销' }]} />
        <Select aria-label='来源读取' placeholder='来源读取' allowClear value={query.read_status} onChange={value => filter('read_status', value)} options={[{ value: 'READ', label: '已读取' },
        { value: 'PENDING', label: '待读取' },
        { value: 'FAILED', label: '读取失败' }]} />
        <Select aria-label='附件读取' placeholder='附件读取' allowClear value={query.attachment_status} onChange={value => filter('attachment_status', value)} options={[{ value: 'PENDING', label: '未读取' },
        { value: 'PROCESSING', label: '读取中' },
        { value: 'PARTIAL', label: '部分成功' },
        { value: 'READ', label: '读取成功' },
        { value: 'FAILED', label: '读取失败' }]} />
        <Select aria-label='付款状态' placeholder='付款状态' allowClear value={query.payment_status} onChange={value => filter('payment_status', value)} options={[{ value: 'UNPAID', label: '未付' },
        { value: 'PARTIAL', label: '部分付款' },
        { value: 'PAID', label: '已付' }]} />
        <Button onClick={() => {
          setDraft('');
          setQuery({ search: '', offset: 0, limit: 20 });
        }}>重置</Button>
      </Space>
      {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table rowKey='id' dataSource={state.data.items} locale={{ emptyText: '暂无记录' }} scroll={{ x: 900 }} pagination={{ current: Math.floor((query.offset ?? 0) / 20) + 1, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: page => setQuery(current => ({ ...current, offset: (page - 1) * 20 })) }} columns={[
        { title: '审批单号', dataIndex: 'serial_number' },
        { title: '项目名称', dataIndex: 'project_name' },
        { title: '项目编号', dataIndex: 'project_code' },
        { title: '审批状态', dataIndex: 'conclusion', render: value => conclusionLabels[value ?? ''] ?? value ?? '未知' },
        { title: '审批金额', dataIndex: 'approved_amount', render: value => value ?? '未知' },
        { title: '已付金额', dataIndex: 'paid_amount', render: value => value ?? '未知' },
        { title: '未付金额', dataIndex: 'unpaid_amount', render: value => value ?? '未知' },
        { title: '来源读取', dataIndex: 'read_status', render: value => readStatusLabels[value] ?? value },
        { title: '附件读取', dataIndex: 'attachment_read_status', render: processingStateLabel },
        { title: '付款状态', dataIndex: 'payment_status', render: value => paymentStatusLabel(value) },
        { title: '成本状态', dataIndex: 'cost_status', render: costStatusLabel },
        { title: '操作', render: (_, row) => <Button type='link' onClick={() => navigate(withFinanceReturnTo(`${settlementBase}/${row.id}`))}>详情</Button> },
      ]} />}
    </>}
  </Space>;
}
