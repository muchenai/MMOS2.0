import { ApprovalReadHistory } from "../finance-approvals/ApprovalReadHistory";
import { attachmentLabel, processingStateLabel } from './presentation';
import { useCallback, useRef, useState } from 'react';
import { Alert, Button, Modal, Space, Table, Typography } from 'antd';
import { ObjectDetailPage } from '@mmos/ui';
import type { Capabilities } from '../projects/api';
import { useResource, useMutation } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { ApprovalDetailSections } from '../finance-approvals/ApprovalDetailSections';
import { ApprovalSourceContent } from '../finance-approvals/ApprovalSourceContent';
import { financeApprovalApi } from '../finance-approvals/api';
import { CashRecords } from '../operations/CashRecords';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { settlementApi } from './api';
import { canRefreshSettlements, canRevealIdentity } from './access';
import { PartTimeSettlementPeople } from './PartTimeSettlementPeople';
import { ProtectedValue } from './ProtectedValue';
const paymentActions: Record<string, string> = {
  created: '登记', allocated: '分配', changed: '更正', unlinked: '解除',
  returned: '退款', corrected: '更正', history_review: '核对',
};

export function PartTimeSettlementDetail({ recordId, capabilities, navigate }: {
  recordId: number;
  capabilities: Capabilities;
  navigate: (path: string) => void
}) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.detail(recordId, signal), [recordId]), { refreshOnPermissionsChanged: true });
  const retryRequest = useRef<{ id: number; version: number; key: string } | null>(null);
  const mutation = useMutation(state.deny);
  const [cash, setCash] = useState(false);
  const [peopleQuery, setPeopleQuery] = useState({ search: '', status: undefined as string | undefined, offset: 0 });
  const row = state.data;
  const canCash = row?.can_link_payment && capabilities.finance_access && capabilities.operations?.['annotation.view_cash_journal'] === true && (capabilities.operations?.['annotation.allocate_cash_entry'] === true || capabilities.operations?.['annotation.manage_cash_journal'] === true);
  const download = (index: number) => void mutation.run(() => settlementApi.download(recordId, index), blob => {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `approval-${recordId}-${index + 1}.bin`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  return <ObjectDetailPage title='兼职结算' back={{ label: '返回', onClick: () => navigate('/finance/part-time-settlements') }}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation='vertical' size='large' style={{ width: '100%' }}>
      <ApprovalDetailSections row={row} />
      <section aria-label='来源读取'>
        <Typography.Title level={4}>来源读取</Typography.Title>
        <ApprovalReadHistory row={row} />{row.failure_reason && <Alert type='error' title={row.failure_reason} />}</section>
      {row.cost_error_code && <Alert type='error' title={row.cost_error_code} />}
      {mutation.error && <Alert type='error' title={mutation.error.message} />}
      {canRefreshSettlements(capabilities) && row.can_retry && <Space>
        <Button loading={mutation.pending} onClick={() => void mutation.run(() => {
          if (retryRequest.current?.id !== row.id || retryRequest.current.version !== row.version) {
            retryRequest.current = { id: row.id, version: row.version, key: createIdempotencyKey() };
          }
          return financeApprovalApi.retry(row.id, row.version, retryRequest.current.key);
        }, state.reload)}>重读来源</Button>
        {row.conclusion === 'APPROVED' && <Button loading={mutation.pending} onClick={() => void mutation.run(() => settlementApi.retry(row.id, row.version), state.reload)}>重试处理</Button>}
      </Space>}
      <section>
        <Typography.Title level={4}>来源内容</Typography.Title>
        <ApprovalSourceContent row={row} />
      </section>
      <section>
        <Typography.Title level={4}>附件读取</Typography.Title>
        <Table rowKey='occurrence_key' dataSource={row.processing} pagination={false} locale={{ emptyText: '暂无附件' }} scroll={{ x: 800 }} columns={[
          { title: '附件', render: (_, item) => attachmentLabel(item.attachment_ordinal, item.attachment_name, item.occurrence_key) },
          { title: '工作表', dataIndex: 'sheet_name' },
          { title: '附件归档', dataIndex: 'archive_status', render: processingStateLabel },
          { title: '归档错误', dataIndex: 'archive_error_code' },
          { title: '解析状态', dataIndex: 'parse_status', render: processingStateLabel },
          { title: '解析错误', dataIndex: 'parse_error_code' },
          { title: '匹配状态', dataIndex: 'match_status', render: processingStateLabel },
          { title: '匹配错误', dataIndex: 'match_error_code' },
          { title: '明细合计', dataIndex: 'detail_total', render: value => value ?? '未知' },
          { title: '异常位置', render: (_, item) => item.issues.map(issue => `${issue.row_number ?? '—'} ${issue.column ?? ''} ${issue.code}`).join('、') },
        ]} />
        <Table rowKey='occurrence_key' dataSource={row.attachments} pagination={false} locale={{ emptyText: '暂无附件' }} columns={[{ title: '附件名称', render: (_, item) => attachmentLabel(item.ordinal, item.name, item.occurrence_key) },
        { title: '操作', render: (_, item) => item.status === 'CONTROLLED' ? <Button loading={mutation.pending} onClick={() => download(item.attachment_index)}>下载</Button> : '未归档' }]} />
      </section>
      <section>
        <Typography.Title level={4}>人员明细</Typography.Title>
        <PartTimeSettlementPeople recordId={recordId} capabilities={capabilities} navigate={navigate} savedQuery={peopleQuery} onQueryChange={setPeopleQuery} onChanged={state.reload} />
      </section>
      <section>
        <Typography.Title level={4}>关联流水</Typography.Title>{canCash && <Button onClick={() => setCash(true)}>关联流水</Button>}<Table rowKey='id' dataSource={row.payments} pagination={false} locale={{ emptyText: '暂无流水' }} columns={[{ title: '日期', dataIndex: 'date' },
        { title: '账户', dataIndex: 'account' },
        { title: '摘要', dataIndex: 'summary' },
        { title: '分配金额', dataIndex: 'amount' },
        { title: '状态', render: (_, item) => item.effective ? '有效' : item.active ? '未计入' : '已解除' }]} />
      </section>
      <section>
        <Typography.Title level={4}>流水历史</Typography.Title>
        <Table rowKey='id' dataSource={row.payment_history} pagination={false} locale={{ emptyText: '暂无历史' }} columns={[{ title: '日期', dataIndex: 'date' },
        { title: '账户', dataIndex: 'account' },
        { title: '摘要', dataIndex: 'summary' },
        { title: '分配金额', dataIndex: 'amount' },
        { title: '操作人', dataIndex: 'actor' },
        { title: '时间', dataIndex: 'created_at', render: formatDateTime },
        { title: '动作', dataIndex: 'action', render: (value: string | null) => paymentActions[value ?? ''] ?? '—' }]} />
      </section>
      <section>
        <Typography.Title level={4}>关联历史</Typography.Title>
        <Table rowKey='id' dataSource={row.history} pagination={false} locale={{ emptyText: '暂无历史' }} columns={[{ title: '人员编号', dataIndex: 'subject_code' },
        { title: '操作人', dataIndex: 'actor' },
        { title: '时间', dataIndex: 'created_at', render: formatDateTime },
        { title: '确认结果', render: (_, item) => item.confirmation_available && canRevealIdentity(capabilities) ? <ProtectedValue key={item.id} label='查看结果' load={async () => (await settlementApi.confirmation(item.id)).confirmation_result} /> : '—' }]} />
      </section>
      {cash && canCash && <Modal open title='关联流水' width={1200} footer={null} onCancel={() => setCash(false)} destroyOnHidden>
        <CashRecords query={{ direction: 'expense', inclusion_state: 'POSTED', effective_only: true }} canManage approvalContext={{ id: row.id, label: row.serial_number ?? String(row.id) }} onChanged={state.reload} />
      </Modal>}
    </Space>}
  </ObjectDetailPage>;
}
