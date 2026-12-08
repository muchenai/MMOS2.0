import { useCallback, useRef, useState, type ReactNode } from 'react';
import { Alert, Button, Collapse, Descriptions, Space, Table, Tabs, Tag } from 'antd';
import { DetailPageHeader } from '@mmos/ui';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { canOpenOriginal, canReadField } from '../../shared/finance/fieldAccess';
import { financeReturnTo } from '../../shared/navigation/financeNavigation';
import { usePersistedEntityState } from '../../shared/navigation/usePersistedState';
import type { Capabilities } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { canGroupFinanceApprovals, canViewFinanceApprovals } from '../finance-approvals/access';
import { financeApprovalApi } from '../finance-approvals/api';
import { ApprovalReadHistory } from '../finance-approvals/ApprovalReadHistory';
import { SourceApplication } from '../finance-approvals/SourceApplication';
import {
  conclusionLabels, costErrorLabel, costStatusLabel, financeApprovalBase, financeApprovalSectionPath, financeApprovalSections,
  projectMatchLabels, sourceDiagnostic,
} from '../finance-approvals/presentation';
import { canRefreshSettlements } from './access';
import { settlementApi, type SettlementDetail } from './api';
import { projectPaymentPath } from './paths';
import { AttachmentDownload, SettlementCommission } from './SettlementCommission';
import { attachmentLabel, attachmentStates } from './presentation';
import { paymentMoney } from './paymentAmounts';
import { SettlementBankPayments } from './SettlementBankPayments';
import type { PeopleQuery } from './PartTimeSettlementPeople';
import './project-payment-detail.css';

interface DetailProps {
  recordId: number;
  capabilities: Capabilities;
  navigate: (path: string) => void;
}

type SettlementDetailViewState = {
  tab?: string;
  occurrence?: string;
  peopleQuery: PeopleQuery;
};

const defaultSettlementDetailState: SettlementDetailViewState = {
  tab: undefined,
  occurrence: undefined,
  peopleQuery: { search: '', status: undefined, offset: 0 },
};

function normalizeSettlementDetailState(
  raw: unknown,
  fallback: SettlementDetailViewState,
): SettlementDetailViewState {
  if (!raw || typeof raw !== 'object') return fallback;
  const obj = raw as Record<string, unknown>;
  const rawQuery = obj.peopleQuery && typeof obj.peopleQuery === 'object' ? (obj.peopleQuery as Record<string, unknown>) : undefined;
  const offset = rawQuery && typeof rawQuery.offset === 'number' && Number.isInteger(rawQuery.offset) && rawQuery.offset >= 0 ? rawQuery.offset : 0;
  return {
    tab: obj.tab === 'lines' || obj.tab === 'cash' || obj.tab === 'approval' ? obj.tab : undefined,
    occurrence: typeof obj.occurrence === 'string' && obj.occurrence ? obj.occurrence : undefined,
    peopleQuery: {
      search: rawQuery && typeof rawQuery.search === 'string' ? rawQuery.search : '',
      status: rawQuery && (rawQuery.status === 'PENDING' || rawQuery.status === 'MATCHED') ? rawQuery.status : undefined,
      offset,
    },
  };
}

export function PartTimeSettlementDetail(props: DetailProps) {
  return <PaymentRecord key={props.recordId} {...props} />;
}

function PaymentRecord({ recordId, capabilities, navigate }: DetailProps) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.detail(recordId, signal), [recordId]), { refreshOnPermissionsChanged: true });
  const [viewState, setViewState] = usePersistedEntityState<SettlementDetailViewState>(
    'detail.settlement',
    recordId,
    defaultSettlementDetailState,
    { normalize: normalizeSettlementDetailState },
  );
  const [tabOverride, setTabOverride] = useState<string | undefined>(() =>
    new URLSearchParams(window.location.search).get('detail_tab') === 'approval' ? 'approval' : undefined,
  );
  const tab = tabOverride ?? viewState.tab;
  const { occurrence, peopleQuery } = viewState;
  const setTab = (next: string) => {
    setTabOverride(undefined);
    setViewState(prev => ({ ...prev, tab: next }));
  };
  const setPeopleQuery = useCallback((next: PeopleQuery) => {
    setViewState(prev => ({ ...prev, peopleQuery: next }));
  }, [setViewState]);
  const retryRequest = useRef<{ version: number; key: string } | null>(null);
  const [queued, setQueued] = useState(false);
  const mutation = useMutation(state.deny);
  const row = state.data;
  const approved = row?.field_access.conclusion?.read === 'full' && row?.conclusion === 'APPROVED';
  const canViewLines = row?.field_access.attachments?.read === 'full';
  const manifestUnavailable = canViewLines && row?.attachment_read_status === 'UNAVAILABLE';
  const originals = row?.attachments.filter(item => canOpenOriginal(item.field_access, 'attachments')) ?? [];
  const activeTab = tab === 'lines' && !canViewLines ? 'approval' : tab ?? (approved && canViewLines ? 'lines' : 'approval');
  const diagnostics = canRefreshSettlements(capabilities);
  const retryAllowed = diagnostics && row?.can_retry;
  const allowedLists = ['/finance/part-time-settlements'];
  if (canViewFinanceApprovals(capabilities)) {
    allowedLists.push(financeApprovalBase);
    if (canGroupFinanceApprovals(capabilities)) allowedLists.push(...financeApprovalSections.map(item => financeApprovalSectionPath(item.type)));
  }
  return <section className="project-payment-detail">
    <DetailPageHeader title="项目付款" back={{ label: '返回', onClick: () => navigate(financeReturnTo(projectPaymentPath, allowedLists)) }} />
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <PaymentSummary row={row} />
      <Tabs className="project-payment-tabs" activeKey={activeTab} onChange={setTab} destroyOnHidden items={[
        ...(canViewLines ? [{ key: 'lines', label: '发佣明细', children: <SettlementCommission row={row} capabilities={capabilities}
          navigate={navigate} savedQuery={peopleQuery} onQueryChange={setPeopleQuery} onChanged={state.reload} deny={state.deny}
          occurrence={occurrence} onSelectOccurrence={next => setViewState(prev => ({ ...prev, occurrence: next, peopleQuery: { ...prev.peopleQuery, offset: 0 } }))}
          canRetry={Boolean(approved && retryAllowed)} /> }] : []),
        { key: 'cash', label: '银行流水', children: <SettlementBankPayments row={row} capabilities={capabilities} onChanged={state.reload} /> },
        { key: 'approval', label: '审批资料', children: <ApprovalMaterials row={row} recordId={recordId} deny={state.deny} diagnostics={diagnostics}
          manifestUnavailable={Boolean(manifestUnavailable)} originals={originals} queued={queued}
          actions={<Space wrap>
            <Button onClick={() => { setQueued(false); state.reload(); }}>刷新</Button>
            {retryAllowed && <Button loading={mutation.pending} onClick={() => void mutation.run(() => {
              if (retryRequest.current?.version !== row.version) retryRequest.current = { version: row.version, key: createIdempotencyKey() };
              return financeApprovalApi.retry(recordId, row.version, retryRequest.current.key);
            }, () => { setQueued(true); state.reload(); })}>重新读取</Button>}
          </Space>}
          actionError={mutation.error?.message} /> },
      ]} />
    </>}
  </section>;
}

const hiddenField = { read: 'hidden', editable: false, exportable: false } as const;
const matchColors: Record<string, string> = { MATCHED: 'success', UNMATCHED: 'warning' };
type Attachment = SettlementDetail['attachments'][number];

/**
 * 审批资料: business facts first (application, payment lines, project and cost, attachments);
 * read history and Feishu identifiers sit in a collapsed panel shown only to users who may re-read.
 */
function ApprovalMaterials({ row, recordId, deny, diagnostics, manifestUnavailable, originals, queued, actions, actionError }: {
  row: SettlementDetail; recordId: number; deny: (error: Error) => void; diagnostics: boolean; manifestUnavailable: boolean; originals: Attachment[];
  queued: boolean; actions: ReactNode; actionError?: string;
}) {
  const application = row.application;
  // The summary bar already shows 审批单号 from the same record; repeat it only if the summary cannot.
  const applicationFacts = { ...application, payment_details: [],
    field_access: canReadField(row.field_access, 'serial_number') ? { ...application.field_access, serial_number: hiddenField } : application.field_access };
  const paymentReason = canReadField(row.field_access, 'reason') && row.reason && row.reason !== application.reason
    ? [{ key: 'payment_reason', label: '付款事由', children: row.reason }] : [];
  const lines = application.payment_details ?? [];
  const reverted = canReadField(application.field_access, 'reverted') && application.reverted === true;
  const project = [
    { key: 'project_code', label: '项目编号', children: row.project_code || '—' },
    { key: 'project_match', label: '项目匹配', children: <Tag color={matchColors[row.project_match ?? '']}>{projectMatchLabels[row.project_match ?? ''] || '待核对'}</Tag> },
    { key: 'match_reason', label: '匹配说明', children: row.match_reason },
    { key: 'cost_status', label: '成本归集', children: costStatusLabel(row.cost_status) },
  ].filter(item => canReadField(row.field_access, item.key) && (item.key !== 'match_reason' || Boolean(row.match_reason)));
  const pendingSuffix = row.last_success_at ? '；已有成功内容继续保留。' : '，尚无成功读取内容。';
  return <div className="payment-tab-sections">
    {row.read_status === 'FAILED'
      ? <Alert showIcon type="warning" title={row.last_success_at ? '本次读取失败，保留上次成功内容。' : '本次读取失败，尚无成功读取内容。'} description={sourceDiagnostic(row.failure_reason)} />
      : row.read_status === 'PENDING'
        ? <Alert showIcon type="info" title={`本次读取尚未完成${pendingSuffix}`} description={row.failure_reason ? sourceDiagnostic(row.failure_reason) : undefined} />
        : row.failure_reason && <Alert showIcon type="warning" title={sourceDiagnostic(row.failure_reason)} />}
    {reverted && <Alert showIcon type="warning" title="该飞书审批已被撤销" />}
    {queued && <Alert showIcon type="info" title="已提交重新读取，稍后点击「刷新」查看结果。" />}
    {actionError && <Alert showIcon type="error" title={actionError} />}
    <section aria-label="申请信息">
      <div className="payment-section-bar"><h2>申请信息</h2>{actions}</div>
      <SourceApplication column={{ xs: 1, md: 2 }} application={applicationFacts} extra={paymentReason} />
    </section>
    {lines.length > 0 && <section aria-label="付款明细">
      <h2>付款明细（{lines.length} 行）</h2>
      <SourceApplication sticky application={{ payment_details: lines }} />
    </section>}
    {(project.length > 0 || row.cost_error_code) && <section aria-label="项目与成本">
      <h2>项目与成本</h2>
      {project.length > 0 && <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={project} />}
      {row.cost_error_code && <Alert className="payment-section-alert" showIcon type="error" title={costErrorLabel(row.cost_error_code)} />}
    </section>}
    {(manifestUnavailable || originals.length > 0) && <section aria-label="附件">
      <h2>附件</h2>
      {manifestUnavailable && <span>{attachmentStates.UNAVAILABLE}</span>}
      {originals.length > 0 && <Table sticky size="small" rowKey="occurrence_key" pagination={false} dataSource={originals}
        columns={[
          { title: '附件名称', render: (_, item) => attachmentLabel(item.ordinal, item.name, item.occurrence_key) },
          { title: '操作', width: 160, render: (_, item) => <AttachmentDownload recordId={recordId} attachment={item} deny={deny} /> },
        ]} />}
    </section>}
    {diagnostics && <Collapse items={[{ key: 'technical', label: '读取记录与技术信息', children: <section aria-label="读取记录">
      <ApprovalReadHistory sticky row={row} attachments={originals.map(item => ({ key: item.occurrence_key, name: attachmentLabel(item.ordinal, item.name, item.occurrence_key),
        fieldId: item.source_field_id, reference: item.source_reference }))} />
    </section> }]} />}
  </div>;
}

function PaymentSummary({ row }: { row: SettlementDetail }) {
  const read = (key: string, value: string | null | undefined) => canReadField(row.field_access, key) ? value || '—' : '无权限';
  const items = [
    ['项目名称', read('project_name', row.project_name)],
    ['审批单号', read('serial_number', row.serial_number ?? row.application.serial_number)],
    ['审批结果', read('conclusion', conclusionLabels[row.conclusion ?? ''])],
    ['审批金额', paymentMoney(row, 'approved_amount')],
    ['已付金额', paymentMoney(row, 'paid_amount')],
    ['未付金额', paymentMoney(row, 'unpaid_amount')],
  ];
  return <dl className="payment-summary" aria-label="付款摘要">{items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}
