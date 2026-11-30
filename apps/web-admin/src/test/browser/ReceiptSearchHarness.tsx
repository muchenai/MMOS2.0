/** In-app acceptance with synthetic transport; no server writes. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES } from '../../features/projects/permissions';
import { fullFinanceAccess } from '../financeFixtures';
const queries: string[] = [];
(window as unknown as { receiptQueries: string[] }).receiptQueries = queries;
const original = window.fetch.bind(window);
window.fetch = async (input, init) => {
 const request = new Request(input, init); const url = new URL(request.url);
 if (!url.pathname.startsWith('/api/')) return original(input, init);
 // Ledger totals are served separately so the recorded list queries stay comparable.
 if (url.pathname.endsWith('/summary')) {
  const totals = url.pathname.includes('/receivables/')
   ? {outstanding_amount:'2000.00', overdue_amount:'1000.00', partial:false, as_of:'2026-11-29'}
   : {month_received_amount:'1000.00', partial:false, as_of:'2026-11-29'};
  return new Response(JSON.stringify(totals), {headers:{'Content-Type':'application/json'}});
 }
 const resource = url.pathname.endsWith('receivables') ? 'receivable' : 'receipt';
 const scope = url.searchParams.get('overdue_only') === 'true' ? 'overdue' : url.searchParams.get('outstanding_only') === 'true' ? 'outstanding' : '';
 queries.push(`${resource}:${url.search}`);
 const project = (url.searchParams.get('project_search') || '').toLowerCase();
 // `search` matches project name, code or the business number (流水号 / 发票号), like the server.
 const keyword = (url.searchParams.get('search') || '').toLowerCase();
 const status = url.searchParams.get('status');
 const items = [{id:1, project_name:'语音标注项目', project_code:'YY-001', status:'POSTED'}, {id:2, project_name:'图像审核项目',project_code:'TX-002', status:'REVERSED'}]
  .map(row => ({...row, reference:'BANK-'+row.id, invoice_no:'INV-'+row.id}))
  .filter(row => !project || row.project_name.includes(project) || row.project_code.toLowerCase().includes(project))
  .filter(row => !keyword || [row.project_name, row.project_code, resource === 'receipt' ? row.reference : row.invoice_no].some(value => value.toLowerCase().includes(keyword)))
  .filter(row => !status || row.status === status)
  // Both receivables are unpaid; only the first one is past due.
  .filter(row => scope !== 'overdue' || row.id === 1)
  .map(row => ({...row, amount:'1000.00',received_on:'2026-11-13',source_kind:'BANK_RECEIPT',currency:'CNY',unallocated_amount:'0.00',batch_title:'验收批次',due_date:row.id === 1 ? '2026-11-01' : '2026-12-31',received_amount:'0.00',outstanding_amount:'1000.00',overdue_amount:row.id === 1 ? '1000.00' : '0.00',is_overdue:row.id === 1,field_access:fullFinanceAccess(resource)}));
 return new Response(JSON.stringify({items,count:items.length}), {headers:{'Content-Type':'application/json'}});
};
const capabilities = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { receipt: fullFinanceAccess('receipt'), receivable: fullFinanceAccess('receivable') } };
const { ReceiptLedger } = await import('../../features/settlement/FinanceLedgers');
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{padding:24}}><ReceiptLedger capabilities={capabilities} canRecord={false} canViewReceipts canViewReceivables /></main></AppProviders>);
