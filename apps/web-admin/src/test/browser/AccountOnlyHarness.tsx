/** Synthetic UI acceptance only. No server/database writes. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { legacyCapabilities } from '../fixtures';
import { fullFinanceAccess } from '../financeFixtures';
const fields = fullFinanceAccess('bank');
const pending = new URLSearchParams(location.search).has('pending');
const base = { version: 1, opening_version: 1, holder_name: '合成公司', branch_name: '测试支行', currency: 'CNY', status: 'ACTIVE', opening_date: '2026-01-01', can_manage: true, can_open: true, can_reconcile: true, readiness: 'READY', field_access: fields };
const accounts = [
 { ...base, id: 1, bank_id: 1, bank_name: '合成银行甲', name: '基本户', account_number: '000001', opening_amount: '100.00', current_balance: '120.00', period_opening: '100.00', period_income: '30.00', period_expense: '10.00', period_closing: '120.00' },
 { ...base, id: 2, bank_id: 1, bank_name: '合成银行甲', name: '一般户', account_number: '000002', opening_amount: pending ? null : '30.00', opening_date: pending ? null : '2026-02-01', current_balance: pending ? null : '30.00', period_opening: pending ? null : '30.00', period_income: pending ? null : '0.00', period_expense: pending ? null : '0.00', period_closing: pending ? null : '30.00', readiness: pending ? 'OPENING_UNCONFIRMED' : 'READY' },
 { ...base, id: 3, bank_id: 2, bank_name: '合成银行乙', name: '停用户', account_number: '000003', status: 'DISABLED', opening_amount: '70.00', current_balance: '70.00', period_opening: '70.00', period_income: '0.00', period_expense: '0.00', period_closing: '70.00' },
];
const banks = [{ id: 1, name: '合成银行甲', is_active: true, version: 1, field_access: fields }, { id: 2, name: '合成银行乙', is_active: true, version: 1, field_access: fields }];
const original = window.fetch.bind(window);
window.fetch = async (input, init) => {
 const request = new Request(input, init); const url = new URL(request.url);
 if (!url.pathname.startsWith('/api/')) return original(input, init);
 let value: unknown = { items: [], count: 0, total: 0, field_access: fields };
 if (url.pathname.endsWith('/banks')) value = { items: banks, count: 2, field_access: fields };
 if (url.pathname.endsWith('/bank-accounts') || url.pathname.endsWith('/bank-account-options')) { const rows = accounts.filter(row => !url.searchParams.get('bank_id') || row.bank_id === Number(url.searchParams.get('bank_id'))); value = { items: rows, count: rows.length, field_access: fields }; }
 if (url.pathname.endsWith('/bank-balances')) value = { items: accounts, total_balance: pending ? null : '220.00', period_income: pending ? null : '10.00', period_expense: pending ? null : '10.00', field_access: fields, banks: banks.map(bank => ({ id: bank.id, bank_id: bank.id, bank_name: bank.name, account_count: bank.id === 1 ? 2 : 1, period_opening: bank.id === 1 ? pending ? null : '130.00' : '70.00', period_income: bank.id === 1 ? pending ? null : '30.00' : '0.00', period_expense: bank.id === 1 ? pending ? null : '10.00' : '0.00', period_closing: bank.id === 1 ? pending ? null : '150.00' : '70.00', field_access: fields })) };
 return new Response(JSON.stringify(value), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
const { default: BankingPage } = await import('../../features/banking/BankingPage');
const caps = { ...legacyCapabilities, finance_access: true, operations: Object.fromEntries(['view_bank_accounts', 'manage_banks', 'manage_bank_accounts', 'confirm_bank_opening', 'import_bank_statements', 'post_bank_statements', 'match_bank_statements', 'reconcile_bank_accounts', 'manage_bank_transfers', 'view_cash_journal'].map(code => ['annotation.'+code, true])) };
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{ padding: 24 }}><BankingPage capabilities={caps} /></main></AppProviders>);
