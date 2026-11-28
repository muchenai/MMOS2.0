/** In-app acceptance of 项目付款 → 审批资料 with synthetic transport; no server or database is used. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES } from '../../features/projects/permissions';
import { fullFinanceAccess } from '../financeFixtures';

const fields = fullFinanceAccess('finance_approval');
const failed = new URLSearchParams(window.location.search).has('failed');
const record = {
  id: 7, version: 1, field_access: fields, approval_type: 'PROJECT_PAYMENT', conclusion: 'APPROVED', currency: 'CNY',
  approved_amount: '3000.00', paid_amount: '1000.00', unpaid_amount: '2000.00',
  serial_number: '202611200001', reason: '二期标注外包费用', project_name: '合成标注项目', project_code: 'SYNTH-07',
  project_match: 'UNMATCHED', match_reason: '飞书审批单包含多个项目的付款明细，各行保留待核对，不自动归集成本',
  cost_status: 'FAILED', cost_error_code: 'part_time_cost_unavailable',
  read_status: failed ? 'FAILED' : 'READ', failure_reason: failed ? 'finance_approval_unavailable' : '',
  last_attempt_at: '2026-11-20T02:00:00Z', last_success_at: '2026-11-20T02:00:00Z', updated_at: '2026-11-20T02:00:00Z',
  source_instance_code: 'SYNTH-INSTANCE-7', source_approval_code: 'SYNTH-DEFINITION', can_retry: true, can_link_payment: false,
  attachment_read_status: 'READ',
  application: {
    field_access: fields, serial_number: '202611200001', reason: '项目付款申请：二期外包结算', requested_amount: '3000.00',
    source_status: 'APPROVED', reverted: false, payment_date: '2026-11-25',
    payment_details: [
      { source_line_no: 1, project_name: '合成标注项目', project_code: 'SYNTH-07', reason: '一期外包', amount: '1000.00', field_access: fields },
      { source_line_no: 2, project_name: '合成审核项目', project_code: 'SYNTH-08', reason: '二期外包', amount: '2000.00', field_access: fields },
    ],
  },
  attachments: [{ occurrence_key: '7:attachment:1', ordinal: 1, attachment_index: 0, name: '发佣明细.xlsx', field_access: fields, source_field_id: 'widget-file-1', source_reference: 'synthetic-file-reference-1', status: 'CONTROLLED', download_path: '/synthetic' }],
  jobs: [
    { id: 12, field_access: fields, trigger: 'MANUAL', state: 'SUCCEEDED', attempt_count: 1, last_attempt_at: '2026-11-20T02:00:00Z', completed_at: '2026-11-20T02:00:00Z' },
    { id: 11, field_access: fields, trigger: 'EVENT', state: 'FAILED', attempt_count: 3, error_code: 'finance_approval_unavailable', last_attempt_at: '2026-11-19T02:00:00Z' },
  ],
  processing: [], payments: [], payment_history: [], history: [],
};
const original = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const url = new URL(new Request(input, init).url);
  if (!url.pathname.startsWith('/api/')) return original(input, init);
  const body = url.pathname.endsWith('/part-time-settlement-lines') ? { items: [], total: 0, offset: 0, limit: 20 } : record;
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
};
const capabilities = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { finance_approval: fields }, operations: { 'integration.view_finance_approval': true, 'integration.read_finance_approval': true } };
const { PartTimeSettlementDetail } = await import('../../features/part-time-settlements/PartTimeSettlementDetail');
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{ padding: 24 }}><PartTimeSettlementDetail recordId={7} capabilities={capabilities} navigate={() => undefined} /></main></AppProviders>);
