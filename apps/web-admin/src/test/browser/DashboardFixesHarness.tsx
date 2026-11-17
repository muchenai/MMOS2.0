/** Synthetic browser acceptance; never calls business services. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
let disabled = false;
const realFetch = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const request = new Request(input, init);
  const url = new URL(request.url);
  if (!url.pathname.startsWith('/api/')) return realFetch(input, init);
  let data: unknown;
  let status = 200;
  if (url.pathname.includes('operating-sources')) {
    data = { project_id: 42, can_manage: true, can_manage_external_rates: true, can_manage_month_days: false, approved_quote: { id: 1, pricing_method: '包月', unit_price: '3000' }, person_types: ['兼职'], pricing_methods: ['计件', '包时'], work_stages: ['PRODUCTION'], rates: [{ id: 1, project_id: 42, person_type: '兼职', work_stage: 'PRODUCTION', pricing_method: '计件', effective_from: '2026-11-01', unit_rate: '1.25', version: 1 }], monthly_days: [] };
  } else if (request.method === 'POST') {
    disabled = true;
    data = { detail: '客户已停用，请重新选择' };
    status = 422;
  } else {
    data = { count: disabled ? 0 : 1, items: disabled ? [] : [{ id: 7, label: 'CS · 合成客户' }] };
  }
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
};
const { ProjectPricingSettings } = await import('../../features/operations/ProjectPricingSettings');
const { default: RequirementCreate } = await import('../../pages/requirement-create');
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{ padding: 24 }}>
  {new URLSearchParams(location.search).has('requirement') ? <RequirementCreate navigate={() => {}} canViewList canViewCreatedRecord /> : <ProjectPricingSettings projectId={42} navigate={() => {}} />}
</main></AppProviders>);
