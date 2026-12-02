import { fullFinanceAccess } from '../financeFixtures';

const access = fullFinanceAccess('cash');
const expense = {
  id: 1,
  version: 1,
  business_date: '2026-10-28',
  payer: '验收付款方',
  summary: '实际支出明细',
  income: '0.00',
  expense: '120.00',
  account_label: '验收账户',
  account_balance: '880.00',
  transfer_status: null,
  purpose: 'OTHER_EXPENSE',
  balance_before: '1000.00',
  balance: '880.00',
  inclusion_state: 'POSTED',
  recorded_actor_name: '财务人员',
  allocated_amount: '120.00',
  unallocated_amount: '0.00',
  allocation_status: 'linked',
  status: 'ACTIVE',
  is_opening: false,
  created_at: '2026-10-28T08:00:00Z',
  field_access: access,
  allocations: [],
};

const fixture = new URLSearchParams(window.location.search).get('fixture');
const statementImport = fixture === 'statement-import';
const sampleExpense = {
  ...expense,
  expense: '23.45',
  balance: '976.55',
  account_balance: '976.55',
  allocated_amount: '10.00',
  unallocated_amount: '13.45',
  allocation_status: 'partial',
};
const income = {
  ...expense,
  id: 2,
  business_date: '2026-10-29',
  created_at: '2026-10-29T08:00:00Z',
  payer: '验收客户',
  summary: '实际收入明细',
  income: '14067.20',
  expense: '0.00',
  purpose: 'OTHER_INCOME',
  balance_before: '976.55',
  balance: '15043.75',
  account_balance: '15043.75',
  allocated_amount: '0.00',
  unallocated_amount: '14067.20',
  allocation_status: 'unlinked',
};
const zero = {
  ...expense,
  id: 3,
  business_date: '2026-10-27',
  created_at: '2026-10-27T08:00:00Z',
  summary: '零额明细',
  expense: '0.00',
  balance: '1000.00',
  account_balance: '1000.00',
  allocated_amount: '0.00',
};
const rows = fixture === 'income-expense' ? [income, sampleExpense, zero] : [expense];
const base = '/api/v1/annotation-projects';
const originalFetch = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const url = new URL(input instanceof Request ? input.url : String(input), window.location.href);
  const path = url.pathname;
  const method = init?.method ?? (input instanceof Request ? input.method : 'GET');
  if (statementImport && path.startsWith('/api/')) {
    // Playwright serves this test-only path. Opening the harness directly must never reach the ERP proxy.
    url.pathname = `/__fixtures__/journal${path}`;
    const request = new Request(input, init);
    return originalFetch(url, { method, headers: request.headers, signal: request.signal, body: method === 'GET' || method === 'HEAD' ? undefined : await request.arrayBuffer() });
  }
  if (path.startsWith('/api/') && method !== 'GET') return new Response(null, { status: 405 });
  if (path === `${base}/cash-journal`) return Response.json({ items: rows, total: rows.length, field_access: access });
  if (path.startsWith(`${base}/cash-journal/`)) {
    const entry = rows.find(item => path === `${base}/cash-journal/${item.id}`);
    return entry ? Response.json(entry) : new Response(null, { status: 404 });
  }
  if (path === `${base}/bank-account-options`) return Response.json({ items: [], total: 0, field_access: fullFinanceAccess('bank') });
  if (path.startsWith('/api/')) return new Response(null, { status: 404 });
  return originalFetch(input, init);
};

const [{ createRoot }, { AppProviders }, { CashJournalPage }] = await Promise.all([
  import('react-dom/client'),
  import('../../app/AppProviders'),
  import('../../features/operations/CashJournalPage'),
]);

createRoot(document.getElementById('root')!).render(
  <AppProviders>
    <main className="erp-shell ant-layout">
      <div className="erp-main ant-layout">
        <div className="erp-content" style={{ margin: 0, padding: 16, minWidth: 0, minHeight: '100vh' }}>
          <CashJournalPage fieldAccess={access} canCreate={statementImport} canImport={statementImport} canViewBankAccounts={statementImport} />
        </div>
      </div>
    </main>
  </AppProviders>,
);
