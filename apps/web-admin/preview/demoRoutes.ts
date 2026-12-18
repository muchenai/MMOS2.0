import { previewProjects } from '../../../tests/e2e/fixtures/preview/project-catalog';
import { nexerpPreviewResponses } from '../../../tests/e2e/fixtures/nexerp-preview';
import { nexerpRolloutResponses } from '../../../tests/e2e/fixtures/nexerp-rollout';
import {
  allFields,
  contract,
  employees,
  idAt,
  ids,
  isRow,
  readFields,
  reference,
  refName,
  sample,
  sampleUUID,
  type Row,
  type Shape,
} from './contractSamples';
import { operatingPreview, weeklyBillingSample } from './operations';
import { outputPreview } from './outputData';
import { demoAuthorization } from './demoAccess';
import { recruitRecord, recruitmentOptions } from './recruitment';
import { requirementCustomers, requirementSamples, requirementsPath } from './requirements';
import { projectMasterPath, projectMasterSamples } from './projectMaster';
import { seedProjectDetails } from './projectDetails';
import { demoProjectPeople, hrPeoplePath } from './projectManager';
import { acceptancePath, acceptanceStageMatches } from './acceptanceFixtures';

export const fixed = { ...nexerpRolloutResponses, ...nexerpPreviewResponses };
fixed['/api/v1/hr/recruitment-requests/options'] = recruitmentOptions;
fixed['/api/v1/iam/authorization/state'] = demoAuthorization;
const annotation = '/api/v1/annotation-projects/';
const hrDirectory = arrayOf(fixed[hrPeoplePath])?.filter(isRow) ?? [];
const pmDirectory = demoProjectPeople.map(person => {
  const template = hrDirectory.find(row => row.person_id === person.id) ?? hrDirectory[0];
  const row = { ...template, person_id: person.id, name: person.name, employee_no: person.employee_no,
    person_type: 'INTERNAL', status: person.status, employment_status: person.employment_status };
  const detail = fixed[hrPeoplePath + '/' + person.id];
  fixed[hrPeoplePath + '/' + person.id] = { ...(isRow(detail) ? detail : {}), ...row };
  return row;
});
fixed[hrPeoplePath] = withItems(fixed[hrPeoplePath], [...hrDirectory.filter(row => !pmDirectory.some(pm => pm.person_id === row.person_id)), ...pmDirectory]);
const existingRequirements = arrayOf(fixed[requirementsPath]) ?? [];
const requirementRows = [...requirementSamples, ...existingRequirements];
fixed[requirementsPath] = { count: requirementRows.length, items: requirementRows };
for (const row of requirementSamples) fixed[requirementsPath + '/' + row.id] = row;
const availableRequirements = requirementSamples.filter(row => row.status === 'AVAILABLE');
fixed[requirementsPath + '/available'] = { count: availableRequirements.length, items: availableRequirements };
fixed[requirementsPath + '/customer-options'] = {
  count: requirementCustomers.length,
  items: requirementCustomers.map(c => ({ id: c.id, label: c.code + ' · ' + c.name })),
};
const cap = fixed[annotation + 'capabilities'] as Row;
const readActions = [
  'annotation.read_personnel_schedule',
  'annotation.view_external_people',
  'annotation.view_bank_accounts',
  'annotation.view_cash_balance',
  'annotation.view_cash_journal',
  'annotation.view_part_time_settlements_all',
  'annotation.view_settlement_summary',
  'annotation.view_project_contract',
  'hr.view_onboarding_candidates',
  'hr.view_onboarding_cases',
  'hr.review_onboarding_materials',
  'hr.view_employmentcontract',
  'hr.change_employmentcontract',
  'hr.view_recruitment_requests',
  'hr.submit_recruitment_request',
  'hr.review_recruitment_request',
  'organization.manage_operating_calendar',
  'organization.view_work_locations',
  'iam.view_system_status',
  'integration.view_finance_approval',
  'integration.read_finance_approval',
  'annotation.view_customers',
  'annotation.edit_customer',
  'annotation.create_customer',
  'annotation.create_subproject',
  'annotation.assign_application_pm',
  'annotation.edit_project_basics',
  'annotation.update_project_progress',
  'annotation.view_acceptance_history',
  'annotation.create_settlement_invoice',
  'annotation.create_settlement_receipt',
  'annotation.view_available_requirements',
  'annotation.manage_operating_sources',
  'annotation.configure_output_person_types',
  'annotation.view_project_members',
  'annotation.direct_create_project',
  'annotation.manage_billing_applications',
  'annotation.manage_project_output_configuration',
  'annotation.view_project_output_configuration',
  'annotation.view_project_output',
  'annotation.manage_attendance_scope',
  'annotation.view_monthly_attendance',
  'annotation.submit_monthly_attendance',
  'annotation.review_monthly_attendance',
  'annotation.view_attendance_month_summary',
  'annotation.reconcile_attendance_duplicates',
  'annotation.allocate_settlement_receipt',
  'organization.create_department',
  'organization.change_department',
  'organization.create_position',
  'organization.change_position',
  'organization.manage_work_locations',
];
fixed[annotation + 'capabilities'] = {
  ...cap,
  operations: { ...(cap.operations as Row), ...Object.fromEntries(readActions.map((k) => [k, true])) },
  finance_access: true,
  flow_revision: 7,
  can_view_bank_accounts: true,
  can_view_settlement: true,
  can_edit_projects: true,
  can_manage_settlement: true,
  can_pmo_ordinary_initiate: true,
  can_record_receipt: true,
  can_view_own_project_notifications: true,
  manage_assignments: true,
  manage_position_costs: true,
  can_direct_create_project: true,
  contracts: { view: true, manage: true, view_contracts: true, view_contract_amount: true },
  position_costs: { view_position_costs: true, view_current_position_cost_summary: true },
  finance_fields: readFields,
};
fixed[annotation + 'operations/capabilities'] = {
  ...(fixed[annotation + 'operations/capabilities'] as Row),
  finance_access: true,
  can_manage_sources: true,
  can_manage_calendar: true,
  can_create_cash: true,
  can_manage_cash: true,
  can_allocate_cash: true,
  can_manage_external_rates: true,
  can_view_cash: true,
  can_view_cash_balance: true,
  can_view_bank_accounts: true,
  finance_fields: readFields,
};
export const masterProjects = [...previewProjects, ...projectMasterSamples].map(project => {
  const path = ['WAITING_TRIAL', 'TRIAL', 'QUOTING', 'ESTABLISHED', 'OPERATING', 'ACCEPTING']
    .filter(status => project.project_type !== 'SUBPROJECT' || !['WAITING_TRIAL', 'TRIAL', 'QUOTING'].includes(status));
  const stages = path.slice(0, path.indexOf(project.status) + 1);
  return { ...project, stage_history: stages.slice(1).map((to_status, index) => ({
    history_id: index + 1, from_status: stages[index], to_status,
  })) };
});
fixed[projectMasterPath] = { count: masterProjects.length, items: masterProjects };
for (const p of masterProjects)
  fixed[annotation + 'projects/' + p.project_id] = {
    ...p,
    can_view_history: true,
    can_view_acceptance: true,
    can_create_acceptance: true,
    can_view_trial: true,
    can_edit: true,
    can_edit_basics: true,
    can_update_progress: true,
    can_view_settlement_summary: true,
    can_view_settlement_invoice: true,
    can_view_settlement_receipt: true,
    can_view_settlement_receivable: true,
  };
const cliMeta = { request_id: 'DEMO-CLI', contract_version: '1' };
fixed['/api/v1/iam/cli/grants'] = { ok: true, data: { items: [] }, error: null, meta: cliMeta };
fixed['/api/v1/iam/cli/device-requests/' + sampleUUID + '/consent'] = {
  ok: true,
  data: {
    id: sampleUUID,
    status: 'EXPIRED',
    device_name: '本地示例设备',
    instance_id: 'DEMO',
    object_scope: 'LOCAL',
    verification_code: 'DEMO',
    scopes: [],
    expires_at: '2026-11-20T10:00:00Z',
  },
  error: null,
  meta: cliMeta,
};

// Empty read-only fixtures describe the previous preview. Populate the interactive
// version from the declared row model, and keep administrative empty states intact.
for (const path of [
  'finance/invoice-matters',
  'settlement/receivables',
  'billing-requests',
  'acceptances',
  'acceptances/project-options',
  'projects/12/quotation-amendments',
]) {
  delete fixed[annotation + path];
}
delete fixed['/api/v1/hr/personnel-changes'];
seedProjectDetails(fixed, masterProjects);
delete fixed['/api/v1/integrations/feishu/approvals'];
const previewRoot = annotation + 'operations/';
function weeklySample(i: number, anchor: string, model: string) {
  const p = previewProjects[i];
  const u = new URL(previewRoot + 'summary', 'http://localhost');
  u.search = new URLSearchParams({
    kind: 'week',
    selected_date: anchor,
    project_ids: String(p.project_id),
  }).toString();
  const summary = operatingPreview(u) as {
    totals: Record<string, { value: string }>;
    period: { start: string; end: string };
  };
  const base = sample(reference(model), {
    index: i,
    params: {},
    query: new URLSearchParams(),
  }) as Row;
  const billing = weeklyBillingSample(p.project_id, anchor)!;
  return {
    ...base,
    automatic_quantity: billing.automatic_quantity,
    quantity_unit: billing.quantity_unit,
    reference_unit: billing.reference_unit,
    ...(model === 'OperatingReportOut' ? { checked_quantity: billing.pricing_method === "计件" ? billing.automatic_quantity : '', subsidy: '0', extra_cost: '0' } : {}),
    lookups: { ...(isRow(base.lookups) ? base.lookups : {}), pricing_method: billing.pricing_method, unit_price: billing.unit_price },
    project_id: p.project_id,
    project_name: p.project_name,
    project_code: p.project_code,
    pm_id: 7 + ['林清', '周然', '沈晓'].indexOf(p.pm_name),
    pm_name: p.pm_name,
    week_start: summary.period.start,
    week_end: summary.period.end,
    output_value: summary.totals.value.value,
    total_cost: summary.totals.cost.value,
    profit: summary.totals.profit.value,
    profit_margin: summary.totals.margin.value,

    metrics: [],
    issues: [],
    scope_issues: [],
    calculation_detail: null,
    can_view_quote: true,
  };
}
const reports = previewProjects.map((_, i) => ({
  ...weeklySample(i, i === 3 || i === 4 ? '2026-11-13' : '2026-11-20', 'OperatingReportOut'),
  id: i + 1, calculation_status: 'SUCCEEDED', confirmation_status: 'CONFIRMED', audit: [], can_edit: true,
}));
const unsubmitted = [
  { index: 4, week: '2026-11-20', reasons: ['本周已登记产出，尚未提交周报'] },
  { index: 2, week: '2026-11-13', reasons: ['本周有试标记录', '该业务周尚未提交周报'] },
  { index: 0, week: '2026-11-13', reasons: ['本周已登记产出，尚未提交周报'] },
].map(({ index, week, reasons }) => ({
  ...weeklySample(index, week, 'OperatingUnsubmittedOut'), id: null,
  calculation_status: 'PREVIEW', confirmation_status: 'UNSUBMITTED', first_submitted_at: null,
  inclusion_reasons: reasons, can_create: true, is_backfill: week < '2026-11-20', warnings: [],
}));
fixed[previewRoot + 'unsubmitted'] = { total: unsubmitted.length, items: unsubmitted };
for (const row of unsubmitted) fixed[`${previewRoot}projects/${row.project_id}/weeks/${row.week_start}`] = row;
fixed[previewRoot + 'reports'] = { total: reports.length, items: reports };
for (const r of reports) fixed[previewRoot + 'reports/' + r.id] = r;

const pathParts = (path: string) => path.split('/');
export type Route = ReturnType<typeof compile>[number];
function compile() {
  return Object.entries(contract.paths)
    .flatMap(([path, methods]) =>
      Object.entries(methods).map(([method, op]) => {
        const parts = pathParts(path);
        const keys = parts.filter((p) => p.startsWith('{')).map((p) => p.slice(1, -1));
        const status = Object.keys(op.responses).find((k) => /^2\d\d$/.test(k)) ?? '200';
        const content = op.responses[status]?.content;
        const shape = content?.['application/json']?.schema;
        return {
          path,
          parts,
          method: method.toUpperCase(),
          keys,
          status: Number(status),
          shape,
          content,
          parameters: op.parameters ?? [],
        };
      }),
    )
    .sort((a, b) => a.keys.length - b.keys.length);
}
export const routes = compile();
export function match(method: string, pathname: string) {
  const parts = pathParts(pathname);
  for (const route of routes) {
    if (route.method !== method || parts.length !== route.parts.length) continue;
    const params: Record<string, string> = {};
    if (
      route.parts.every((v, i) => {
        if (!v.startsWith('{')) return v === parts[i];
        if (!parts[i]) return false;
        const param = route.parameters.find((p) => p.in === 'path' && p.name === v.slice(1, -1));
        if (param?.schema.type === 'integer' && !/^\d+$/.test(parts[i])) return false;
        params[v.slice(1, -1)] = decodeURIComponent(parts[i]);
        return true;
      })
    )
      return { route, params };
  }
}
export type Match = NonNullable<ReturnType<typeof match>>;
export function arrayOf(data: unknown): unknown[] | undefined {
  if (Array.isArray(data)) return data;
  if (isRow(data))
    for (const key of ['items', 'rows', 'records', 'results', 'locations'])
      if (Array.isArray(data[key])) return data[key];
}
export function withItems(data: unknown, rows: unknown[], total = rows.length) {
  if (Array.isArray(data)) return rows;
  if (!isRow(data)) return data;
  const key = ['items', 'rows', 'records', 'results', 'locations'].find((k) => Array.isArray(data[k]));
  return key
    ? {
        ...data,
        [key]: rows,
        ...('count' in data ? { count: total } : {}),
        ...('total' in data ? { total } : {}),
      }
    : data;
}
const indexes: Record<string, Set<string>> = {};
function remember(k: string, v: unknown) {
  if (typeof v === 'number' || (typeof v === 'string' && v.length < 100))
    (indexes[k] ??= new Set()).add(String(v));
}
function indexFixture(value: unknown) {
  if (Array.isArray(value)) {
    value.forEach(indexFixture);
    return;
  }
  if (!isRow(value)) return;
  for (const [k, v] of Object.entries(value)) {
    if (k.endsWith('_id')) remember(k, v);
    if (typeof v === 'object') indexFixture(v);
  }
}
for (const [p, v] of Object.entries(fixed)) {
  const found = match('GET', p);
  for (const [k, id] of Object.entries(found?.params ?? {})) remember(k, id);
  indexFixture(v);
}
const firstId = (key: string) => ids[key]?.[0] ?? 1;
export function sampleParams(route: Route) {
  if (route.path.includes('/projects/{project_id}/settlement/') && route.keys.length > 1) {
    for (const path of Object.keys(fixed)) {
      const found = match('GET', path);
      if (found?.route.path === route.path) return found.params;
    }
  }
  return Object.fromEntries(
    route.keys.map((k) => {
      const s = route.parameters.find((p) => p.name === k)?.schema;
      const choice =
        s?.enum?.[0] ?? [...(indexes[k] ?? [])].find((v) => s?.type !== 'integer' || /^\d+$/.test(v));
      return [
        k,
        String(
          choice ??
            (k === 'week_start'
              ? '2026-11-20'
              : k === 'action'
                ? 'transfer'
                : k === 'section'
                  ? 'overview'
                  : k === 'kind'
                    ? 'customer'
                    : k === 'project_type'
                      ? 'ORDINARY'
                      : s?.format === 'uuid'
                        ? sampleUUID
                        : firstId(k)),
        ),
      ];
    }),
  );
}
export const resolvePath = (template: string, params: Record<string, string>) =>
  template.replace(/\{([^}]+)\}/g, (_, key: string) => params[key] ?? '');
export function validIds(m: Match, known: (id: string) => boolean) {
  return m.route.keys.every((k) => {
    const value = m.params[k];
    const s = m.route.parameters.find((p) => p.name === k)?.schema;
    if (s?.type !== 'integer') return value.length <= 100;
    return (
      /^\d+$/.test(value) &&
      ((k === 'application_id' && m.route.path.includes('billing-applications')
        ? [1, 2, 3, ...(ids[k] ?? [])]
        : (ids[k] ?? [1, 2, 3])
      ).includes(Number(value)) ||
        indexes[k]?.has(value) ||
        known(value))
    );
  });
}

const allowedStatus: Record<string, string[]> = {
  CandidateDetail: ['TRAINING', 'PASSED', 'PENDING'],
  WorkLocationOut: ['IN_USE', 'IN_USE', 'PREPARING'],
  BankAccountOut: ['ACTIVE'],
  ContractRenewalDetail: ['PENDING'],
  FinanceApprovalRecordOut: ['APPROVED', 'PENDING', 'APPROVED'],
};
function polish(obj: unknown, model: string, index: number): unknown {
  if (!isRow(obj)) return obj;
  if (model === 'RecruitmentRequestOut') return recruitRecord(obj, index);
  if (model === 'ScheduleWorkspace')
    return {
      ...obj,
      fulltime: 2,
      interns: 1,
      confirm: 0,
      reviews: 0,
      projects: previewProjects.map((p, i) => ({
        id: p.project_id,
        name: p.project_name,
        project_code: p.project_code,
        pm_name: p.pm_name,
        pm_id: i === 1 ? 8 : 7,
        eligible_target: true,
        current: true,
        actions: ['request', 'extract', 'change'],
      })),
    };
  if (model === 'ScheduleCounts') return { ...obj, coordination: 0, confirm: 0, backfill: 0, returns: 0 };
  if (model === 'ScheduleRow') {
    const project = previewProjects[index % previewProjects.length];
    return {
      ...obj,
      key: 'person-' + (index + 7),
      person_id: index + 7,
      name: employees[index % employees.length],
      classification: index === 2 ? 'INTERN' : 'FULL_TIME',
      kind: 'PERSON',
      relation: 'OWN',
      status: 'ACTIVE',
      project_id: project.project_id,
      project_name: project.project_name,
      manager_id: index === 1 ? 8 : 7,
      manager_name: project.pm_name,
      action_project_id: project.project_id,
      action_pm_id: index === 1 ? 8 : 7,
      actions: index === 2 ? ['rest', 'transfer'] : ['publish', 'transfer', 'loan'],
      arrangement_id: null,
      case_id: null,
    };
  }
  const out = { ...obj };
  if ('error_code' in out) out.error_code = '';
  if ('error_count' in out) out.error_count = 0;
  if ('failure_reason' in out) out.failure_reason = '';
  if ('read_status' in out) out.read_status = 'SUCCEEDED';
  if (model === 'AttendanceMonthChangeOut')
    Object.assign(out, { status: 'APPLIED', error_code: '', error_count: 0 });

  if (allowedStatus[model] && 'status' in out)
    out.status = allowedStatus[model][index % allowedStatus[model].length];
  if ('field_access' in out) out.field_access = allFields;
  if ('employee_no' in out && 'name' in out) {
    out.name = employees[index % employees.length];
    out.employee_no = 'DEMO-E00' + (index + 7);
  }
  if ('employee_no' in out && 'employment_status' in out)
    Object.assign(out, { employment_status: 'EMPLOYED', person_type: 'EMPLOYEE' });
  if (model === 'CashEntryOut') {
    const i = index % 3;
    const incomes = [18600, 0, 0],
      expenses = [0, 9000, 200],
      starting = [125000, 143600, 134600];
    const closing = starting[i] + incomes[i] - expenses[i];
    const allocations = expenses[i] ? [{
      id: `22000000-0000-4000-8000-00000000000${i + 1}`,
      category: i === 1 ? '项目外协费' : '银行手续费',
      object_key: i === 1 ? '图像标注外协结算单' : '结算账户手续费回单',
      amount: expenses[i].toFixed(2), field_access: allFields,
    }] : [];
    Object.assign(out, {
      income: incomes[i].toFixed(2),
      expense: expenses[i].toFixed(2),
      purpose: ['BUSINESS', 'BUSINESS', 'BANK_FEE'][i],
      summary: ['语音质检项目首批回款', '图像标注外协款', '结算账户手续费'][i],
      payer: ['远川智能', '杭州交付中心', '演示银行'][i],
      account_label: '交付结算基本户',
      bank_account_id: 1,
      business_date: '2026-11-' + (21 + i),
      balance_before: starting[i].toFixed(2),
      balance: closing.toFixed(2),
      account_balance: closing.toFixed(2),
      balance_status: 'READY',
      inclusion_state: 'POSTED',
      status: 'ACTIVE',
      allocated_amount: expenses[i].toFixed(2),
      unallocated_amount: incomes[i].toFixed(2),
      allocation_status: allocations.length ? 'linked' : 'unlinked',
      allocations,
      history: [],
      source_kind: 'MANUAL',
      transaction_reference: 'DEMO-CASH-00' + (i + 1),
      original_entry_id: null,
      replacement_entry_id: null,
      transfer_id: null,
      transfer_status: null,
    });
  }
  if (model === 'CashBalanceOut')
    Object.assign(out, {
      opening_date: '2026-11-20',
      opening_amount: '125000.00',
      date_from: '2026-11-21',
      date_to: '2026-11-23',
      period_opening: '125000.00',
      period_income: '18600.00',
      period_expense: '9200.00',
      period_closing: '134400.00',
      current_balance: '134400.00',
      readiness: 'READY',
      pending_count: 0,
      trend: [
        { date: '2026-11-21', balance: '143600.00' },
        { date: '2026-11-22', balance: '134600.00' },
        { date: '2026-11-23', balance: '134400.00' },
      ],
    });
  if (model === 'SettlementReceivableOut') {
    const paid = [0, 18000, 12750][index % 3],
      amount = Number(out.amount);
    Object.assign(out, {
      received_amount: paid.toFixed(2),
      outstanding_amount: (amount - paid).toFixed(2),
      overdue_amount: '0.00',
      is_overdue: false,
      due_date: '2026-12-10',
    });
  }
  if (model === 'BankAccountOut')
    Object.assign(out, {
      opening_amount: '125000.00',
      period_income: '18600.00',
      period_expense: '9200.00',
      period_opening: '125000.00',
      period_closing: '134400.00',
      current_balance: '134400.00',
      actual_balance: '134400.00',
      difference: '0.00',
      currency: 'CNY',
    });
  return out;
}
function itemShape(shape: Shape): Shape | undefined {
  const s = reference(refName(shape)) ?? shape;
  return s.items ?? s.properties?.items?.items ?? s.properties?.rows?.items;
}
export function baseRead(m: Match, url: URL, savedPages: Record<string, unknown> = {}): unknown {
  const requested = url.pathname;
  const dynamic = outputPreview(url, m.params, savedPages) ?? operatingPreview(url, savedPages);
  if (dynamic !== undefined) return dynamic;
  const exact = fixed[requested];
  const shape = m.route.shape;
  if (!shape) return exact;
  const last = m.route.keys.at(-1) ?? '';
  const id = m.params[last];
  const i = id ? Math.max(0, (ids[last] ?? [1, 2, 3]).indexOf(Number(id))) : 0;
  const ctx = { index: i, params: m.params, query: url.searchParams };
  const model = refName(shape);
  const generated = sample(shape, ctx);
  if (exact !== undefined) {
    if (isRow(exact) && isRow(generated)) {
      const result = { ...generated, ...exact };
      const child = itemShape(shape);
      if (child && Array.isArray(result.items))
        result.items = result.items.map((row, index) => {
          if (!isRow(row)) return row;
          const defaults = sample(child, { ...ctx, index });
          const present = Object.fromEntries(Object.entries(row).filter(([, v]) => v !== undefined));
          const p = previewProjects.find((project) => project.project_id === row.project_id);
          const merged = { ...(isRow(defaults) ? defaults : {}), ...present };
          if (p && row.project_name && String(row.project_name).includes('合成'))
            merged.project_name = p.project_name;
          if (row.evidence_url === 'https://example.com/synthetic-evidence')
            merged.evidence_url = '/api/v1/integrations/files/1/preview';
          return merged;
        });
      return result;
    }
    return exact;
  }
  let data = polish(generated, model, i);
  const rows = arrayOf(data);
  if (rows) {
    const itemModel = refName(itemShape(shape) ?? {});
    const detail = routes.find(
      (r) =>
        r.method === 'GET' &&
        r.path.startsWith(m.route.path + '/{') &&
        r.parts.length === m.route.parts.length + 1,
    );
    data = withItems(
      data,
      rows.map((row, n) => {
        if (!isRow(row)) return row;
        const idKey = detail?.keys.at(-1);
        const rowId =
          idKey && idKey in row && typeof row[idKey] === 'string'
            ? (row[idKey] as string)
            : idKey
              ? idAt(idKey, n)
              : n + 1;
        const seeded =
          detail && idKey
            ? fixed[resolvePath(detail.path, { ...m.params, [idKey]: String(rowId) })]
            : undefined;
        return {
          ...(polish(row, itemModel, n) as Row),
          ...(idKey && row.id != null ? { id: typeof row.id === 'string' ? String(rowId) : rowId } : {}),
          ...(idKey && idKey in row ? { [idKey]: rowId } : {}),
          ...(isRow(seeded) ? seeded : {}),
        };
      }),
    );
  } else if (isRow(data) && m.route.parts.at(-1)?.startsWith('{') && id) {
    if (data.id != null) data.id = typeof data.id === 'number' ? Number(id) : id;
    if (data[last] != null) data[last] = typeof data[last] === 'number' ? Number(id) : id;
    const parent = requested.slice(0, requested.lastIndexOf('/'));
    const linked = arrayOf(fixed[parent])?.find((r) => isRow(r) && String(r[last] ?? r.id) === id);
    if (isRow(linked)) Object.assign(data, linked);
  }
  return data;
}
export function filterPage(data: unknown, url: URL, parameters: Route['parameters']) {
  const rows = arrayOf(data);
  if (!rows) return data;
  const q = url.searchParams;
  const projectFilters = url.pathname === projectMasterPath
    ? Object.entries({
        status: 'statuses', customer_id: 'customer_ids', pm_id: 'pm_ids', risk_level: 'risk_levels',
        confidentiality_level: 'confidentiality_levels', invoice_status: 'invoice_statuses', receipt_status: 'receipt_statuses',
      }).map(([field, plural]) => ({ field, values: [...q.getAll(field), ...q.getAll(plural)] }))
    : [];
  const filtered = rows.filter((row) => {
    if (!isRow(row)) return true;
    if (url.pathname.endsWith('/billing-requests') && q.has('billing_request_id') && String(row.id) !== q.get('billing_request_id')) return false;
    if (url.pathname.startsWith(annotation + 'settlement/')) {
      const term = q.get('project_search')?.trim().toLowerCase();
      if (term) {
        const owner = masterProjects.find(project => project.project_id === row.project_id);
        if (![row.project_name, owner?.project_code].some(value => String(value ?? '').toLowerCase().includes(term))) return false;
      }
      if (q.get('outstanding_only') === 'true' && Number(row.outstanding_amount) <= 0) return false;
    }
    if (url.pathname === acceptancePath && !acceptanceStageMatches(row.status, q.get('stage'))) return false;
    if (url.pathname === annotation + 'quotations' && q.get('stage')) {
      const stage = q.get('stage');
      if (stage === 'ACTIONABLE' ? !['WAITING_QUOTE','DRAFT','RETURNED'].includes(String(row.stage)) : row.stage !== stage) return false;
    }
    if (projectFilters.some(({ field, values }) => values.length && !values.includes(String(row[field])))) return false;
    if (url.pathname === requirementsPath + '/customer-options' && q.get('customer_id') && String(row.id) !== q.get('customer_id')) return false;
    if (url.pathname === previewRoot + 'reports' && q.get('has_issues') === 'true') {
      const detail = isRow(row.calculation_detail) ? row.calculation_detail : {};
      const hasIssues = [row.issues, row.scope_issues, detail.issues].some(items => Array.isArray(items) && items.length > 0);
      if (!hasIssues && row.calculation_status !== 'FAILED' && detail.status !== 'PARTIAL' && detail.status !== 'UNAVAILABLE') return false;
    }
    if (url.pathname.endsWith('/scheduling/rows')) {
      const view = q.get('view');
      if (view === 'intern' && row.classification !== 'INTERN') return false;
      if (view === 'fulltime' && row.classification !== 'FULL_TIME') return false;
      if (view === 'rests' && !['LEAVE', 'EXTRACT'].includes(String(row.kind))) return false;
      if (view === 'requests' && !['TRANSFER', 'SECONDMENT'].includes(String(row.kind))) return false;
      if (view === 'cases' && row.kind !== 'CASE') return false;
      if (view === 'history' && !row.arrangement_id) return false;
      const projectIds = [...q.getAll('project_ids'), ...q.getAll('project_id')].filter(Boolean);
      if (projectIds.length && !projectIds.includes(String(row.project_id))) return false;
      const managerIds = [...q.getAll('manager_ids'), ...q.getAll('manager_id')].filter(Boolean);
      if (managerIds.length && !managerIds.includes(String(row.manager_id))) return false;
      const statuses = [...q.getAll('statuses'), ...q.getAll('status')].filter(Boolean);
      if (statuses.length && !statuses.includes(String(row.status))) return false;
      const classifications = [...q.getAll('classifications'), ...q.getAll('classification')].filter(Boolean);
      if (classifications.length && !classifications.includes(String(row.classification ?? ''))) return false;
      const relations = [...q.getAll('relations'), ...q.getAll('relation')].filter(Boolean);
      if (relations.length && !relations.includes(String(row.relation ?? ''))) return false;
      const availabilities = [...q.getAll('availabilities'), ...q.getAll('availability')].filter(Boolean);
      if (availabilities.length) {
        const start = String(row.starts_on ?? '');
        const today = new Date().toISOString().slice(0, 10);
        if (!start || !availabilities.some(a => (a === 'now' ? start <= today : start > today))) return false;
      }
      const projectSearch = (q.get('project_search') ?? '').trim().toLowerCase();
      if (
        projectSearch &&
        ![row.project_name, row.project_code].some(
          value => typeof value === 'string' && value.toLowerCase().includes(projectSearch),
        )
      )
        return false;
      const abilityTags = q.getAll('ability_tags').map(v => v.trim().toLowerCase()).filter(Boolean);
      if (abilityTags.length) {
        const rowTags = Array.isArray(row.ability_tags)
          ? row.ability_tags.map(v => String(v).toLowerCase())
          : [];
        if (!rowTags.some(tag => abilityTags.includes(tag))) return false;
      }
      const educations = q.getAll('educations').map(v => v.trim().toLowerCase()).filter(Boolean);
      if (
        educations.length &&
        !educations.includes(String(row.education ?? '').trim().toLowerCase())
      )
        return false;
      const majors = [...q.getAll('majors'), ...q.getAll('major')].map(v => v.trim().toLowerCase()).filter(Boolean);
      if (majors.length) {
        const rowMajor = String(row.major ?? '').toLowerCase();
        if (!majors.some(term => rowMajor.includes(term))) return false;
      }
    }
    if (url.pathname.endsWith('/project-personnel')) {
      const projectIds = [...q.getAll('project_ids'), ...q.getAll('project_id')].filter(Boolean);
      if (projectIds.length && !projectIds.includes(String(row.project_id))) return false;
      const memberTypes = [...q.getAll('member_types'), ...q.getAll('member_type')].filter(Boolean);
      if (memberTypes.length && !memberTypes.includes(String(row.member_type ?? ''))) return false;
      const trainingStages = [...q.getAll('training_stages'), ...q.getAll('training_stage')].filter(Boolean);
      if (trainingStages.length && !trainingStages.includes(String(row.training_stage ?? ''))) return false;
      const anomalies = [...q.getAll('anomalies'), ...q.getAll('anomaly')].filter(Boolean);
      if (anomalies.length) {
        const rowAnomalies = Array.isArray(row.onboarding_anomalies) ? row.onboarding_anomalies.map(String) : [];
        if (!rowAnomalies.some(a => anomalies.includes(a))) return false;
      }
      const specialPlans = [...q.getAll('special_plans'), ...q.getAll('special_plan')].map(v => v.trim().toLowerCase()).filter(Boolean);
      if (specialPlans.length) {
        const rowPlans = Array.isArray(row.special_plans) ? row.special_plans.map(v => String(v).toLowerCase()) : [];
        if (!rowPlans.some(p => specialPlans.some(term => p.includes(term)))) return false;
      }
      const workTypes = [...q.getAll('work_types'), ...q.getAll('work_type')].map(v => v.trim().toLowerCase()).filter(Boolean);
      if (workTypes.length) {
        const rowWorkTypes = Array.isArray(row.work_types) ? row.work_types.map(v => String(v).toLowerCase()) : [];
        if (!rowWorkTypes.some(w => workTypes.some(term => w.includes(term)))) return false;
      }
    }
    for (const { name } of parameters) {
      const v = q.get(name);
      if (!v) continue;
      if (['search', 'keyword', 'q'].includes(name)) {
        const values = Object.values(row);
        if (url.pathname === acceptancePath && isRow(row.source)) values.push(...Object.values(row.source));
        if (url.pathname.endsWith('/invoice-matters') && Array.isArray(row.members))
          for (const member of row.members.filter(isRow)) values.push(...Object.values(member));
        if (!values.some(value => typeof value === 'string' && value.toLowerCase().includes(v.trim().toLowerCase()))) return false;
        continue;
      }
      if (
        (name.endsWith('_id') || ['status', 'person_type', 'approval_type', 'kind', 'month'].includes(name)) &&
        row[name] != null &&
        String(row[name]) !== v
      )
        return false;
      if (name === 'start' && typeof row.week_end === 'string' && row.week_end < v) return false;
      if (name === 'end' && typeof row.week_start === 'string' && row.week_start > v) return false;
    }
    return true;
  });
  const limit = Math.max(0, Number(q.get('limit') ?? q.get('page_size') ?? filtered.length));
  const offset = Math.max(0, Number(q.get('offset') ?? (Number(q.get('page') ?? 1) - 1) * limit));
  return withItems(data, filtered.slice(offset, offset + limit), filtered.length);
}
