import { useState } from 'react';
import { Button, Collapse, Modal, Table, type TableProps } from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { canReadField } from '../../shared/finance/fieldAccess';
import { CashDetail, CashRecords } from '../operations/CashRecords';
import type { Capabilities } from '../projects/api';
import { paymentStatusLabel } from '../finance-approvals/presentation';
import type { SettlementDetail } from './api';

const paymentActions: Record<string, string> = {
  created: '登记', allocated: '分配', changed: '更正', unlinked: '解除', returned: '退款', corrected: '更正', history_review: '核对',
};
const expenseQuery = { direction: 'expense', inclusion_state: 'POSTED', effective_only: true } as const;

export function SettlementBankPayments({ row, capabilities, onChanged }: { row: SettlementDetail; capabilities: Capabilities; onChanged: () => void }) {
  const [pick, setPick] = useState(false);
  const [entry, setEntry] = useState<number>();
  const viewCash = capabilities.finance_access && capabilities.operations?.['annotation.view_cash_journal'] === true;
  const manageCash = row.conclusion === 'APPROVED' && row.can_link_payment && viewCash && (
    capabilities.operations?.['annotation.allocate_cash_entry'] === true || capabilities.operations?.['annotation.manage_cash_journal'] === true
  );
  const approvalContext = { id: row.id, label: row.serial_number || String(row.id) };
  const paymentColumns: TableProps<SettlementDetail['payments'][number]>['columns'] = [
    { title: '日期', dataIndex: 'date' }, { title: '账户', dataIndex: 'account' }, { title: '摘要', dataIndex: 'summary' },
    { title: '分配金额', dataIndex: 'amount', align: 'right' }, { title: '状态', render: (_, item) => item.effective ? '有效' : item.active ? '未计入' : '已解除' },
    ...(viewCash ? [{ title: '操作', render: (_: unknown, item: SettlementDetail['payments'][number]) =>
      <Button type="link" onClick={() => setEntry(item.entry_id)}>查看流水</Button> }] : []),
  ];
  const unlinked = row.payments.filter(item => !item.active);
  return <div className="payment-tab-sections">
    <section aria-label="关联流水">
      <div className="payment-section-bar"><h2>关联流水</h2>{manageCash && <Button type="primary" onClick={() => setPick(true)}>关联流水</Button>}</div>
      {row.conclusion === 'APPROVED' && <dl className="payment-processing-facts">
        {canReadField(row.field_access, 'payment_status') && <div><dt>付款状态</dt><dd>{paymentStatusLabel(row.payment_status)}</dd></div>}
        {canReadField(row.field_access, 'payment_difference') && <div><dt>付款差额</dt><dd>{row.payment_difference ?? '—'}</dd></div>}
      </dl>}
      <Table sticky size="small" rowKey="id" dataSource={row.payments.filter(item => item.active)} pagination={false}
        scroll={{x: 620}} locale={{ emptyText: '暂无流水' }} columns={paymentColumns} />
    </section>
    <Collapse size="small" destroyOnHidden items={[{key: 'history', label: '流水历史', children: <>
      {unlinked.length > 0 && <Table sticky size="small" rowKey="id" dataSource={unlinked} pagination={false} scroll={{x: 620}} columns={paymentColumns} />}
      <Table sticky size="small" rowKey="id" dataSource={row.payment_history} pagination={false} scroll={{x: 700}} locale={{ emptyText: '暂无历史' }} columns={[
        { title: '日期', dataIndex: 'date' }, { title: '账户', dataIndex: 'account' }, { title: '摘要', dataIndex: 'summary' },
        { title: '分配金额', dataIndex: 'amount', align: 'right' }, { title: '操作人', dataIndex: 'actor' },
        { title: '时间', dataIndex: 'created_at', render: formatDateTime },
        { title: '动作', dataIndex: 'action', render: (action: string) => paymentActions[action] ?? action },
      ]} />
    </>}]}/>
    {pick && manageCash && <Modal open title="关联流水" width={1200} footer={null} onCancel={() => setPick(false)}
      styles={{body: {maxHeight: '65dvh', overflow: 'auto'}}}>
      <CashRecords query={expenseQuery} canManage approvalContext={approvalContext} onChanged={onChanged} />
    </Modal>}
    {entry != null && viewCash && <CashDetail entryId={entry} approvalContext={approvalContext} canManage={manageCash} onClose={() => setEntry(undefined)} onChanged={onChanged} />}
  </div>;
}
