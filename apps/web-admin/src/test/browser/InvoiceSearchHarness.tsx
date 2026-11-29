/** Synthetic browser acceptance; no business data or mutations. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../financeFixtures';
import { EMPTY_CAPABILITIES } from '../../features/projects/permissions';
const access = fullFinanceAccess('invoice');
const original = window.fetch.bind(window);
window.fetch = async (input,init) => {
 const request=new Request(input,init); const url=new URL(request.url);
 if (!url.pathname.startsWith('/api/')) return original(input,init);
 if (url.pathname.endsWith('/invoices/summary')) return new Response(JSON.stringify({pending_amount:'1000.00',month_issued_amount:'2000.00',month_reversed_amount:'0.00',partial:false,as_of:'2026-11-13'}),{headers:{'Content-Type':'application/json'}});
 const keyword=(url.searchParams.get('search') || url.searchParams.get('project_search') || '').toLowerCase();
 const invoices=[{id:1,project_name:'语音标注项目',project_code:'YY-001'},{id:2,project_name:'图像审核项目',project_code:'TX-002'}].filter(row=>!keyword || row.project_name.includes(keyword) || row.project_code.toLowerCase().includes(keyword)).map(row=>({...row,invoice_no:'INV-'+row.id,issued_on:'2026-11-13',amount:'1000.00',status:'ISSUED',field_access:access}));
 const items=url.pathname.endsWith('/invoice-matters') ? [{key:'APPLICATION:1',source_type:'APPLICATION',source_id:1,customer_name:'合成客户',members:[{project_name:'语音标注项目',project_code:'YY-001',acceptance_no:'YS-001',field_access:access}],company_snapshot:{},total_amount:'1000.00',status:'PENDING',created_at:'2026-11-13T08:00:00Z',field_access:access}].filter(row => !keyword || [row.customer_name, ...row.members.flatMap(member => [member.project_name, member.project_code, member.acceptance_no])].some(value => value.toLowerCase().includes(keyword))) : invoices;
 return new Response(JSON.stringify({items,count:items.length,field_access:access}),{headers:{'Content-Type':'application/json'}});
};
const { InvoiceLedger } = await import('../../features/settlement/FinanceLedgers');
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{padding:24}}><InvoiceLedger canManage={false} capabilities={{...EMPTY_CAPABILITIES,finance_access:true,finance_fields:{invoice:access}}} /></main></AppProviders>);
