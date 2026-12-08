import { useCallback, useMemo, useState, type ReactNode } from 'react';
import { Alert, Button, Grid, Popover, Select } from 'antd';
import { clickableRow, PageState } from '@mmos/ui';
import { ledgerSlot, type ScrollListSlots } from '../../shared/finance/ledgerSlot';
import { ScrollListNotices, SlottedScrollList } from '../../shared/finance/scrollListSlots';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { financePageFromParams, withFinanceReturnTo } from '../../shared/navigation/financeNavigation';
import { useClampPage, useUrlSyncedPersistedState } from '../../shared/navigation/usePersistedState';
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

const PAYMENT_TAB_PARAMS = ['payment_tab'] as const;
const PEOPLE_OWNED_PARAMS = ['person_search', 'person_status', 'person_page'] as const;
const RECORDS_OWNED_PARAMS = [
  'approval_search',
  'approval_status',
  'approval_read_status',
  'payment_status',
  'attachment_status',
  'approval_page',
] as const;

const defaultPeopleQuery: PeopleQuery = { search: '', status: undefined, offset: 0 };
const defaultRecordsQuery: SettlementQuery = {
  search: '',
  approval_status: undefined,
  read_status: undefined,
  payment_status: undefined,
  attachment_status: undefined,
  offset: 0,
  limit: 20,
};

function normalizePeopleQuery(raw: unknown, fallback: PeopleQuery): PeopleQuery {
  if (!raw || typeof raw !== 'object') return fallback;
  const obj = raw as Record<string, unknown>;
  const offset = typeof obj.offset === 'number' && Number.isInteger(obj.offset) && obj.offset >= 0 ? obj.offset : 0;
  return {
    search: typeof obj.search === 'string' ? obj.search : '',
    status: obj.status === 'PENDING' || obj.status === 'MATCHED' ? obj.status : undefined,
    offset,
  };
}

function normalizeRecordsQuery(raw: unknown, fallback: SettlementQuery): SettlementQuery {
  if (!raw || typeof raw !== 'object') return fallback;
  const obj = raw as Record<string, unknown>;
  const offset = typeof obj.offset === 'number' && Number.isInteger(obj.offset) && obj.offset >= 0 ? obj.offset : 0;
  return {
    search: typeof obj.search === 'string' ? obj.search : '',
    approval_status: typeof obj.approval_status === 'string' && Object.hasOwn(conclusionLabels, obj.approval_status) ? obj.approval_status : undefined,
    read_status: typeof obj.read_status === 'string' && Object.hasOwn(readStatusLabels, obj.read_status) ? obj.read_status : undefined,
    payment_status: typeof obj.payment_status === 'string' && paymentStates.includes(obj.payment_status) ? obj.payment_status : undefined,
    attachment_status: typeof obj.attachment_status === 'string' && Object.hasOwn(attachmentStates, obj.attachment_status) ? obj.attachment_status : undefined,
    offset,
    limit: 20,
  };
}

function SettlementList({ capabilities, navigate }: Omit<Props, 'path'>) {
  const peopleAllowed = fieldAllowed(capabilities, 'attachments');
  const [tab, setTab] = useUrlSyncedPersistedState<'records' | 'people'>({
    slotKey: 'finance.projectPayment.tab',
    defaultValue: 'records',
    ownedParams: PAYMENT_TAB_PARAMS,
    readFromUrl: params => (peopleAllowed && params.get('payment_tab') === 'people' ? 'people' : 'records'),
    writeToUrl: (value, params) => {
      if (peopleAllowed && value === 'people') params.set('payment_tab', 'people');
    },
    normalize: (raw, fallback) => (raw === 'people' || raw === 'records' ? raw : fallback),
  });
  const activeTab = peopleAllowed && tab === 'people' ? 'people' : 'records';
  const [people, setPeople] = useUrlSyncedPersistedState<PeopleQuery>({
    slotKey: 'finance.projectPayment.people',
    defaultValue: defaultPeopleQuery,
    ownedParams: PEOPLE_OWNED_PARAMS,
    enabled: peopleAllowed,
    mirrorUrl: activeTab === 'people',
    readFromUrl: params => ({
      search: (params.get('person_search') ?? '').trim(),
      status: readOption(params, 'person_status', ['PENDING', 'MATCHED']),
      offset: (financePageFromParams(params, 'person_page') - 1) * 20,
    }),
    writeToUrl: (value, params) => {
      if (value.search) params.set('person_search', value.search);
      if (value.status) params.set('person_status', value.status);
      if (value.offset > 0) params.set('person_page', String(Math.floor(value.offset / 20) + 1));
    },
    normalize: normalizePeopleQuery,
  });
  const [revision, setRevision] = useState(0);
  const [accessError, setAccessError] = useState<Error>();
  const mutation = useMutation(setAccessError);
  if (accessError) return <ResourceState error={accessError} reload={() => setAccessError(undefined)} />;
  const notices = [
    revision > 0 && <Alert key="refresh" type="info" title="已提交同步，新的飞书审批稍后出现在列表中" />,
    mutation.error && <Alert key="error" type="error" title={mutation.error.message} />,
  ];
  return <SlottedScrollList title="项目付款" showTitle={false} activeKey={activeTab}
    onTabChange={value => setTab(value === 'people' && peopleAllowed ? 'people' : 'records')}
    tabs={[{ key: 'records', label: '付款记录' }, ...(peopleAllowed ? [{ key: 'people', label: '人员明细' }] : [])]}
    actions={canRefreshSettlements(capabilities) && <Button loading={mutation.pending}
      onClick={() => void mutation.run(() => settlementApi.refresh(createIdempotencyKey()), () => setRevision(value => value + 1))}>同步飞书审批</Button>}
    render={slots => activeTab === 'people'
      ? <PartTimeSettlementPeople key={revision} slots={slots} notices={notices} capabilities={capabilities} navigate={navigate}
        savedQuery={people} onQueryChange={setPeople} />
      : <PaymentRecords key={revision} slots={slots} notices={notices} capabilities={capabilities} navigate={navigate} />} />;
}

function PaymentRecords({ capabilities, navigate, slots, notices }: Omit<Props, 'path'> & { slots: ScrollListSlots; notices?: ReactNode }) {
  const narrow = Grid.useBreakpoint().xs === true;
  const searchable = ['project_name', 'project_code', 'serial_number', 'reason', 'source_instance_code', 'source_approval_code'].some(key => fieldAllowed(capabilities, key));
  const mayFilterConclusion = fieldAllowed(capabilities, 'conclusion');
  const mayFilterPayment = mayFilterConclusion && fieldAllowed(capabilities, 'payment_status');
  const mayFilterAttachment = fieldAllowed(capabilities, 'attachments');
  const [query, setQuery, resetQuery] = useUrlSyncedPersistedState<SettlementQuery>({
    slotKey: 'finance.projectPayment.records',
    defaultValue: defaultRecordsQuery,
    ownedParams: RECORDS_OWNED_PARAMS,
    readFromUrl: params => ({
      search: searchable ? (params.get('approval_search') ?? '').trim() : '',
      approval_status: mayFilterConclusion ? readOption(params, 'approval_status', Object.keys(conclusionLabels)) : undefined,
      read_status: readOption(params, 'approval_read_status', Object.keys(readStatusLabels)),
      payment_status: mayFilterPayment ? readOption(params, 'payment_status', paymentStates) : undefined,
      attachment_status: mayFilterAttachment ? readOption(params, 'attachment_status', Object.keys(attachmentStates)) : undefined,
      offset: (financePageFromParams(params, 'approval_page') - 1) * 20,
      limit: 20,
    }),
    writeToUrl: (value, params) => {
      if (searchable && value.search) params.set('approval_search', value.search);
      if (mayFilterConclusion && value.approval_status) params.set('approval_status', value.approval_status);
      if (value.read_status) params.set('approval_read_status', value.read_status);
      if (mayFilterPayment && value.payment_status) params.set('payment_status', value.payment_status);
      if (mayFilterAttachment && value.attachment_status) params.set('attachment_status', value.attachment_status);
      if (value.offset && value.offset > 0) params.set('approval_page', String(Math.floor(value.offset / 20) + 1));
    },
    normalize: normalizeRecordsQuery,
  });
  const effectiveQuery = useMemo<SettlementQuery>(() => ({
    search: searchable ? query.search ?? '' : '',
    approval_status: mayFilterConclusion ? query.approval_status : undefined,
    read_status: query.read_status,
    payment_status: mayFilterPayment ? query.payment_status : undefined,
    attachment_status: mayFilterAttachment ? query.attachment_status : undefined,
    offset: query.offset ?? 0,
    limit: 20,
  }), [searchable, mayFilterConclusion, mayFilterPayment, mayFilterAttachment, query]);
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.list(effectiveQuery, signal), [effectiveQuery]), { refreshOnPermissionsChanged: true });
  const apply = useCallback((changes: SettlementQuery) => {
    setQuery(previous => ({ ...previous, offset: 0, ...changes, limit: 20 }));
  }, [setQuery]);
  const currentPage = Math.floor((effectiveQuery.offset ?? 0) / 20) + 1;
  const clampPage = useCallback((nextPage: number) => {
    setQuery(previous => ({ ...previous, offset: (nextPage - 1) * 20, limit: 20 }));
  }, [setQuery]);
  useClampPage(state.data?.total, currentPage, 20, clampPage);
  const hasFilters = Boolean(
    (searchable && effectiveQuery.search) ||
    effectiveQuery.approval_status ||
    effectiveQuery.read_status ||
    effectiveQuery.payment_status ||
    effectiveQuery.attachment_status,
  );
  const open = (row: { id: number }, approval = false) => navigate(withFinanceReturnTo(projectPaymentRecordPath(row.id) + (approval ? '?detail_tab=approval' : '')));
  const connection = canViewFinanceApprovals(capabilities) ? state.data?.connection : undefined;
  return <>
    {ledgerSlot(slots.filters, <div className="payment-list-filters" role="search" aria-label="付款记录筛选">
      {searchable && <ControlledSearchInput role="searchbox" aria-label="搜索结算" placeholder="项目名称、编号、审批单号或事由"
        allowClear value={effectiveQuery.search ?? ''} maxLength={128} enterButton={<Button aria-label="搜索">搜索</Button>}
        onSearch={value => apply({ search: value })} />}
      {mayFilterConclusion && <Select aria-label="审批状态" placeholder="审批状态" allowClear value={effectiveQuery.approval_status}
        onChange={value => apply({ approval_status: value })} options={options(conclusionLabels)} />}
      {mayFilterPayment && <Select aria-label="付款状态" placeholder="付款状态" allowClear value={effectiveQuery.payment_status}
        onChange={value => apply({ payment_status: value })} options={paymentStates.map(value => ({ value, label: paymentStatusLabel(value) }))} />}
      <Popover trigger="click" placement="bottom" content={<div className="payment-list-extra">
        <Select aria-label="同步状态" placeholder="同步状态" allowClear value={effectiveQuery.read_status}
          onChange={value => apply({ read_status: value })} options={options(readStatusLabels)} />
        {mayFilterAttachment && <Select aria-label="附件读取" placeholder="附件读取" allowClear value={effectiveQuery.attachment_status}
          onChange={value => apply({ attachment_status: value })} options={options(attachmentStates)} />}
      </div>}><Button>{effectiveQuery.read_status || effectiveQuery.attachment_status ? '更多（已选）' : '更多筛选'}</Button></Popover>
      {hasFilters && <Button onClick={resetQuery}>清除条件</Button>}
    </div>)}
    <ScrollListNotices>
      {notices}
      {connection && connectionWarnings[connection.state] && <Alert key="connection" showIcon type="warning" title={connection.reason ? sourceDiagnostic(connection.reason) : connectionWarnings[connection.state]} />}
    </ScrollListNotices>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <PaymentListTable aria-label="付款记录"
      dataSource={state.data.items} tableLayout="fixed" scroll={{ x: narrow ? '100%' : 905 }} locale={{ emptyText: '暂无记录' }}
      onRow={row => clickableRow(() => open(row))} columns={paymentRecordColumns(open, canRefreshSettlements(capabilities), narrow)}
      pager={slots.pager} offset={effectiveQuery.offset ?? 0} total={state.data.total} changePage={offset => apply({ offset })} />}
  </>;
}
