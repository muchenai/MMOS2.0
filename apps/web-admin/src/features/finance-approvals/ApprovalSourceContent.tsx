import type { FinanceApprovalDetail } from './api';
import { SourceApplication } from './SourceApplication';

const hidden = { read: 'hidden', editable: false, exportable: false } as const;

export function ApprovalSourceContent({ row }: { row: FinanceApprovalDetail }) {
  const fields = row.application.field_access;
  return <SourceApplication application={{
    ...row.application,
    field_access: {
      ...fields,
      serial_number: hidden,
      requested_amount: hidden,
      reason: !row.reason || row.reason === row.application.reason ? hidden : fields.reason,
    },
    payment_details: row.approval_type === 'PROJECT_PAYMENT' ? [] : row.application.payment_details,
  }} />;
}
