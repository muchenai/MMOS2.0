import { useCallback, useState, type ReactNode } from 'react';
import { Alert, Button, Grid, Input, Popover, Select } from 'antd';
import { clickableRow, PageState } from '@mmos/ui';
import { ledgerSlot, type ScrollListSlots } from '../../shared/finance/ledgerSlot';
import { ScrollListNotices, SlottedScrollList } from '../../shared/finance/scrollListSlots';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { financePage, updateFinanceQuery, withFinanceReturnTo } from '../../shared/navigation/financeNavigation';
import { canViewFinanceApprovals } from '../finance-approvals/access';
import { conclusionLabels, paymentStatusLabel, readStatusLabels, sourceDiagnostic } from '../finance-approvals/presentation';
import type { Capabilities } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { canRefreshSettlements } from './access';
import { settlementApi, type SettlementQuery } from './api';
import { PartTimeSettlementDetail } from './PartTimeSettlementDetail';
import { PartTimeSettlementPeople, type PeopleQuery } from './PartTimeSettlementPeople';
import { PaymentListTable } from './PaymentListTable';
import { paymentRecordColumns } from './PaymentRecordColumns';
import { projectPaymentPath, projectPaymentRecordPath } from './paths';
import { attachmentStates } from './presentation';

type Props = { path: string; capabilities: Capabilities; navigate: (path: string) => void };
const paymentStates = ['UNPAID', 'PARTIAL', 'PAID', 'OVERPAID', 'UNKNOWN'];
const connectionWarnings: Record<string, string> = { NOT_CONFIGURED: '飞书审批读取未配置，请联系管理员', READ_FAILED: '飞书审批同步失败，请联系管理员核对读取配置' };
const recordRoute = new RegExp(`^${projectPaymentPath}/records/([1-9]\\d*)$`);
const options = (labels: Record<string, string>) => Object.entries(labels).map(([value, label]) => ({ value, label }));

function fieldAllowed(capabilities: Capabilities, field: string) {
  return capabilities.operations?.['annotation.view_part_time_settlements_all'] === true ||
    capabilities.finance_fields?.finance_approval?.[field]?.read === 'full';
}

function readOption(params: URLSearchParams, key: string, values: string[]) {
  const value = params.get(key);
  return value && values.includes(value) ? value : undefined;
}

export default function PartTimeSettlementsPage({ path, capabilities, navigate }: Props) {
  if (path === projectPaymentPath) return <SettlementList key={JSON.stringify(capabilities)} capabilities={capabilities} navigate={navigate} />;
  const match = recordRoute.exec(path);
  if (!match || !Number.isSafeInteger(Number(match[1]))) return <PageState state="forbidden" />;
  return <PartTimeSettlementDetail key={`${match[1]}:${JSON.stringify(capabilities)}`} recordId={Number(match[1])} capabilities={capabilities} navigate={navigate} />;
}

function SettlementList({ capabilities, navigate }: Omit<Props, 'path'>) {
  const params = new URLSearchParams(window.location.search);
  const peopleAllowed = fieldAllowed(capabilities, 'attachments');
  const [tab, setTab] = useState(() => peopleAllowed && params.get('payment_tab') === 'people' ? 'people' : 'records');
  const [people, setPeople] = useState<PeopleQuery>(() => ({
    search: params.get('person_search') ?? '', status: readOption(params, 'person_status', ['PENDING', 'MATCHED']),
    offset: (financePage('person_page') - 1) * 20,
  }));
  const [revision, setRevision] = useState(0);
  const [accessError, setAccessError] = useState<Error>();
  const mutation = useMutation(setAccessError);
  const changePeople = (next: PeopleQuery) => {
    setPeople(next);
    updateFinanceQuery({ person_search: next.search, person_status: next.status, person_page: next.offset ? next.offset / 20 + 1 : undefined });
  };
  if (accessError) return <ResourceState error={accessError} reload={() => setAccessError(undefined)} />;
  const notices = [
    revision > 0 && <Alert key="refresh" type="info" title="已提交同步，新的飞书审批稍后出现在列表中" />,
    mutation.error && <Alert key="error" type="error" title={mutation.error.message} />,
  ];
  return <SlottedScrollList title="项目付款" showTitle={false} activeKey={tab}
    onTabChange={value => { setTab(value); updateFinanceQuery({ payment_tab: value === 'people' ? value : undefined }); }}
    tabs={[{ key: 'records', label: '付款记录' }, ...(peopleAllowed ? [{ key: 'people', label: '人员明细' }] : [])]}
    actions={canRefreshSettlements(capabilities) && <Button loading={mutation.pending}
      onClick={() => void mutation.run(() => settlementApi.refresh(createIdempotencyKey()), () => setRevision(value => value + 1))}>同步飞书审批</Button>}
    render={slots => tab === 'people'
      ? <PartTimeSettlementPeople key={revision} slots={slots} notices={notices} capabilities={capabilities} navigate={navigate}
        savedQuery={people} onQueryChange={changePeople} />
      : <PaymentRecords key={revision} slots={slots} notices={notices} capabilities={capabilities} navigate={navigate} />} />;
}

function PaymentRecords({ capabilities, navigate, slots, notices }: Omit<Props, 'path'> & { slots: ScrollListSlots; notices?: ReactNode }) {
  const narrow = Grid.useBreakpoint().xs === true;
  const searchable = ['project_name', 'project_code', 'serial_number', 'reason', 'source_instance_code', 'source_approval_code'].some(key => fieldAllowed(capabilities, key));
  const mayFilterConclusion = fieldAllowed(capabilities, 'conclusion');
  const mayFilterPayment = mayFilterConclusion && fieldAllowed(capabilities, 'payment_status');
  const mayFilterAttachment = fieldAllowed(capabilities, 'attachments');
  const [query, setQuery] = useState<SettlementQuery>(() => {
    const params = new URLSearchParams(window.location.search);
    return {
      search: searchable ? params.get('approval_search') ?? '' : '',
      approval_status: mayFilterConclusion ? readOption(params, 'approval_status', Object.keys(conclusionLabels)) : undefined,
      read_status: readOption(params, 'approval_read_status', Object.keys(readStatusLabels)),
      payment_status: mayFilterPayment ? readOption(params, 'payment_status', paymentStates) : undefined,
      attachment_status: mayFilterAttachment ? readOption(params, 'attachment_status', Object.keys(attachmentStates)) : undefined,
      offset: (financePage('approval_page') - 1) * 20, limit: 20,
    };
  });
  const [draft, setDraft] = useState(query.search ?? '');
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.list(query, signal), [query]), { refreshOnPermissionsChanged: true });
  const apply = (changes: SettlementQuery) => {
    const next = { ...query, offset: 0, ...changes };
    setQuery(next);
    updateFinanceQuery({
      approval_search: next.search, approval_status: next.approval_status ?? undefined, approval_read_status: next.read_status ?? undefined,
      payment_status: next.payment_status ?? undefined, attachment_status: next.attachment_status ?? undefined,
      approval_page: next.offset ? next.offset / 20 + 1 : undefined,
    });
  };
  const open = (row: { id: number }, approval = false) => navigate(withFinanceReturnTo(projectPaymentRecordPath(row.id) + (approval ? '?detail_tab=approval' : '')));
  const connection = canViewFinanceApprovals(capabilities) ? state.data?.connection : undefined;
  return <>
    {ledgerSlot(slots.filters, <div className="payment-list-filters" role="search" aria-label="付款记录筛选">
      {searchable && <Input.Search role="searchbox" aria-label="搜索结算" placeholder="项目名称、编号、审批单号或事由"
        allowClear value={draft} maxLength={128} onChange={event => setDraft(event.target.value)} enterButton={<Button aria-label="搜索">搜索</Button>}
        onSearch={value => apply({ search: value.trim() })} />}
      {mayFilterConclusion && <Select aria-label="审批状态" placeholder="审批状态" allowClear value={query.approval_status}
        onChange={value => apply({ approval_status: value })} options={options(conclusionLabels)} />}
      {mayFilterPayment && <Select aria-label="付款状态" placeholder="付款状态" allowClear value={query.payment_status}
        onChange={value => apply({ payment_status: value })} options={paymentStates.map(value => ({ value, label: paymentStatusLabel(value) }))} />}
      <Popover trigger="click" placement="bottom" content={<div className="payment-list-extra">
        <Select aria-label="同步状态" placeholder="同步状态" allowClear value={query.read_status}
          onChange={value => apply({ read_status: value })} options={options(readStatusLabels)} />
        {mayFilterAttachment && <Select aria-label="附件读取" placeholder="附件读取" allowClear value={query.attachment_status}
          onChange={value => apply({ attachment_status: value })} options={options(attachmentStates)} />}
      </div>}><Button>{query.read_status || query.attachment_status ? '更多（已选）' : '更多筛选'}</Button></Popover>
      <Button onClick={() => { setDraft(''); apply({ search: '', approval_status: undefined, read_status: undefined, payment_status: undefined, attachment_status: undefined }); }}>重置</Button>
    </div>)}
    <ScrollListNotices>
      {notices}
      {connection && connectionWarnings[connection.state] && <Alert key="connection" showIcon type="warning" title={connection.reason ? sourceDiagnostic(connection.reason) : connectionWarnings[connection.state]} />}
    </ScrollListNotices>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <PaymentListTable aria-label="付款记录"
      dataSource={state.data.items} tableLayout="fixed" scroll={{ x: narrow ? '100%' : 905 }} locale={{ emptyText: '暂无记录' }}
      onRow={row => clickableRow(() => open(row))} columns={paymentRecordColumns(open, canRefreshSettlements(capabilities), narrow)}
      pager={slots.pager} offset={query.offset ?? 0} total={state.data.total} changePage={offset => apply({ offset })} />}
  </>;
}
