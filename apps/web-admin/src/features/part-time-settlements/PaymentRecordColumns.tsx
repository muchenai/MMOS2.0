import { Button, Popover, Tag, type TableProps } from 'antd';
import { canReadField } from '../../shared/finance/fieldAccess';
import type { Schema } from '../projects/api';
import { hasUnapprovedConclusion, paymentMoney } from './paymentAmounts';
import { conclusionLabels, paymentStatusLabel, readStatusLabels, sourceDiagnostic } from '../finance-approvals/presentation';

type RecordRow = Schema['SettlementRecordOut'];

function projectText(row: RecordRow, field: 'project_name' | 'project_code' | 'reason') {
  if (!canReadField(row.field_access, field)) return '无权限';
  const parts = row.application?.payment_details ?? [];
  const values = [row[field], ...parts.map(part => canReadField(part.field_access, field) ? part[field] : null)];
  return [...new Set(values.filter(Boolean))].join('、') || '—';
}

function paymentState(row: RecordRow) {
  if (!canReadField(row.field_access, 'payment_status')) return '无权限';
  return hasUnapprovedConclusion(row) ? '—' : paymentStatusLabel(row.payment_status);
}

function conclusion(row: RecordRow) {
  return canReadField(row.field_access, 'conclusion') ? conclusionLabels[row.conclusion ?? ''] ?? '—' : '无权限';
}

export function paymentRecordColumns(open: (row: RecordRow, approval?: boolean) => void, canRetry: boolean, narrow: boolean): TableProps<RecordRow>['columns'] {
  if (narrow) return [
    { title: '项目', render: (_, row) => <div className="payment-list-cell">
      <Button type="link" onClick={() => open(row)}><span className="payment-list-primary">{projectText(row, 'project_name')}</span></Button>
      {canReadField(row.field_access, 'serial_number') && <span className="payment-list-secondary">{row.serial_number}</span>}
    </div> },
    { title: '审批金额', width: 106, align: 'right', render: (_, row) => paymentMoney(row, 'approved_amount') },
    { title: '状态', width: 82, render: (_, row) => <div>{conclusion(row)}<span className="payment-list-secondary">{paymentState(row)}</span></div> },
  ];
  return [
    { title: '审批单号', width: 157, render: (_, row) => <div className="payment-list-cell">
      <Button type="link" onClick={() => open(row)}>{canReadField(row.field_access, 'serial_number') && row.serial_number || '查看详情'}</Button>
      <span className="payment-list-secondary">{projectText(row, 'reason')}</span>
    </div> },
    { title: '关联项目', width: 153, render: (_, row) => <div className="payment-list-cell">
      <span className="payment-list-primary">{projectText(row, 'project_name')}</span>
      <span className="payment-list-secondary">{projectText(row, 'project_code')}</span>
    </div> },
    { title: '审批状态', width: 82, render: (_, row) => conclusion(row) },
    ...(['approved_amount', 'paid_amount', 'unpaid_amount'] as const).map((key, index) => ({
      title: ['审批金额', '已付金额', '未付金额'][index], width: 110, align: 'right' as const,
      render: (_: unknown, row: RecordRow) => paymentMoney(row, key),
    })),
    { title: '付款状态', width: 87, render: (_, row) => paymentState(row) },
    { title: '同步状态', width: 96, render: (_, row) => <div>
      <Tag color={row.read_status === 'READ' ? 'green' : row.read_status === 'FAILED' ? 'orange' : undefined}>{readStatusLabels[row.read_status] ?? '—'}</Tag>
      {row.read_status === 'FAILED' && <Popover trigger="click" content={<div>
        <div>{sourceDiagnostic(row.failure_reason)}</div>
        <Button size="small" type="link" onClick={() => open(row, true)}>{canRetry && row.can_retry ? '前往重试' : '审批资料'}</Button>
      </div>}><Button size="small" type="link">失败原因</Button></Popover>}
    </div> },
  ];
}
