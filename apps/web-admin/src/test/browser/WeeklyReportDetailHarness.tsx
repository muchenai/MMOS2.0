const report = {
  id: 1,
  project_id: 7,
  project_name: '窄屏验收项目',
  project_code: 'RESP-001',
  pm_id: 3,
  pm_name: '张经理',
  week_start: '2026-10-23',
  week_end: '2026-10-29',
  first_submitted_at: '2026-10-26T08:00:00Z',
  updated_at: '2026-10-26T08:00:00Z',
  version: 1,
  comment_version: 0,
  checked_quantity: '12',
  subsidy: '0',
  extra_cost: '-2.5',
  deviation: '无偏差',
  measures: '持续核对',
  plan_quantity: null,
  staffing_plan: '',
  remarks: '',
  pmo_comment: '',
  can_edit: false,
  can_comment: false,
  confirmation_status: 'CONFIRMED',
  calculation_status: 'SUCCEEDED',
  computed_at: '2026-10-29T08:00:00Z',
  input_version: 1,
  calculated_version: 1,
  baseline_version: 'MMOS1.0-WEEKLY-20261023-V1',
  automatic_quantity: '12',
  output_value: '240',
  total_cost: '240',
  profit: '0',
  profit_margin: '0',
  issues: [],
  scope_issues: [],
  inclusion_reasons: [],
  audit: [],
  metrics: [],
  lookups: { pricing_method: '包时', main_project_name: '窄屏验收项目', mentor_pm_name: null, unit_price: '30' },
  financial_summary: null,
  amount_permissions: { value: true, cost: true, profit: true },
  calculation_detail: {
    status: 'COMPLETE',
    cutoff: '2026-10-29',
    pricing_method: '包时',
    source_url: null,
    latest_sync_id: null,
    latest_sync_status: 'SUCCEEDED',
    trial_only: false,
    cost_only: false,
    can_view_quote: true,
    amount_permissions: { value: true, cost: true, profit: true },
    metrics: [],
    issues: [],
    rows: [
      { source_id: 1, job_id: 1, date: '2026-10-28', employee_no: 'E001', person_name: '同日人员甲', source_kind: 'INTERNAL', position_name: '标注员', work_type: 'production', attendance_hours: '8', settlement_hours: '8', effective_quantity: null, quantity: null, unit_price: '30', hourly_cost: '30', value: '240.00', cost: '240.00', issues: [] },
      { source_id: 2, job_id: 1, date: '2026-10-28', employee_no: 'E002', person_name: '同日人员乙', source_kind: 'INTERNAL', position_name: '标注员', work_type: 'production', attendance_hours: '4', settlement_hours: '4', effective_quantity: null, quantity: null, unit_price: '30', hourly_cost: '30', value: '120.00', cost: '-120.00', issues: [] },
    ],
  },
};

const originalFetch = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const url = typeof input === 'object' && input !== null && 'url' in input ? String(input.url) : String(input);
  if (url.includes('/operations/reports/1')) return new Response(JSON.stringify(report), { status: 200, headers: { 'Content-Type': 'application/json' } });
  if (url.includes('/outputs/jobs/')) return new Response(JSON.stringify({ detail: 'forbidden' }), { status: 403, headers: { 'Content-Type': 'application/json' } });
  return originalFetch(input, init);
};

const [{ createRoot }, { AppProviders }, { default: WeeklyReportDetail }] = await Promise.all([
  import('react-dom/client'),
  import('../../app/AppProviders'),
  import('../../features/operations/WeeklyReportDetail'),
]);

createRoot(document.getElementById('root')!).render(
  <AppProviders>
    <main className="erp-shell ant-layout">
      <div className="erp-main ant-layout">
        <div className="erp-content" style={{ margin: 0, padding: 16, minWidth: 0, minHeight: '100vh' }}>
          <WeeklyReportDetail id={1} navigate={() => undefined} />
        </div>
      </div>
    </main>
  </AppProviders>,
);
