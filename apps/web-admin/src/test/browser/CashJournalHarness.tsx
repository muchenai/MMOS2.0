import { fullFinanceAccess } from '../financeFixtures';

const access = fullFinanceAccess('cash');
const row = {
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

const originalFetch = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const url = typeof input === 'object' && input !== null && 'url' in input ? String(input.url) : String(input);
  if (url.includes('/cash-journal')) return new Response(JSON.stringify({ items: [row], total: 1, field_access: access }), { status: 200, headers: { 'Content-Type': 'application/json' } });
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
          <CashJournalPage fieldAccess={access} canCreate={false} canAllocate={false} navigate={() => undefined} />
        </div>
      </div>
    </main>
  </AppProviders>,
);
