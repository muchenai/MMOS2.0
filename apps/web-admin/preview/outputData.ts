import { demoQuote, timeBillingValue } from './billingSamples';
import { previewProjects } from '../../../tests/e2e/fixtures/preview/project-catalog';
import { projectMasterSamples } from './projectMaster';
import { savedProjectManager } from './projectManager';
import { demoOutputCanonicalColumns, demoOutputSourceHeaders, demoOutputSourceMapping } from './outputSourceConfiguration';
import { isRow, type Row, reference, sample } from './contractSamples';

const base = '/api/v1/annotation-projects/';
const today = '2026-11-23';
const people = [
  { key: 'DEMO-E007', name: '林清', category: 'internal', role: '标注员' },
  { key: 'DEMO-E008', name: '周然', category: 'internal', role: '质检员' },
  { key: 'DEMO-X003', name: '顾禾', category: 'external', role: '协作标注员' },
];
const detailProjects = [...previewProjects, ...projectMasterSamples];
type Project = (typeof detailProjects)[number];
const source = (id: number) => 'DEMO-OUTPUT-' + id;
const page = <T>(items: T[]) => ({ items, count: items.length });
const metric = (n: number) => ({ value: String(Number(n.toFixed(2))), reason: '', partial: false });
function dateEnd(month: string) {
  return new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5)), 0)).toISOString().slice(0, 10);
}
function makeFacts(p: Project) {
  const result = [];
  const idx = (p.project_id - 12) % 5;
  const business = ['语音质检', '图像复核', '语料标注', '对话标注', '图像分割'][idx] ?? '数据复核';
  for (const month of ['2026-10', '2026-11']) {
    for (let day = 1; day <= Number(dateEnd(month).slice(-2)); day++) {
      const date = month + '-' + String(day).padStart(2, '0');
      const weekday = new Date(date + 'T12:00:00Z').getUTCDay();
      if (
        weekday === 0 ||
        weekday === 6 ||
        date > today ||
        date < p.started_on ||
        (p.ended_on && date > p.ended_on)
      )
        continue;
      for (const [i, person] of people.entries()) {
        const id = p.project_id * 100000 + Number(month.slice(-2)) * 1000 + day * 10 + i;
        const hours = i === 2 ? 4 : 8,
          quantity = hours * (9 + idx + i) + (day % 7);
        const pending = (day + i + idx) % 5 === 0;
        const fields = {
          日期: date,
          姓名: person.name,
          工号: person.key,
          人员类型: i === 2 ? '兼职' : '全职',
          项目标识: p.project_code,
          项目名称: p.project_name,
          工作类型: business,
          项目角色: person.role,
          备注: '已完成当日批次复核',
          出勤工时: String(hours),
          项目结算工时: String(hours - (i === 0 ? 1 : i === 2 ? 0.5 : 0)),
          产出量: String(quantity),
          有效产出量: String(quantity - 2),
          待确认量: String(pending ? quantity : 0),
          是否在项: '是',
          产出单位: '条',
        };
        result.push({
          id,
          project_id: p.project_id,
          person_key: person.key,
          employee_no: person.key,
          person_name: person.name,
          person_type: fields['人员类型'],
          person_category: person.category,
          person_category_reason: '',
          can_view_person: true,
          person_view_reason: '',
          work_date: date,
          work_type: business,
          subproject_identifier: '',
          record_kind: 'DETAIL',
          parent_record_key: '',
          confirmation_status: pending ? '待确认' : '已确认',
          normalized_fields: fields,
          missing_columns: [],
          source_record_key: 'DEMO-ROW-' + id,
          logical_source_id: source(p.project_id),
          quantity_unit: '条',
          effective_quantity: fields['有效产出量'],
          source_effective_quantity: fields['有效产出量'],
          effective_quantity_basis: 'SOURCE',
          updated_at: date + 'T18:00:00+08:00',
        });
      }
    }
  }
  return result.reverse();
}
type Fact = ReturnType<typeof makeFacts>[number];
const facts = new Map(detailProjects.map((p) => [p.project_id, makeFacts(p)]));
export function demoOutputRowsInPeriod(projectId: number, from: string, to: string) {
  return (facts.get(projectId) ?? []).filter(row => row.work_date >= from && row.work_date <= to);
}
const sum = (rows: Fact[], k: keyof Fact['normalized_fields']) =>
  rows.reduce((n, r) => n + Number(r.normalized_fields[k]), 0);
function summary(id: number, rows: Fact[]) {
  return {
    project_id: id,
    basis: 'DETAIL_ONLY',
    detail_count: rows.length,
    summary_count: 0,
    error_code: '',
    totals: {
      output_quantity: String(sum(rows, '产出量')),
      effective_quantity: String(sum(rows, '有效产出量')),
      attendance_hours: String(sum(rows, '出勤工时')),
      settlement_hours: String(sum(rows, '项目结算工时')),
      pending_quantity: String(sum(rows, '待确认量')),
    },
  };
}
function selected(id: number, q: URLSearchParams, person?: string, attendance = false, rows = facts.get(id) ?? []) {
  return rows.filter(
    (r) =>
      (!person || r.person_key === person) &&
      (!q.get('month') || r.work_date.startsWith(q.get('month')!)) &&
      (!q.get('date_from') || r.work_date >= q.get('date_from')!) &&
      (!q.get('date_to') || r.work_date <= q.get('date_to')!) &&
      (!q.get('person_scope') ||
        q.get('person_scope') === 'all' ||
        r.person_category === q.get('person_scope')) &&
      (attendance ||
        ((!q.get('confirmation_status') || r.confirmation_status === q.get('confirmation_status')) &&
          (!q.get('work_type') || r.work_type === q.get('work_type')) &&
          (!q.get('logical_source_id') || r.logical_source_id === q.get('logical_source_id')))),
  );
}
function effective(id: number, q: URLSearchParams) {
  const rows = selected(id, q, undefined, true);
  return people.flatMap((p, i) => {
    const own = rows.filter((r) => r.person_key === p.key);
    if (!own.length) return [];
    const stamp = own[0].updated_at;
    return [
      {
        id: id * 10 + i,
        row_id: id * 10 + i,
        submission_id: i + 1,
        person_key: p.key,
        name: p.name,
        employee_no: p.key,
        person_category: p.category,
        person_category_reason: '',
        role: p.role,
        values: { attendance_days: String(sum(own, '出勤工时') / 8) },
        source_snapshot: {},
        source_kind: 'SUBMISSION',
        actor_id: 7,
        actor_name: '林清',
        can_edit: true,
        edit_reason: '',
        effective_at: stamp,
        submitted_at: stamp,
        version: 1,
      },
    ];
  });
}
function metrics(p: Project, q: URLSearchParams, config: Row, rows: Fact[], latestSync: string | null) {
  const basis = config.quantity_basis;
  const requested = q.get('attendance_month') || q.get('month') || '';
  const month = /^\d{4}-(0[1-9]|1[0-2])$/.test(requested) ? requested : today.slice(0, 7);
  const quantity = basis === 'EFFECTIVE' ? '有效产出量' : '产出量';
  const attendanceQuery = new URLSearchParams({ month, person_scope: q.get('person_scope') || 'all' });
  const attendance = effective(p.project_id, attendanceQuery);
  const internal = rows.filter((r) => r.person_category === 'internal'),
    external = rows.filter((r) => r.person_category === 'external');
  const total = sum(rows, quantity),
    hours = sum(rows, '出勤工时');
  return {
    project_id: p.project_id,
    month,
    date_from: month + '-01',
    date_to: dateEnd(month),
    output: {
      metrics: {
        internal_output: metric(sum(internal, quantity)),
        external_output: metric(sum(external, quantity)),
        total_output: metric(total),
        internal_hours: metric(sum(internal, '出勤工时')),
        external_hours: metric(sum(external, '出勤工时')),
        efficiency: hours ? metric(total / hours) : { value: null, partial: false, reason: 'NO_DATA' },
      },
      basis: 'DETAIL_ONLY',
      quantity_basis: basis === 'EFFECTIVE' ? 'EFFECTIVE' : 'OUTPUT',
      detail_count: rows.length,
      summary_count: 0,
      people_count: new Set(rows.map((r) => r.person_key)).size,
      unknown_type_people: 0,
      unknown_type_rows: 0,
      source_status: config.status,
      logical_source_id: config.logical_source_id,
      confirmation_statuses: ['已确认', '待确认'],
      last_sync_status: config.collection_status,
      last_sync_at: latestSync,
      last_success_at: latestSync,
      coverage_from: rows.at(-1)?.work_date ?? null,
      coverage_to: rows[0]?.work_date ?? null,
      warnings: [],
      data_issue_count: 0,
      data_issue_summary: [],
      error_count: 0,
      can_sync: config.sync_ready,
      active_job: false,
    },
    attendance: {
      row_count: attendance.length,
      people_count: attendance.length,
      total_days: metric(attendance.reduce((n, r) => n + Number(r.values.attendance_days), 0)),
      latest_effective_at: attendance[0]?.effective_at ?? null,
      unknown_type_rows: 0,
    },
  };
}
function projectInfo(p: Project) {
  return {
    project_id: p.project_id,
    project_code: p.project_code,
    project_name: p.project_name,
    source_status: 'CONFIGURED',
    source_version: 1,
    logical_source_id: source(p.project_id),
    can_view_output: true,
    can_sync: true,
    can_bypass_backfill: true,
  };
}
function configuration(p: Project) {
  const columns = demoOutputSourceHeaders();
  const mapping = demoOutputSourceMapping();
  return {
    ...projectInfo(p),
    version: 1,
    kind: 'FILE',
    table_url: '',
    status: 'CONFIGURED',
    collection_status: 'SUCCEEDED',
    can_edit: true,
    sync_ready: true,
    resource_kind: 'FILE',
    document_id: '',
    table_id: '',
    view_id: '',
    file_id: 100000 + p.project_id,
    file_name: p.project_name + '产出明细.xlsx',
    sheet_name: '每日产出',
    field_mapping: mapping,
    present_columns: columns,
    missing_columns: demoOutputCanonicalColumns.filter(name => !columns.includes(mapping[name] ?? name)),
    required_columns: ['日期', '姓名', '项目名称', '工作类型', '出勤工时'],
    missing_required_columns: [],
    validated_at: today + 'T18:00:00+08:00',
    metric_version: 1,
    quantity_basis: 'OUTPUT',
    schema_error_code: '',
    schema_status: 'VALID',
  };
}
export function outputPreview(url: URL, params: Record<string, string>, pages: Record<string, unknown> = {}) {
  const path = url.pathname.slice(base.length),
    q = url.searchParams;
  if (!url.pathname.startsWith(base)) return;
  function projectSource(p: Project) {
    const saved = pages[base + 'projects/' + p.project_id + '/output-config'];
    return isRow(saved) ? saved : configuration(p);
  }
  function factProject(p: Project) {
    const config = projectSource(p);
    return { ...projectInfo(p), source_status: config.status, source_version: config.version,
      logical_source_id: config.logical_source_id, can_sync: config.sync_ready };
  }
  function savedJobs(p: Project) {
    const page = pages[base + 'projects/' + p.project_id + '/output-jobs'];
    return isRow(page) && Array.isArray(page.items)
      ? page.items.filter(isRow).filter(job => job.status === 'SUCCEEDED' && pages[base + 'output-jobs/' + job.id]) : [];
  }
  function sourceRows(p: Project, query: URLSearchParams, identity?: string, person?: string) {
    const seedId = source(p.project_id);
    const rows = facts.get(p.project_id) ?? [];
    // Historical facts keep their original source. A replacement only gains facts after a manual demo sync.
    const results = identity && identity !== seedId ? [] : selected(p.project_id, query, person);
    const jobs = savedJobs(p).filter(job => typeof job.logical_source_id === 'string' && job.logical_source_id !== seedId);
    for (const sourceId of new Set(jobs.map(job => String(job.logical_source_id)))) {
      if (identity && sourceId !== identity) continue;
      const ranges = jobs.filter(job => job.logical_source_id === sourceId);
      const synced = rows.filter(row => ranges.some(job => row.work_date >= String(job.date_from) && row.work_date <= String(job.date_to)));
      results.push(...selected(p.project_id, query, person, false, synced.map(row => ({ ...row, logical_source_id: sourceId }))));
    }
    return results.sort(
      (left, right) =>
        right.work_date.localeCompare(left.work_date) ||
        right.updated_at.localeCompare(left.updated_at) ||
        right.id - left.id,
    );
  }
  function lastSuccess(p: Project, config: Row) {
    const latest = savedJobs(p).find(job => job.logical_source_id === config.logical_source_id);
    return typeof latest?.finished_at === 'string' ? latest.finished_at
      : config.logical_source_id === source(p.project_id) ? today + 'T18:00:00+08:00' : null;
  }
  if (path === 'attendance/months/capabilities')
    return {
      can_read: true, can_submit: true, can_manage_scope: true, can_view_summary: true,
      can_reconcile_duplicates: true, default_owner_pm_id: previewProjects[0].pm_id,
      selectable_months: ['2026-11', '2026-10'],
      template_headers: ['员工编号*', '成员*', '员工类型\n（线上/线下）*', '出勤总天数*', '提成/绩效\n（特殊项目，非人事核算）', '项目负责人*', '项目编号*', '所在项目*', '其他额外发放金额\n（如有，请在I列备注）', '备注'],
    };
  if (path === 'output-projects') return page(detailProjects.map(factProject));
  if (path === 'output-sources')
    return page(detailProjects.filter(p => !q.get('state') || projectSource(p).status === q.get('state'))
      .map(p => ({ ...projectInfo(p), ...projectSource(p), pm_name: savedProjectManager(pages, p.project_id)?.pm_name ?? p.pm_name, pa_name: '陈宁' })));
  if (path === 'output-workspace') {
    const range = new URLSearchParams(q);
    range.set('date_from', q.get('date_from') || '2026-11-01');
    range.set('date_to', q.get('date_to') || today);
    const items = detailProjects.map((p) => {
      const config = projectSource(p);
      const rows = sourceRows(p, range, String(config.logical_source_id));
      return {
        ...factProject(p),
        customer_name: p.customer_name,
        pm_name: savedProjectManager(pages, p.project_id)?.pm_name ?? p.pm_name,
        can_view_source: true,
        can_edit_source: true,
        can_sync_permission: true,
        sync_ready: config.sync_ready,
        sync_status: config.collection_status,
        summary: summary(p.project_id, rows),
        incomplete_metrics: [],
        person_entry_count: new Set(rows.map((r) => r.person_key)).size,
        pending_quantity: String(sum(rows, '待确认量')),
        last_successful_collection_at: lastSuccess(p, config),
        latest_job: savedJobs(p).find(job => job.logical_source_id === config.logical_source_id) ?? null,
      };
    }).filter(row => (!q.get('source_status') || row.source_status === q.get('source_status')) &&
      (!q.get('sync_status') || row.sync_status === q.get('sync_status')));
    return {
      ...page(items),
      today,
      date_from: range.get('date_from'),
      date_to: range.get('date_to'),
      recent_date_from: '2026-11-09',
      runtime_health: {
        checked_at: today + 'T18:00:00+08:00',
        issues: [],
        source_failures: [],
        source_failure_count: 0,
      },
    };
  }
  const seeded = detailProjects.find((p) => p.project_id === Number(params.project_id));
  const storedProject = pages[base + 'projects/' + params.project_id];
  const p =
    seeded ??
    (isRow(storedProject) && typeof storedProject.project_name === 'string'
      ? {
          ...previewProjects[0],
          project_id: Number(params.project_id),
          project_name: storedProject.project_name,
          project_code: String(storedProject.project_code ?? ''),
        }
      : undefined);
  if (!p) return;
  if (path.startsWith('output-projects/'))
    return { ...factProject(p), today, recent_date_from: '2026-11-09', active_job: null };
  if (path.endsWith('/cost-profit')) return projectCosts(p.project_id, q);
  if (path.endsWith('/metrics')) {
    const config = projectSource(p);
    return metrics(p, q, config, sourceRows(p, q, String(config.logical_source_id)), lastSuccess(p, config));
  }
  if (path.endsWith('/output-config')) return configuration(p);
  if (path.endsWith('/output-summary')) return summary(p.project_id, sourceRows(p, q, String(projectSource(p).logical_source_id)));
  if (path.endsWith('/output-records') || path.includes('/output-people/'))
    return page(sourceRows(p, q, q.get('logical_source_id') ?? undefined, params.person_key));
  if (path.startsWith('attendance/projects/') && path.endsWith('/effective'))
    return page(effective(p.project_id, q));
  if (path.includes('/metrics/') && path.endsWith('issues')) {
    const model = path.endsWith('/data-issues') ? 'MetricDataIssuePage' : 'ProjectPersonTypeIssuePage';
    return { ...(sample(reference(model), { params, index: 0, query: q }) as Row), items: [], count: 0 };
  }
}

function outputBilling(row: Fact) {
  const hours = Number(row.normalized_fields['项目结算工时']);
  const output = Number(row.effective_quantity);
  const quote = demoQuote(row.project_id);
  const value = quote.method === '计件' ? output * quote.price : timeBillingValue(row.project_id, hours);
  const cost = row.person_category === 'external' ? output * 2 : Number(row.normalized_fields['出勤工时']) * 32;
  return { date: row.work_date, project: row.project_id, quantity: quote.method === '计件' ? output : hours,
    value: Math.round(value * 100), cost: Math.round(cost * 100) };
}

export function outputBillingEntries(projectId: number) {
  return (facts.get(projectId) ?? []).map(outputBilling);
}

export function projectCosts(projectId: number, q: URLSearchParams) {
  const records = selected(projectId,q);
  let internal = 0, external = 0, value = 0;
  const days = new Map<string, { value: number; cost: number }>();
  const rows = records.map(r => {
    const hours = Number(r.normalized_fields['出勤工时']);
    const quantity = Number(r.effective_quantity);
    const outsourced = r.person_category === 'external';
    const billing = outputBilling(r);
    const amount = billing.cost / 100;
    if (outsourced) external += amount;
    else internal += amount;
    value += billing.value / 100;
    const day = days.get(r.work_date) ?? { value: 0, cost: 0 };
    day.value += billing.value / 100;
    day.cost += amount;
    days.set(r.work_date, day);
    return { id:r.id, employee_no:r.employee_no, person_name:r.person_name, position_name:r.work_type,
      work_date:r.work_date, cost_month:r.work_date.slice(0,7), source_kind:r.person_category,
      amount:amount.toFixed(2), attendance_hours:String(hours), output_quantity:String(quantity),
      cost_quantity:String(outsourced ? quantity : hours), cost_pricing_method:outsourced ? '计件' : '包时',
      cost_quantity_unit:outsourced ? '条' : '小时', cost_unit_price:outsourced ? '2.00' : '32.00',
      hourly_cost:outsourced ? null : '32.00', external_rate:outsourced ? '2.00' : null, issues:[],
      cost_quantity_field:outsourced?'有效产出量':'出勤工时', additional_trial_cost:'0.00',trial_cost:'0.00',
      source_version:1,job_id:1,report_id:null,week_start:new Date(Date.parse(r.work_date) - ((new Date(r.work_date).getUTCDay()+2)%7)*86400000).toISOString().slice(0,10) };
  });
  const money = (v:number|null) => ({ value:v===null ? null : v.toFixed(2), complete:v!==null, permitted:true, confirmed:true, issues:[] });
  const cost=internal+external;
  const daily = [...days].sort(([a], [b]) => a.localeCompare(b)).map(([day, v]) => ({
    day, value: v.value.toFixed(2), cost: v.cost.toFixed(2), profit: (v.value - v.cost).toFixed(2) }));
  return { project_id:projectId, daily, rows, row_count:rows.length, offset:Number(q.get('offset')||0), limit:Number(q.get('limit')||20),
    can_view_details:true, amount_permissions:{cost:true,value:true,profit:true}, approved_settlement:{...money(0), subtotal:'0.00', record_count:0, pending_count:0, undated_count:0, undated_amount:'0.00', period_complete:true, currency:'CNY'},
    scope:q.has('date_from')?'custom':'all', date_from:q.get('date_from')??records.at(-1)?.work_date??null,
    date_to:q.get('date_to')??records[0]?.work_date??null, computed_at:today+'T18:00:00+08:00',missing_week_count:0,issues:[],
    output_readiness:{source_status:'CONFIGURED',sync_status:'SUCCEEDED',can_manage:true,can_sync:true,latest_job_id:1,latest_sync_at:today+'T18:00:00+08:00'},
    totals:{value:money(value),cost:money(cost),profit:money(value-cost),margin:{...money(null),value:value?((value-cost)/value).toFixed(6):null,complete:value>0}},
    components:{ internal_cost:money(internal), external_cost:money(external), subsidy:money(0),extra_cost:money(0),external_trial_cost:money(0) } };
}
