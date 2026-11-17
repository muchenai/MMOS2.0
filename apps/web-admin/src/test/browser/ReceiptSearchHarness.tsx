/** In-app acceptance with synthetic transport; no server writes. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../financeFixtures';
const original = window.fetch.bind(window);
window.fetch = async (input, init) => {
 const request = new Request(input, init); const url = new URL(request.url);
 if (!url.pathname.startsWith('/api/')) return original(input, init);
 const resource = url.pathname.endsWith('receivables') ? 'receivable' : 'receipt';
 const keyword = (url.searchParams.get('project_search') || '').toLowerCase();
 const items = [{id:1, project_name:'语音标注项目', project_code:'YY-001'}, {id:2, project_name:'图像审核项目',project_code:'TX-002'}].filter(row => !keyword || row.project_name.includes(keyword) || row.project_code.toLowerCase().includes(keyword)).map(row => ({...row, reference:'BANK-'+row.id, amount:'1000.00',received_on:'2026-11-13',status:'POSTED',source_kind:'BANK_RECEIPT',currency:'CNY',unallocated_amount:'0.00',field_access:fullFinanceAccess(resource)}));
 return new Response(JSON.stringify({items,count:items.length}), {headers:{'Content-Type':'application/json'}});
};
const { ReceiptLedger } = await import('../../features/settlement/FinanceLedgers');
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{padding:24}}><ReceiptLedger canRecord={false} canViewReceipts canViewReceivables /></main></AppProviders>);
