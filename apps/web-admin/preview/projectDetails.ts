import { signing } from '../../../tests/e2e/fixtures/preview/project-catalog';
import { recruitRecord } from './recruitment';
import { memberPolicy } from './memberPolicy';
import { sample, reference, type Row } from './contractSamples';

const rolePeople = ['林清','周然','沈晓','陈宁','许安','宋言'].map((name,i) => ({
  id:7+i, name, employee_no:'DEMO-E'+String(7+i).padStart(3,'0'), employment_status:'ACTIVE', status:'ACTIVE',
}));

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
  const acceptances: Row[] = [];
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
    const agreement = { ...signing, quote_id:null,quote_round:null,latest_quote_status:null,has_newer_quote:false,signing_confirmation_result:signed?'已核对':'', project_id: id, state: signed ? 'CONFIRMED' : 'PENDING',
      aidp_project_id: 'DEMO-' + p.project_code, signing_confirmed_at: signed ? p.started_on + 'T09:00:00+08:00' : null,
      remarks: signed ? '客户已确认本批次交付标准和计价口径。' : '等待客户确认报价及交付范围。' };
    const children = projects.filter(child => child.parent?.project_id === id);
    const batches = accepted ? ['ACCEPTED','SUBMITTED'].map((status, index) => ({
      project_id:id, project_code:p.project_code, project_name:p.project_name, project_status:p.status,
      acceptance_id:20000+id*2+index, acceptance_no:p.project_code+'-A'+(index+1), sequence:index+1,
      title:p.project_name+' · 第'+(index+1)+'批', delivery_scope:'交付样本及抽检清单',
      quantity_description:'2,400 条有效样本', amount:'12000.00', status,
      recorded_by_name:p.pm_name, period_start:p.started_on, period_end:[p.ended_on,'2026-11-13'].sort()[0],
      confirmed_on:index?null:'2026-11-13', evidence_file_name:'交付抽检清单.pdf',
    })) : [];
    for (const batch of batches) fixed[root+'acceptances/'+batch.acceptance_id]=batch;
    acceptances.push(...batches);
    const ledger = {project_id:id,project_name:p.project_name,amount:'6000.00',currency:'CNY',status:'POSTED',evidence_file_id:1,version:1,allocations:[]};
    const invoices = accepted ? [{...ledger,id:30000+id,invoice_no:'DEMO-INV-'+id,issued_on:'2026-11-16'}] : [];
    const receipts = accepted ? [{...ledger,id:40000+id,reference:'DEMO-RCP-'+id,received_on:'2026-11-19',source_kind:'BANK_RECEIPT',unallocated_amount:'0.00'}] : [];
    for (const [kind, rows] of Object.entries({invoices,receipts})) {
      fixed[path+'/settlement/'+kind]={count:rows.length,items:rows};
      for (const row of rows) fixed[path+'/settlement/'+kind+'/'+row.id]=row;
    }
    fixed[path+'/settlement-summary']={ project_id:id,project_status:p.status,batches,accepted_amount:accepted?'12000.00':'0.00',
      invoiced_amount:accepted?'6000.00':'0.00',received_amount:accepted?'6000.00':'0.00',outstanding_amount:accepted?'6000.00':'0.00',
      overdue_amount:'0.00',unallocated_amount:'0.00',invoice_status:accepted?'PARTIAL':'UNINVOICED',receipt_status:accepted?'PARTIAL':'UNPAID' };
    fixed[path + '/children'] = {count: children.length, items: children};
    fixed[path] = { ...(fixed[path] as Row), ...contacts, ...rolesForProject, terminal: '桌面标注工作台', project_tag: p.business_type + ' · 双人复核',
      key_progress: ({ OPERATING: '本批次按日交付，质检组正在复核争议样本。', ACCEPTING: '已送验两批，正在整理客户反馈。', TRIAL: '首轮试标样本已发放，等待抽检反馈。', ESTABLISHED: '已完成启动准备，等待首批排班。', QUOTING: '试标已通过，正在核对计价范围。' } as Record<string,string>)[p.status],
      risk_level:(fixed[path] as Row).risk_level || (accepted ? '中' : '低'),
      remarks: '交付前抽检 10%，争议样本由项目经理与客户逐条确认。', management_document_url: documentUrl,
      acceptance_summary: accepted ? '两批送验，首批已确认、第二批待复核' : '尚未送验',
      invoice_status: accepted ? 'PARTIAL' : 'UNINVOICED', receipt_status: accepted ? 'PARTIAL' : 'UNPAID',
      signing_summary: agreement };
    fixed[path + '/personnel'] = people.map((name,i) => ({
      key: id + '-' + i, employee_no: 'DEMO-' + id + '-' + (i+1), name, position: roles[i], roles: [roles[i]],
      sources: i < 3 ? ['职责配置','项目成员'] : ['产出同步'], current_member: i !== 4,
      member_type: i === 3 ? 'EXTERNAL' : 'INTERNAL', identity_status: i === 3 ? 'VERIFIED' : null, work_types: [i < 2 ? '交付协调' : p.business_type],
      relation_review_state: i === 4 ? 'HISTORICAL' : 'NORMAL', first_work_date: p.started_on,
      last_work_date: [p.ended_on,'2026-11-23'].sort()[0], external_subject_id: null,
    }));
    fixed[path + '/customer-information'] = { ...contacts, project_id: id };
    fixed[path + '/signing'] = agreement;
    fixed[path + '/startup'] = { project_id: id, project_status: p.status, management_document_url: documentUrl, links: {}, missing_conditions: [] };
    fixed['/api/v1/integrations/project-groups/projects/' + id] = { state: 'SUCCEEDED', group_name: p.project_name + ' · 交付协作群', chat_id: '', reason: '本地模拟交付群', member_count: 5, verified_member_count: 5, excluded_member_count: 0 };
    fixed[root + 'operating-sources/' + id] = { project_id: id, project_name: p.project_name, project_code: p.project_code,
      pricing_method: '计件', approved_quote: signed ? { pricing_method:'计件', unit_price:'5.00' } : null,
      person_types:['兼职','外包'], person_type_options:['兼职','外包'].map(value=>({value,label:value,enabled:true})),
      pricing_methods:['计件','包时'], work_stages:['PRODUCTION','TRIAL'],
      rates:['外包','兼职'].map((person_type,i)=>({id:id*10+i,project_id:id,person_type,pricing_method:'计件',work_stage:'PRODUCTION',unit_rate:i?'1.80':'2.00',effective_from:p.started_on,version:1})), monthly_days:[] };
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
  const list = projects.map(p => ({ ...p, ...Object.fromEntries(['signing_summary','acceptance_summary','invoice_status','receipt_status','risk_level'].map(key => [key,(fixed[root+'projects/'+p.project_id] as Row)[key]])) }));
  fixed[root+'projects']={count:list.length,items:list};
  fixed[hiring]={items:requests,total:requests.length};
  fixed[root+'acceptances']={items:acceptances,count:acceptances.length};
}
