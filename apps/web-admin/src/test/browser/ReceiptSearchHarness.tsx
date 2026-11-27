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
 const resource = url.pathname.endsWith('receivables') ? 'receivable' : 'receipt';
 if (resource === 'receipt') queries.push(url.search);
 const project = (url.searchParams.get('project_search') || '').toLowerCase();
 // `search` matches project name, code or 流水号, like the server.
 const keyword = (url.searchParams.get('search') || '').toLowerCase();
 const status = url.searchParams.get('status');
 const items = [{id:1, project_name:'语音标注项目', project_code:'YY-001', status:'POSTED'}, {id:2, project_name:'图像审核项目',project_code:'TX-002', status:'REVERSED'}]
  .map(row => ({...row, reference:'BANK-'+row.id}))
  .filter(row => !project || row.project_name.includes(project) || row.project_code.toLowerCase().includes(project))
  .filter(row => !keyword || [row.project_name, row.project_code, row.reference].some(value => value.toLowerCase().includes(keyword)))
  .filter(row => !status || row.status === status)
  .map(row => ({...row, amount:'1000.00',received_on:'2026-11-13',source_kind:'BANK_RECEIPT',currency:'CNY',unallocated_amount:'0.00',field_access:fullFinanceAccess(resource)}));
 return new Response(JSON.stringify({items,count:items.length}), {headers:{'Content-Type':'application/json'}});
};
const capabilities = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { receipt: fullFinanceAccess('receipt'), receivable: fullFinanceAccess('receivable') } };
const { ReceiptLedger } = await import('../../features/settlement/FinanceLedgers');
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{padding:24}}><ReceiptLedger capabilities={capabilities} canRecord={false} canViewReceipts canViewReceivables /></main></AppProviders>);
