import { demoQuote, sampleMonthlyDays } from './billingSamples';
import { quotationFixture } from '../src/test/quotationFixture';
import { signing } from '../../../tests/e2e/fixtures/preview/project-catalog';
import { recruitRecord } from './recruitment';
import { memberPolicy } from './memberPolicy';
import { sample, reference, type Row } from './contractSamples';
import { acceptanceSummary, acceptanceStageCounts, canStartAcceptance, projectAcceptanceBatches } from './acceptanceFixtures';
import { finalizeSettlementLists, seedProjectSettlement } from './settlementFixtures';
import { demoProjectPeople as rolePeople } from './projectManager';

export function roleLabels(row: Row) {
  for (const role of ['pa','qa_lead']) {
    const ids = row[role+'_ids'];
    const people = rolePeople.filter(person => Array.isArray(ids) && ids.includes(person.id));
    row[role+'_people'] = people;
    row[role+'_name'] = people.map(person => person.name).join('、');
  }
  for (const role of ['deputy_pm','mentor_pm'])
    row[role+'_name'] = rolePeople.find(person => person.id === row[role+'_id'])?.name ?? '';
  return row;
}

type Project = { project_id: number; project_code: string; project_name: string; customer_name: string; pm_name: string; status: string; business_type: string; started_on: string; ended_on: string; parent?: { project_id?: number | null } | null };

export function seedProjectDetails(fixed: Record<string, unknown>, projects: Project[]) {
  const root = '/api/v1/annotation-projects/';
  const hiring = '/api/v1/hr/recruitment-requests';
  const requests: Row[] = [];
  const acceptances: ReturnType<typeof projectAcceptanceBatches> = [];
  const quotations: Row[] = [];
  for (const p of projects) {
    const id = p.project_id;
    const path = root + 'projects/' + id;
    const rolesForProject = roleLabels({pa_ids:[10],qa_lead_ids:[11],deputy_pm_id:null,mentor_pm_id:null});
    fixed[path+'/people-options'] = {count:rolePeople.length,items:rolePeople.map(p=>({id:p.id,label:p.name+' · '+p.employee_no}))};
    fixed[path + '/member-permissions'] = memberPolicy();
    const signed = ['OPERATING', 'ACCEPTING', 'ESTABLISHED'].includes(p.status);
    const accepted = p.status === 'ACCEPTING';
    const documentUrl = 'http://127.0.0.1:4175/demo-documents/' + id;
    const people = [p.pm_name, '陈宁', '许安', '顾禾', '宋言'];
    const roles = ['项目经理', '项目助理', '质检负责人', '协作标注员', '质检员'];
    const contacts = { customer_type: 'DIRECT', company_snapshot: { short_name: p.customer_name, full_name: p.customer_name + '有限公司' },
      customer_poc: [{id: 1, name: '唐悦'}], customer_pm: [{id: 2, name: '徐朗'}], resource_bp: [{id: 3, name: '周禾'}],
      customer_poc_ids: [1], customer_pm_ids: [2], resource_bp_ids: [3] };
    const billing = demoQuote(id);
    const submitted = signed || p.status === 'QUOTING';
    const detail = fixed[path] as Row;
    fixed[path + '/history'] ??= {
      project_origin: detail.project_origin ?? 'NATIVE', historical_import_metadata: detail.historical_import_metadata ?? {},
      application: null,
      statuses: (Array.isArray(detail.stage_history) ? detail.stage_history : []).map((stage, index) => ({
        ...stage, changed_by_id: 1, changed_by_name: '陈宁', reason: '',
        changed_at: new Date(Date.parse(String(detail.created_at)) + (index + 1) * 86400000).toISOString(),
      })),
      operations: [{ id, action: 'project.created', actor_id: 1, actor_name: '陈宁', before: {},
        after: { pm_id: detail.pm_id, pm_name: p.pm_name }, reason: '', created_at: detail.created_at }],
    };
    const quoteId = id === 12 ? 21 : 50000 + id;
    const stamp = (hour: string) => p.started_on + 'T' + hour + ':00+08:00';
    const source = {
      project_id: id, project_code: p.project_code, project_name: p.project_name,
      project_type: detail.project_type, customer_id: detail.customer_id, customer_name: p.customer_name,
      pm_id: detail.pm_id, pm_name: p.pm_name, requirement_id: detail.requirement_id ?? null,
      requirement_code: detail.requirement_code ?? null, requirement_name: detail.requirement_name ?? '',
      requirement_pricing_method: billing.method, initiation_id: null, initiation_status: null,
      trial_id: null, trial_status: '', trial_result: '', trial_result_revision: null, trial_result_revision_id: null,
    };
    const status = signed ? 'SUCCEEDED' : 'SUBMITTED';
    const capabilities = { ...quotationFixture.capabilities, can_review: submitted && !signed };
    const summary = { project_id: id, project_code: p.project_code, project_name: p.project_name,
      customer_name: p.customer_name, pm_name: p.pm_name, project_status: p.status, project_type: source.project_type,
      flow_revision: detail.flow_revision ?? 7, quote_id: submitted ? quoteId : null,
      pricing_method: submitted ? billing.method : null, unit_price: submitted ? billing.price.toFixed(2) : null,
      submitted_round_count: submitted ? 1 : 0, stage: submitted ? status : 'WAITING_QUOTE',
      updated_at: stamp(signed ? '09:00' : '08:30'), capabilities };
    const history = submitted ? [{ id: quoteId, round: 1, version: signed ? 3 : 2, status,
      pricing_method: summary.pricing_method, unit_price: summary.unit_price, previous_quote_id: null,
      submitted_at: stamp('08:30'), submitted_by_id: source.pm_id }] : [];
    const quote = submitted ? { ...quotationFixture, ...summary, source, source_type: source.project_type,
      status, version: history[0].version, created_by_id: source.pm_id, submitted_by_id: source.pm_id,
      created_at: stamp('08:00'), submitted_at: stamp('08:30'), profit_url: '',
      project_plan: p.project_name + '按批交付，质检通过后按有效数量结算。', theoretical_output: '',
      signing_confirmation_result: signed ? '已核对' : '', signing_confirmed_at: signed ? stamp('09:00') : null,
      aidp_project_id: signed ? 'DEMO-' + p.project_code : '', history,
      events: (signed ? ['CREATE','SUBMIT','APPROVE','SIGNING_CONFIRMED'] : ['CREATE','SUBMIT']).map((action,i) => ({
        id: quoteId * 10 + i, action, actor_id: i < 2 ? source.pm_id : 12,
        actor_name: i < 2 ? p.pm_name : '宋言', recorded_at: stamp(['08:00','08:30','08:45','09:00'][i]),
        reason: '', before: {}, after: {},
      })) } : null;
    if (quote) {
      fixed[root + 'quotations/' + quoteId] = quote;
      quotations.push(summary);
    }
    fixed[path + '/quotation-context'] = { project_id: id, source, latest_quote: quote, history,
      capabilities, eligible: p.status === 'QUOTING', blocked_reason: '', pricing_methods: ['计件','包时','包天','包月'],
      flow_revision: summary.flow_revision, commercial_workflow_version: detail.commercial_workflow_version ?? 2,
      requires_signing_confirmation: false };
    fixed[path + '/quotation-amendments'] = {count:0,items:[]};
    const quoteSummary = { quote_id: signed ? quoteId : null, quote_round: signed ? quote?.round ?? null : null,
      latest_quote_status: quote?.status ?? null, has_newer_quote: false,
      pricing_method: signed ? summary.pricing_method : null, unit_price: signed ? summary.unit_price : null };
    const agreement = { ...signing, quote_id:signed ? quoteId : null,quote_round:signed ? 1 : null,latest_quote_status:quote?.status ?? null,has_newer_quote:false,signing_confirmation_result:signed?'已核对':'', project_id: id, state: signed ? 'CONFIRMED' : 'PENDING',
      aidp_project_id: 'DEMO-' + p.project_code, signing_confirmed_at: signed ? p.started_on + 'T09:00:00+08:00' : null,
      remarks: signed ? '客户已确认本批次交付标准和计价口径。' : '等待客户确认报价及交付范围。' };
    const children = projects.filter(child => child.parent?.project_id === id);
    const batches = projectAcceptanceBatches(p, detail);
    for (const batch of batches) fixed[root+'acceptances/'+batch.acceptance_id]=batch;
    acceptances.push(...batches);
    seedProjectSettlement(fixed, p, batches);
    const settlement = fixed[path+'/settlement-summary'] as Row;
    fixed[path + '/children'] = {count: children.length, items: children};
    fixed[path] = { ...(fixed[path] as Row), ...contacts, ...rolesForProject, terminal: '桌面标注工作台', project_tag: p.business_type + ' · 双人复核',
      key_progress: ({ OPERATING: '本批次按日交付，质检组正在复核争议样本。', ACCEPTING: '已送验两批，正在整理客户反馈。', TRIAL: '首轮试标样本已发放，等待抽检反馈。', ESTABLISHED: '已完成启动准备，等待首批排班。', QUOTING: '试标已通过，正在核对计价范围。' } as Record<string,string>)[p.status],
      risk_level:(fixed[path] as Row).risk_level || (accepted ? '中' : '低'),
      remarks: '交付前抽检 10%，争议样本由项目经理与客户逐条确认。', management_document_url: documentUrl,
      acceptance_summary: acceptanceSummary(batches), can_create_acceptance: canStartAcceptance(detail),
      invoice_status: settlement.invoice_status, receipt_status: settlement.receipt_status,
      quotation_summary: quoteSummary, signing_summary: agreement };
    fixed[path + '/personnel'] = people.map((name,i) => {
      const employee = rolePeople.find(person => person.name === name);
      return {
        key: employee ? 'person:' + employee.id : id + '-' + i,
        employee_no: employee?.employee_no ?? 'DEMO-' + id + '-' + (i+1), name, position: roles[i], roles: [roles[i]],
        sources: i < 3 ? ['职责配置','项目成员'] : ['产出同步'], current_member: i !== 4,
        member_type: i === 3 ? 'EXTERNAL' : 'INTERNAL', identity_status: i === 3 ? 'VERIFIED' : null, work_types: [i < 2 ? '交付协调' : p.business_type],
        relation_review_state: i === 4 ? 'HISTORICAL' : 'NORMAL', first_work_date: p.started_on,
        last_work_date: [p.ended_on,'2026-11-23'].sort()[0], external_subject_id: null,
      };
    });
    fixed[path + '/customer-information'] = { ...contacts, project_id: id };
    fixed[path + '/signing'] = agreement;
    fixed[path + '/startup'] = { project_id: id, project_status: p.status, management_document_url: documentUrl, links: {}, missing_conditions: [] };
    fixed['/api/v1/integrations/project-groups/projects/' + id] = { state: 'SUCCEEDED', group_name: p.project_name + ' · 交付协作群', chat_id: '', reason: '本地模拟交付群', member_count: 5, verified_member_count: 5, excluded_member_count: 0 };
    fixed[root + 'operating-sources/' + id] = { project_id: id, project_name: p.project_name, project_code: p.project_code,
      pricing_method: billing.method, approved_quote: signed && quote ? { id: quote.quote_id, pricing_method:quote.pricing_method, unit_price:quote.unit_price } : null,
      person_types:['兼职','外包'], person_type_options:['兼职','外包'].map(value=>({value,label:value,enabled:true})),
      pricing_methods:['计件','包时'], work_stages:['PRODUCTION','TRIAL'],
      rates:['外包','兼职'].map((person_type,i)=>({id:id*10+i,project_id:id,person_type,pricing_method:'计件',work_stage:'PRODUCTION',unit_rate:i?'1.80':'2.00',effective_from:p.started_on,version:1})), monthly_days: billing.method === '包月' ? ['2026-10-01','2026-11-01'].map((month,i) => ({ id:id*10+i, project_id:id, month, required_days:String(sampleMonthlyDays), version:1 })) : [] };
    for (let i=0;i<2;i++) {
      const requestId = id === 12 ? i+1 : id === 13 && i === 0 ? 3 : 10000+id*2+i;
      const template = sample(reference('RecruitmentRequestOut'),{index:i,params:{},query:new URLSearchParams()}) as Row;
      const record = recruitRecord({...template,id:requestId,version:1},i);
      const position = i ? '交付质检员' : p.business_type + '专员';
      Object.assign(record,{project_id:id, ownership_name:p.project_name,applicant_name:p.pm_name,position_name:position,hr_name:'宋言',external_number:'DEMO-HR-'+requestId});
      Object.assign(record.form as Row,{ownership_id:id,project_overview:p.project_name+'分批交付增员'});
      fixed[hiring+'/'+requestId]=record;
      requests.push(record);
    }
  }
  const list = projects.map(p => ({ ...p, ...Object.fromEntries(['quotation_summary','signing_summary','acceptance_summary','invoice_status','receipt_status','risk_level'].map(key => [key,(fixed[root+'projects/'+p.project_id] as Row)[key]])) }));
  fixed[root+'projects']={count:list.length,items:list};
  const stages = Object.fromEntries(['WAITING_QUOTE','DRAFT','SUBMITTED','RETURNED','SUCCEEDED','LEGACY']
    .map(stage => [stage, quotations.filter(row => row.stage === stage).length]));
  fixed[root+'quotations'] = { items: quotations, count: quotations.length, summary: stages };
  fixed[hiring]={items:requests,total:requests.length};
  fixed[root+'acceptances']={items:acceptances,count:acceptances.length,summary:acceptanceStageCounts(acceptances)};
  const acceptanceProjects = projects.filter(project => canStartAcceptance(fixed[root + 'projects/' + project.project_id] as Row));
  fixed[root+'acceptances/project-options']={count:acceptanceProjects.length,items:acceptanceProjects.map(project=>({
    ...project,id:project.project_id,label:project.project_code+' · '+project.project_name,
  }))};
  finalizeSettlementLists(fixed, projects);
}
