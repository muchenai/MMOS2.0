/** Synthetic transport for in-app browser acceptance; no business data or writes. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../financeFixtures';

const fields = fullFinanceAccess('cash');
let paired = false;
const entries = [
  { id: 31, bank_account_id: 1, account_label: '测试银行甲 · 基本户', income: '0.00', expense: '1000.00', summary: '账户调拨转出', account_balance: '9000.00' },
  { id: 32, bank_account_id: 2, account_label: '测试银行乙 · 一般户', income: '1000.00', expense: '0.00', summary: '账户调拨转入', account_balance: '6000.00' },
].map(row => ({ ...row, version: 1, business_date: '2026-11-13', payer: '合成公司', status: 'ACTIVE', inclusion_state: 'POSTED', is_opening: false, source_kind: 'BANK_IMPORT', purpose: 'UNCLASSIFIED', allocations: [], allocated_amount: '0.00', unallocated_amount: '1000.00', allocation_status: 'unlinked', can_manage_transfer: true, field_access: fields, recorded_actor_name: '测试财务', created_at: '2026-11-13T09:00:00+08:00' }));
const original = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const request = new Request(input, init); const url = new URL(request.url);
  if (!url.pathname.startsWith('/api/')) return original(input, init);
  const rows = entries.map(row => ({ ...row, transfer_id: paired ? 8 : null, transfer_status: paired ? 'PAIRED' : null }));
  let value: unknown = { items: [], count: 0, total: 0 };
  if (url.pathname.endsWith('/cash-journal')) value = { items: rows, total: 2, field_access: fields };
  const detail = /\/cash-journal\/(\d+)$/.exec(url.pathname);
  if (detail) value = rows.find(row => row.id === Number(detail[1]));
  if (url.pathname.endsWith('/bank-account-options')) value = { items: entries.map(row => ({ id: row.bank_account_id, bank_name: row.account_label, name: '合成账户', status: 'ACTIVE', field_access: fullFinanceAccess('bank') })), count: 2 };
  if (url.pathname.endsWith('/bank-transfers/candidates')) value = {
    items: paired ? [] : [{ outgoing_entry_id: 31, incoming_entry_id: 32, outgoing_version: 1, incoming_version: 1, outgoing_account_label: entries[0].account_label, incoming_account_label: entries[1].account_label, outgoing_date: '2026-11-13', incoming_date: '2026-11-13', amount: '1000.00' }],
    count: paired ? 0 : 1, entries: [], intents: [], field_access: fullFinanceAccess('bank_transfer'),
    transfers: paired ? [{ id: 8, version: 1, status: 'ACTIVE', outgoing_entry_id: 31, incoming_entry_id: 32 }] : [],
  };
  if (request.method === 'POST' && url.pathname.endsWith('/bank-transfers')) { paired = true; value = { id: 8, version: 1, status: 'ACTIVE' }; }
  if (request.method === 'POST' && url.pathname.endsWith('/bank-transfers/8/cancel')) { paired = false; value = { id: 8, version: 2, status: 'CANCELLED' }; }
  return new Response(JSON.stringify(value), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
if (new URLSearchParams(location.search).has('banks')) {
  await import('./AccountOnlyHarness');
} else {
const { CashJournalPage } = await import('../../features/operations/CashJournalPage');
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{ padding: 24 }}><CashJournalPage fieldAccess={fields} navigate={() => undefined} /></main></AppProviders>);

}
