import { useCallback, useRef, useState, type ReactNode } from 'react';
import { Alert, Button, Descriptions, Form, Grid, Input, Modal, Select, Space, type TableProps } from 'antd';
import { clickableRow } from '@mmos/ui';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { withFinanceReturnTo } from '../../shared/navigation/financeNavigation';
import { useClampPage } from '../../shared/navigation/usePersistedState';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import type { Capabilities } from '../projects/api';
import { useResource, useMutation } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { settlementApi, type SettlementLine } from './api';
import { canLinkPeople, canRevealIdentity } from './access';
import { ProtectedValue } from './ProtectedValue';
import { PaymentListTable } from './PaymentListTable';
import { ledgerSlot, type ScrollListSlots } from '../../shared/finance/ledgerSlot';
import { ScrollListNotices } from '../../shared/finance/scrollListSlots';
import { attachmentLabel } from './presentation';
import { projectPaymentRecordPath } from './paths';

export type PeopleQuery = { search: string; status: string | undefined; offset: number };
const emptyQuery: PeopleQuery = { search: '', status: undefined, offset: 0 };
const associationLabel = (status: string) => status === 'MATCHED' ? '已关联' : '待关联';

export function PartTimeSettlementPeople({ recordId, attachmentOccurrence, capabilities, navigate, savedQuery, onQueryChange, onChanged, slots, notices }: {
  /** Viewport-locked frame slots; detail pages omit them and keep the inline panel. */
  slots?: ScrollListSlots;
  notices?: ReactNode;
  savedQuery?: PeopleQuery;
  onQueryChange?: (query: PeopleQuery) => void;
  onChanged?: () => void;
  recordId?: number;
  attachmentOccurrence?: string;
  capabilities: Capabilities;
  navigate: (path: string) => void;
}) {
  const narrow = Grid.useBreakpoint().xs === true;
  const [localQuery, setLocalQuery] = useState(emptyQuery);
  const { search, status, offset } = savedQuery ?? localQuery;
  const setQuery = onQueryChange ?? setLocalQuery;
  const [detailId, setDetailId] = useState<number>();
  const [linkId, setLinkId] = useState<number>();
  const full = (field: string) => capabilities.operations?.['annotation.view_part_time_settlements_all'] === true ||
    capabilities.finance_fields?.finance_approval?.[field]?.read === 'full';
  const state = useResource(useCallback((signal: AbortSignal) => {
    const query = { record_id: recordId, attachment_occurrence: attachmentOccurrence || undefined, search, association_status: status, offset, limit: 20 };
    return settlementApi.lines(query, signal);
  }, [recordId, attachmentOccurrence, search, status, offset]), { refreshOnPermissionsChanged: true });
  const currentPage = Math.floor(offset / 20) + 1;
  const clampPage = useCallback((nextPage: number) => {
    setQuery({ search, status, offset: (nextPage - 1) * 20 });
  }, [search, status, setQuery]);
  useClampPage(state.data?.total, currentPage, 20, clampPage);
  const hasFilters = Boolean(search) || Boolean(status);
  const detail = state.data?.items.find(row => row.id === detailId);
  const link = state.data?.items.find(row => row.id === linkId && row.can_link && row.association_status !== 'MATCHED');
  const openSource = (row: SettlementLine) => navigate(withFinanceReturnTo(projectPaymentRecordPath(row.record_id)));
  const projectColumns: TableProps<SettlementLine>['columns'] = [
    { title: '关联项目', width: 145, render: (_, row) => <>
      <span className="payment-list-primary">{full('project_name') ? row.project_name || '—' : '无权限'}</span>
      <span className="payment-list-secondary">{full('project_code') ? row.project_code || '—' : '无权限'}</span>
    </> },
    { title: '审批单号', width: 142, render: (_, row) => <Button type="link" onClick={() => openSource(row)}>{full('serial_number') && row.serial_number || '查看审批'}</Button> },
  ];
  const content = <>
    {ledgerSlot(slots?.filters, <div className="payment-list-filters" role="search" aria-label="人员明细筛选">
      <ControlledSearchInput aria-label="搜索人员" placeholder="姓名或人员编号" allowClear enterButton="搜索" maxLength={128} value={search}
        onSearch={value => setQuery({ search: value, status, offset: 0 })} />
      <Select aria-label="关联状态" placeholder="关联状态" allowClear value={status} onChange={value => setQuery({ search, status: value, offset: 0 })}
        options={[{ value: 'MATCHED', label: '已关联' }, { value: 'PENDING', label: '待关联' }]} />
      {hasFilters && <Button onClick={() => setQuery(emptyQuery)}>清除条件</Button>}
    </div>)}
    {slots ? <ScrollListNotices>{notices}</ScrollListNotices> : notices}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <PaymentListTable<SettlementLine>
      aria-label="人员明细" dataSource={state.data.items} tableLayout="fixed" locale={{ emptyText: '暂无明细' }} scroll={{ x: narrow ? '100%' : recordId ? 650 : 940 }}
      pager={slots?.pager} offset={offset} total={state.data.total} changePage={next => setQuery({ search, status, offset: next })}
      onRow={row => clickableRow(() => setDetailId(row.id))} columns={[
        { title: '姓名', width: narrow ? undefined : 98, render: (_, row) => <div>
          <Button type="link" onClick={() => setDetailId(row.id)}>{row.name}</Button>
          <span className="payment-list-secondary">{row.subject_code || '待关联'}</span>
        </div> },
        ...(recordId === undefined && !narrow ? projectColumns : []),
        { title: '证件号码', dataIndex: 'identity_mask', width: 142, hidden: narrow },
        { title: '结算金额', dataIndex: 'amount', align: 'right', width: 100, render: value => full('approved_amount') ? value ?? '—' : '无权限' },
        { title: '关联状态', width: 84, render: (_, row) => <>
          <span>{associationLabel(row.association_status)}</span>
          {canLinkPeople(capabilities) && row.can_link && row.association_status !== 'MATCHED' &&
            <div><Button type="link" onClick={() => setLinkId(row.id)}>关联</Button></div>}
        </> },
        { title: '附件位置', width: 175, hidden: narrow, render: (_, row) => <>
          <span className="payment-list-primary">{attachmentLabel(row.attachment_ordinal, row.attachment_name, row.attachment_occurrence)}</span>
          <span className="payment-list-secondary">{row.sheet_name} · 第{row.row_number}行</span>
        </> },
      ]} />}
    {detail && <Modal key={`${detail.id}:${detail.version}`} open title="人员详情" footer={null} onCancel={() => setDetailId(undefined)} destroyOnHidden>
      <Descriptions column={1} size="small" items={[
        { key: 'name', label: '姓名', children: detail.name },
        { key: 'code', label: '人员编号', children: detail.subject_code || '待关联' },
        { key: 'identity', label: '证件号码', children: <Space wrap>{detail.identity_mask}
          {canRevealIdentity(capabilities) && <ProtectedValue load={async () => (await settlementApi.identity(detail.id)).identity_number} />}</Space> },
        { key: 'amount', label: '结算金额', children: full('approved_amount') ? detail.amount ?? '—' : '无权限' },
        { key: 'status', label: '关联状态', children: associationLabel(detail.association_status) },
        { key: 'project', label: '项目名称', children: full('project_name') ? detail.project_name || '—' : '无权限' },
        { key: 'project_code', label: '项目编号', children: full('project_code') ? detail.project_code || '—' : '无权限' },
        { key: 'remark', label: '备注', children: detail.remark_available && canRevealIdentity(capabilities)
          ? <ProtectedValue label="查看备注" load={async () => (await settlementApi.remark(detail.id)).remark} /> : '—' },
        { key: 'record', label: '审批单号', children: recordId === undefined
          ? <Button type="link" onClick={() => openSource(detail)}>{full('serial_number') && detail.serial_number || '查看审批'}</Button>
          : full('serial_number') ? detail.serial_number || '—' : '无权限' },
        { key: 'attachment', label: '所在附件', children: attachmentLabel(detail.attachment_ordinal, detail.attachment_name, detail.attachment_occurrence) },
        { key: 'sheet', label: '工作表', children: detail.sheet_name },
        { key: 'row', label: '原表行号', children: detail.row_number },
      ]} />
    </Modal>}
    {link && canLinkPeople(capabilities) && <PersonLink key={link.id} line={link} close={() => setLinkId(undefined)} deny={state.deny} changed={() => {
      setLinkId(undefined);
      state.reload();
      onChanged?.();
    }} />}
  </>;
  return slots ? content : <div className="payment-list-panel">{content}</div>;
}

function PersonLink({ line, close, changed, deny }: {
  line: SettlementLine;
  close: () => void;
  changed: () => void;
  deny: (error: Error) => void
}) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.candidates(line.id, signal), [line.id]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(deny);
  const submitKey = useRef(createIdempotencyKey());
  const [form] = Form.useForm<{
    subject: number | 'new';
    confirmation: string
  }>();
  return <Modal open title='人员关联' closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }} onCancel={() => { if (!mutation.pending) close(); }} footer={null} destroyOnHidden>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Form form={form} layout='vertical' disabled={mutation.pending} onValuesChange={() => {
      submitKey.current = createIdempotencyKey();
    }} onFinish={values => void mutation.run(() => settlementApi.link(line.id, { subject_id: values.subject === 'new' ? null : values.subject, confirmed: true, confirmation_result: values.confirmation, version: line.version, idempotency_key: submitKey.current }), changed)}>
      <Form.Item name='subject' label='关联人员' rules={[{ required: true }]}>
        <Select options={[...state.data.map(item => ({ value: item.id, label: `${item.subject_code} ${item.name}` })), { value: 'new', label: '新建人员' }]} />
      </Form.Item>
      <Form.Item name='confirmation' label='确认结果' rules={[{ required: true, whitespace: true }]}>
        <Input.TextArea maxLength={1000} />
      </Form.Item>
      {mutation.error && <Alert type='error' title={mutation.error.message} style={{ marginBottom: 12 }} />}
      <Space>
        <Button type='primary' htmlType='submit' loading={mutation.pending}>提交</Button>
        <Button disabled={mutation.pending} onClick={close}>取消</Button>
      </Space>
    </Form>}
  </Modal>;
}
