import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { recruitmentOptions } from './recruitment';
import { requirementSamples, requirementsPath } from './requirements';
import { projectMasterPath, projectMasterSamples } from './projectMaster';
import { memberPolicy } from './memberPolicy';
import { roleLabels } from './projectDetails';
import { demoAdminPerson, canReassignDemoProject, eligibleProjectManager, hrPeoplePath, projectManagerPeople, projectManagerProjection, upgradeLegacyProjectPeople } from './projectManager';
import { refreshProjectManagerViews } from './projectManagerViews';
import { cashActivity, cashJournalPath, cashOverviewPath } from './cashJournal';
import { weeklyBillingSample } from './operations';
import { mutateAcceptance } from './acceptanceMutations';
import { registerDemoInvoiceReceipt } from './demoInvoiceReceipt';
import { demoOutputMappingPreview, demoOutputSourceOptions, demoSaveOutputConfiguration } from './outputSourceConfiguration';
import { demoOutputRowsInPeriod } from './outputData';
import { dirname } from 'node:path';
import { randomUUID } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import { refreshSettlementViews } from './settlementFixtures';
import { previewAccess } from './demoAccess';
import {
  arrayOf,
  baseRead,
  filterPage,
  fixed,
  masterProjects,
  match,
  resolvePath,
  routes,
  validIds,
  withItems,
  type Match,
} from './demoRoutes';
import { isRow, refName, reference, responseFor, sample, type Row } from './contractSamples';

type Reply = { status: number; body?: unknown; type?: string; headers?: Record<string, string> };
type Event = {
  id: number;
  action: string;
  request_id: string;
  created_at: string;
  actor_name: string;
  outcome: string;
};
type State = {
  outputFiles?: Record<number, Row>;
  next: number;
  pages: Record<string, unknown>;
  created: number[];
  repeats: Record<string, Reply>;
  events: Event[];
};
const empty = (): State => ({ next: 1001, pages: {}, created: [], repeats: {}, events: [] });
const timestamp = () => new Date().toISOString();
const failure = (status: number, detail: string): Reply => ({ status, body: { detail } });
const drafts = new Set(['create', 'copy-supplement']);
const settlementRoot = '/api/v1/annotation-projects/';
const globalInvoices = settlementRoot + 'settlement/invoices';
const globalReceipts = settlementRoot + 'settlement/receipts';

function updateSettlementViews(state: State) {
  const current = (path: string) => state.pages[path] ?? fixed[path];
  const inputs: Record<string, unknown> = {};
  for (const path of [projectMasterPath, settlementRoot + 'acceptances', globalInvoices, globalReceipts]) inputs[path] = current(path);
  for (const project of arrayOf(inputs[projectMasterPath]) ?? []) {
    if (!isRow(project)) continue;
    const path = projectMasterPath + '/' + project.project_id;
    inputs[path] = current(path);
    inputs[path + '/settlement-summary'] = current(path + '/settlement-summary');
  }
  // Derive project and finance views together. Retain only locally changed pages.
  const views = structuredClone(inputs);
  refreshSettlementViews(views);
  for (const [path, value] of Object.entries(views))
    if (!isDeepStrictEqual(value, current(path))) state.pages[path] = value;
}
function stage(action: string, body: Row, current: Row, pathname: string) {
  if (pathname.includes('/hr/recruitment-requests/')) {
    if (action === 'review') return body.decision === 'APPROVED' ? 'PENDING_ASSIGNMENT' : 'REJECTED';
    if (action === 'resubmit') return 'PENDING_REVIEW';
    if (action === 'reassign') return 'ACTIVE';
  }
  if (action === 'review' || action.endsWith('decision')) {
    const choice = String(body.decision ?? body.action ?? '');
    if (['APPROVE', 'APPROVED', 'AGREE', 'PASS', 'ACCEPT'].includes(choice)) return 'APPROVED';
    if (['RETURN', 'RETURNED'].includes(choice)) return 'RETURNED';
    if (['REJECT', 'REJECTED', 'DENY', 'REFUSE'].includes(choice)) return 'REJECTED';
  }
  const values: Record<string, string> = {
    approve: 'APPROVED',
    reject: 'REJECTED',
    submit: 'SUBMITTED',
    resubmit: 'SUBMITTED',
    cancel: 'CANCELED',
    withdraw: 'WITHDRAWN',
    unpublish: 'OFFLINE',
    relist: 'AVAILABLE',
    void: 'VOIDED',
    claim: 'CLAIMING',
    confirm: 'CONFIRMED',
    complete: 'COMPLETED',
    activate: 'ACTIVE',
    archive: 'ARCHIVED',
  };
  if (action === 'submit' && pathname.includes('/requirements/')) return 'AVAILABLE';
  return body.status ?? values[action] ?? current.status;
}
function safePayload(body: Row): Row {
  // Submitted business fields stay local. Credentials and raw upload bytes never enter the fixture store.
  return Object.fromEntries(
    Object.entries(body)
      .filter(
        ([k]) =>
          !/password|secret|token|authorization|credential|idempotency_key|request_key|^__proto__$|^constructor$|^prototype$/i.test(
            k,
          ),
      )
      .map(([k, v]) => [
        k,
        isRow(v) ? safePayload(v) : Array.isArray(v) ? v.map((x) => (isRow(x) ? safePayload(x) : x)) : v,
      ]),
  );
}
function pdf(): Buffer {
  const line = 'BT /F1 16 Tf 50 750 Td (MMOS - synthetic preview attachment) Tj ET';
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    '<< /Length ' + line.length + ' >>\nstream\n' + line + '\nendstream',
  ];
  let text = '%PDF-1.4\n';
  const offsets = [0];
  objects.forEach((o, i) => {
    offsets.push(text.length);
    text += i + 1 + ' 0 obj\n' + o + '\nendobj\n';
  });
  const start = text.length;
  text +=
    'xref\n0 6\n0000000000 65535 f \n' +
    offsets
      .slice(1)
      .map((n) => String(n).padStart(10, '0') + ' 00000 n \n')
      .join('') +
    'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' +
    start +
    '\n%%EOF\n';
  return Buffer.from(text, 'ascii');
}
const demoPdf = pdf();
function tableKey(rows: unknown[], param: string) {
  const row = rows.find(isRow);
  return row && param in row ? param : row && 'id' in row ? 'id' : param;
}
function mergeFields(base: Row, data: Row) {
  const form = isRow(data.form) ? data.form : {};
  return { ...base, ...form, ...data };
}

export class DemoStore {
  private state: State;
  constructor(private readonly file?: string) {
    this.state = file && existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')) as State) : empty();
    upgradeLegacyProjectPeople(this.state.pages, fixed[hrPeoplePath]);
    const saved = this.state.pages[requirementsPath];
    const master = this.state.pages[projectMasterPath];
    const projects = arrayOf(master);
    const repairHistory = (input: unknown) => {
      if (!isRow(input)) return input;
      let row = input;
      const summary = row.quotation_summary;
      if (isRow(summary) && summary.quote_id != null && !Object.hasOwn(summary, 'unit_price')) {
        const quotePath = '/api/v1/annotation-projects/quotations/' + summary.quote_id;
        const quote = this.state.pages[quotePath] ?? fixed[quotePath];
        if (isRow(quote) && quote.project_id === row.project_id && quote.status === 'SUCCEEDED') {
          row = { ...row, quotation_summary: { ...summary, unit_price: quote.unit_price, pricing_method: quote.pricing_method } };
        }
      }
      const seed = masterProjects.find(p => p.project_id === row.project_id && p.status === row.status);
      if (seed && row.pm_id === 1 && row.pm_name === seed.pm_name) row = { ...row, pm_id: seed.pm_id };
      if (seed && row.customer_id === 1 && row.customer_name === seed.customer_name) row = { ...row, customer_id: seed.customer_id };
      const history = row.stage_history;
      if (!seed || (history != null && !(Array.isArray(history) && history.every(h => isRow(h) && h.from_status === 'ACTIVE' && h.to_status === 'ACTIVE')))) return row;
      return { ...row, stage_history: seed.stage_history };
    };
    for (const project of masterProjects) {
      const path = projectMasterPath + '/' + project.project_id;
      if (Object.hasOwn(this.state.pages, path)) this.state.pages[path] = repairHistory(this.state.pages[path]);
    }
    if (projects) {
      const known = new Set(projects.filter(isRow).map(row => row.project_id));
      const additions = projectMasterSamples.filter(p => !known.has(p.project_id) && !Object.hasOwn(this.state.pages, projectMasterPath + '/' + p.project_id));
      this.state.pages[projectMasterPath] = withItems(master, [...projects, ...additions].map(repairHistory));
    }
    const rows = arrayOf(saved);
    if (rows) {
      const known = new Set(rows.filter(isRow).map(row => row.id));
      const additions = requirementSamples.filter(row => !known.has(row.id) && !Object.hasOwn(this.state.pages, requirementsPath + '/' + row.id));
      this.state.pages[requirementsPath] = withItems(saved, [...rows, ...additions]);
    }
  }
  private save(state: State) {
    if (this.file) {
      mkdirSync(dirname(this.file), { recursive: true });
      writeFileSync(this.file + '.tmp', JSON.stringify(state), 'utf8');
      renameSync(this.file + '.tmp', this.file);
    }
    this.state = state;
  }
  private read(m: Match, url: URL, state = this.state) {
    if (url.pathname === settlementRoot + 'options/people') {
      const people = projectManagerPeople(state.pages[hrPeoplePath] ?? fixed[hrPeoplePath], state.pages)
        .filter(eligibleProjectManager).sort((a, b) => a.person_id - b.person_id);
      return { count: people.length, items: people.map(person => ({ id: person.person_id, label: person.employee_no + ' · ' + person.name })) };
    }
    if (!Object.hasOwn(state.pages, url.pathname)) {
      return baseRead(m, url, state.pages);
    }
    let value = state.pages[url.pathname];
    const shape = m.route.shape;
    if (url.pathname.endsWith('/output-config') && isRow(value) && value.kind === 'FILE' && value.file_id === 1 &&
        isRow(value.field_mapping) && value.field_mapping['产出单位'] === '产出单位' &&
        Object.entries(value.field_mapping).every(([key, column]) => key === column || (key === '项目结算工时' && column === '结算时长'))) {
      // Earlier preview versions saved a copy of the generated fact columns as a mapping.
      const seed = baseRead(m, url, state.pages);
      if (isRow(seed)) value = { ...value, field_mapping: seed.field_mapping, present_columns: seed.present_columns,
        missing_columns: seed.missing_columns, required_columns: seed.required_columns, missing_required_columns: [] };
    }
    if (/\/operations\/(?:reports(?:\/\d+)?|unsubmitted|projects\/\d+\/weeks\/[\d-]+)$/.test(url.pathname) && isRow(value)) {
      // Older saved preview rows used an amount as the unit. Keep user-entered quantities.
      const repair = (row: unknown) => {
        if (!isRow(row) || !/^\d+(?:\.\d+)?$/.test(String(row.quantity_unit)) || typeof row.week_start !== 'string') return row;
        const billing = weeklyBillingSample(Number(row.project_id), row.week_start);
        if (!billing) return row;
        return { ...row, automatic_quantity: billing.automatic_quantity, quantity_unit: billing.quantity_unit,
          reference_unit: billing.reference_unit, lookups: { ...(isRow(row.lookups) ? row.lookups : {}), pricing_method: billing.pricing_method, unit_price: billing.unit_price } };
      };
      value = Array.isArray(value.items) ? { ...value, items: value.items.map(repair) } : repair(value);
    }
    return value === null || !shape
      ? value
      : responseFor(shape, value, { params: m.params, index: 0, query: url.searchParams });
  }
  dispatch(method: string, url: URL, input: Row = {}): Reply {
    const path = url.pathname;
    if (method === 'GET' && ['/api/v1/iam/feishu/login', '/api/v1/iam/feishu/callback'].includes(path))
      return { status: 302, headers: { Location: '/' } };
    const m = match(method, path);
    if (!m) return failure(404, '当前版本未定义此接口');
    if (!validIds(m, (id) => this.state.created.includes(Number(id)))) return failure(404, '演示记录不存在');
    if (method === 'POST' && m.route.path === projectMasterPath + '/{project_id}/output-config/source-options')
      return demoOutputSourceOptions(input);
    if (method === 'POST' && m.route.path === projectMasterPath + '/{project_id}/output-config/preview')
      return this.outputConfiguration(url, Number(m.params.project_id), input, this.state, 'preview');
    if (method === 'GET') {
      if (this.state.pages[path] === null) return failure(404, '演示记录已删除');
      if (/\/projects\/\d+\/settlement\/(?:invoices|receipts)\/\d+$/.test(path) && !(path in fixed) && !(path in this.state.pages))
        return failure(404, '此项目没有该笔结算记录');
      if (path.endsWith('/bank-imports/' + m.params.batch_id + '/source'))
        return {
          status: 200,
          type: 'text/csv; charset=utf-8',
          body: '\uFEFF日期,摘要,收入,支出\r\n2026-11-23,演示批次回款,18600,0\r\n',
        };
      if (!m.route.shape || m.route.shape.format === 'binary')
        return { status: 200, type: 'application/pdf', body: demoPdf };
      let data = projectManagerProjection(path, this.read(m, url), this.state.pages);
      if (path === '/api/v1/annotation-projects/trials') {
        const customer = url.searchParams.get('customer_id');
        const manager = url.searchParams.get('pm_id');
        const status = url.searchParams.get('project_status');
        if (customer || manager || status) {
          const projects = arrayOf(this.state.pages[projectMasterPath] ?? fixed[projectMasterPath]) ?? [];
          const byId = new Map(projects.filter(isRow).map(project => [project.project_id, project]));
          data = withItems(data, (arrayOf(data) ?? []).filter(isRow).filter(trial => {
            const project = byId.get(trial.project_id);
            return (!customer || String(project?.customer_id) === customer)
              && (!manager || String(project?.pm_id) === manager)
              && (!status || trial.project_status === status);
          }));
        }
      }
      if (m.route.path === projectMasterPath + '/{project_id}/startup' && isRow(data)) {
        const configPath = projectMasterPath + '/' + m.params.project_id + '/output-config';
        const config = this.read(match('GET', configPath)!, new URL(configPath, url));
        if (isRow(config) && Number(config.version) > 0) {
          const validated = config.status === 'CONFIGURED' && Boolean(config.validated_at);
          const link = { url: config.table_url, source_kind: config.kind, file_name: config.file_name,
            source_version: config.version, validated, submitted_at: config.validated_at, submitted_by_id: 1 };
          data = { ...data, links: { ...(isRow(data.links) ? data.links : {}), OUTPUT: link } };
        }
      }
      if (path.startsWith(projectMasterPath + '/filter-options/')) {
        const fields: Record<string, [string, string]> = {
          customer: ['customer_id', 'customer_name'], pm: ['pm_id', 'pm_name'],
          risk: ['risk_level', 'risk_level'], security: ['confidentiality_level', 'confidentiality_level'],
        };
        const pair = fields[m.params.kind];
        if (pair) {
          const projects = arrayOf(this.state.pages[projectMasterPath] ?? fixed[projectMasterPath]) ?? [];
          const options = new Map<string, string>();
          for (const row of projects) {
            if (isRow(row) && row[pair[0]] && row[pair[1]]) options.set(String(row[pair[0]]), String(row[pair[1]]));
          }
          data = withItems(data, Array.from(options, ([value, label]) => ({ value, label })));
        }
      }
      if (path === cashOverviewPath && isRow(data)) {
        const journalUrl = new URL(cashJournalPath, url);
        const journal = this.read(match('GET', cashJournalPath)!, journalUrl);
        const { totals } = cashActivity(arrayOf(journal) ?? [], url.searchParams);
        data = { ...data, ...totals, source_note: '实际收支按筛选范围内的有效日记账流水汇总，净额为收入减支出。' };
      } else if (path === cashJournalPath && url.searchParams.get('effective_only') === 'true') {
        const { entries } = cashActivity(arrayOf(data) ?? [], url.searchParams, url.searchParams.get('direction'));
        data = withItems(data, entries);
      }
      if (path === '/api/v1/audit/security-events' && this.state.events?.length)
        data = withItems(data, [...this.state.events, ...(arrayOf(data) ?? [])]);
      if (
        path === '/api/v1/annotation-projects/requirements/available' &&
        this.state.pages['/api/v1/annotation-projects/requirements']
      ) {
        const all = arrayOf(this.state.pages['/api/v1/annotation-projects/requirements']) ?? [];
        data = withItems(
          data,
          all.filter((row) => isRow(row) && row.status === 'AVAILABLE'),
        );
      }
      // Operating endpoints already perform their own filtering and pagination.
      const prefiltered =
        path.includes('/operations/') &&
        !path.endsWith('/reports') &&
        !path.endsWith('/unsubmitted') &&
        !(path in fixed);
      return { status: 200, body: previewAccess(path,prefiltered ? data : filterPage(data, url, m.route.parameters)) };
    }
    const key = input.idempotency_key ?? input.request_key;
    const retry = typeof key === 'string' && key ? method + ' ' + path + ' ' + key : undefined;
    if (retry && Object.hasOwn(this.state.repeats, retry)) return this.state.repeats[retry];
    const state = structuredClone(this.state);
    const response = this.apply(m, url, input, state);
    if (response.status < 300) {
      if (
        !/preview|preflight|diagnosis|lookup|options|recommendations|export/.test(path.split('/').at(-1) ?? '')
      ) {
        state.events ??= [];
        const n = state.events.length + 1;
        const event = {
          id: 100000 + n,
          action: method + ' ' + path,
          request_id: randomUUID(),
          created_at: timestamp(),
          actor_id: 1,
          target_user_id: null,
          target_user_name: '—',
          actor_name: '本地演示用户',
          outcome: 'SUCCESS',
        };
        state.events.unshift(event);
      }
      if (retry) state.repeats[retry] = response;
      this.save(state);
    }
    return response;
  }
  private outputConfiguration(url: URL, projectId: number, input: Row, state: State, action: 'preview' | 'save'): Reply {
    const path = projectMasterPath + '/' + projectId + '/output-config';
    const current = this.read(match('GET', path)!, new URL(path, url), state);
    if (!isRow(current)) return failure(404, '未找到项目产出来源');
    const file = typeof input.file_id === 'number' ? state.outputFiles?.[input.file_id] : undefined;
    const files = file ? new Map([[Number(input.file_id), file]]) : undefined;
    if (action === 'preview') return demoOutputMappingPreview(projectId, input, current, files);
    const reply = demoSaveOutputConfiguration(projectId, input, current, files);
    if (reply.status === 200) state.pages[path] = reply.body;
    return reply;
  }
  private apply(m: Match, url: URL, input: Row, state: State): Reply {
    const path = url.pathname,
      method = m.route.method;
    const action = path.split('/').at(-1) ?? '';
    if (method === 'PUT' && m.route.path === projectMasterPath + '/{project_id}/output-config')
      return this.outputConfiguration(url, Number(m.params.project_id), input, state, 'save');
    if (method === 'POST' && path === '/api/v1/integrations/files' && input.purpose === 'OUTPUT') {
      const file = input.file;
      const projectId = Number(input.project_id);
      if (!Number.isInteger(projectId) || projectId < 1 || !isRow(file) || typeof file.name !== 'string' || !/\.(csv|xlsx)$/i.test(file.name))
        return failure(422, '请选择本项目的 CSV 或 XLSX 产出文件');
      const id = state.next++;
      const uploaded = { file_id: id, original_name: file.name, content_type: String(file.type ?? ''), size: Number(file.size ?? 0), purpose: 'OUTPUT' };
      state.outputFiles ??= {};
      state.outputFiles[id] = { ...uploaded, project_id: projectId, status: 'READY' };
      state.created.push(id);
      return { status: 200, body: uploaded };
    }
    const clean = safePayload(input);
    const template = m.route.shape;
    const generated = template
      ? sample(template, { params: m.params, index: 0, query: url.searchParams })
      : undefined;
    const answer = (body: unknown): Reply => ({
      status: m.route.status,
      body: template
        ? responseFor(template, body, { params: m.params, index: 0, query: url.searchParams })
        : body,
    });
    if (/preview|preflight|diagnosis|lookup|options|recommendations|export/.test(action))
      return answer(generated);
    if (/^\/api\/v1\/(assistant\/|iam\/cli\/)/.test(path) || path.endsWith('/iam/logout')) {
      // Protocol demos issue no usable identities and cannot invoke a connected system.
      if (path.endsWith('/confirmation') && isRow(generated))
        state.pages[path] = {
          ...generated,
          ok: true,
          data: { id: m.params.plan_id, status: 'CONFIRMED', params: {}, bindings: {}, impact: {} },
        };
      return answer(state.pages[path] ?? generated);
    }
    const readAt = (p: string, found = match('GET', p)) =>
      found ? this.read(found, new URL(p, url), state) : undefined;
    if (method === 'POST' && m.route.path === projectMasterPath + '/{project_id}/reassign') {
      const projectId = Number(m.params.project_id);
      const projectPath = projectMasterPath + '/' + projectId;
      const before = readAt(projectPath);
      if (!isRow(before) || before.project_id !== projectId) return failure(404, '项目不存在');
      const reason = typeof input.reason === 'string' ? input.reason.trim() : '';
      if (!reason || Array.from(reason).length > 1000 || !Number.isSafeInteger(input.version) || Number(input.version) <= 0 ||
          !Number.isSafeInteger(input.pm_id) || Number(input.pm_id) <= 0 ||
          Object.keys(input).some(key => !['version', 'pm_id', 'reason'].includes(key)))
        return failure(422, '请选择新 PM，并填写 1 至 1000 字的改派原因');
      const person = projectManagerPeople(state.pages[hrPeoplePath] ?? fixed[hrPeoplePath], state.pages)
        .find(candidate => candidate.person_id === input.pm_id);
      if (!person) return failure(404, '未找到该人员');
      if (!eligibleProjectManager(person)) return failure(422, 'PM 须为有效且有员工编号的内部人员');
      const pm = { id: person.person_id, name: person.name, employee_no: person.employee_no,
        position: typeof person.position_name === 'string' ? person.position_name : undefined };
      if (!canReassignDemoProject(before)) return failure(409, '当前项目不可改派');
      if (input.version !== before.version) return failure(409, '记录已更新，请刷新后重试');
      if (pm.id === before.pm_id) return failure(422, '新 PM 与当前 PM 相同');
      const now = timestamp();
      const after = { ...before, pm_id: pm.id, pm_name: pm.name, version: Number(before.version) + 1, updated_at: now, can_reassign: true };
      state.pages[projectPath] = after;
      const list = readAt(projectMasterPath);
      state.pages[projectMasterPath] = withItems(list, (arrayOf(list) ?? []).map(row =>
        isRow(row) && row.project_id === projectId ? { ...row, pm_id: pm.id, pm_name: pm.name, version: after.version, updated_at: now } : row));
      if (isRow(before.parent) && before.parent.project_id) {
        const childrenPath = projectMasterPath + '/' + before.parent.project_id + '/children';
        const children = readAt(childrenPath);
        state.pages[childrenPath] = withItems(children, (arrayOf(children) ?? []).map(row =>
          isRow(row) && row.project_id === projectId ? { ...row, pm_name: pm.name } : row));
      }
      const historyPath = projectPath + '/history';
      const history = readAt(historyPath);
      if (isRow(history)) {
        const event = { id: state.next++, actor_id: demoAdminPerson.id, actor_name: demoAdminPerson.name, action: 'project.reassigned', reason, created_at: now,
          before: { pm_id: before.pm_id, pm_name: before.pm_name, version: before.version },
          after: { pm_id: after.pm_id, pm_name: after.pm_name, version: after.version } };
        state.pages[historyPath] = { ...history, operations: [...(Array.isArray(history.operations) ? history.operations : []), event] };
      }
      refreshProjectManagerViews(state.pages, before, after, pm);
      return answer(after);
    }
    if (method === 'POST' && m.route.path === globalInvoices + '/{invoice_id}/receipts') {
      const invoices = state.pages[globalInvoices] ?? fixed[globalInvoices];
      const rows = (arrayOf(invoices) ?? []).filter(isRow);
      const invoice = rows.find(row => row.id === Number(m.params.invoice_id));
      if (!invoice) return failure(404, '未找到对应发票');
      const accounts = clean.bank_account_id == null ? [] : arrayOf(readAt(settlementRoot + 'bank-accounts')) ?? [];
      const change = registerDemoInvoiceReceipt(invoice, { ...clean, idempotency_key: input.idempotency_key }, {
        today: new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()),
        cashEntryId: state.next,
        receiptId: state.next + 1 + (Array.isArray(invoice.allocations) ? invoice.allocations.length : 0),
        bankAccount: accounts.filter(isRow).find(account => account.id === clean.bank_account_id),
      });
      if (change.status !== 200) return failure(change.status, change.detail);
      if (!change.cashEntry) return answer(change.invoice);
      const cash = this.apply(match('POST', cashJournalPath)!, new URL(cashJournalPath, url), change.cashEntry, state);
      if (cash.status >= 400) return cash;
      const receiptIds = change.receipts.map(row => Number(row.id));
      state.created.push(...receiptIds);
      state.next = Math.max(state.next, ...receiptIds.map(id => id + 1));
      state.pages[globalInvoices] = withItems(invoices, rows.map(row => row.id === invoice.id ? change.invoice : row));
      const receipts = state.pages[globalReceipts] ?? fixed[globalReceipts];
      state.pages[globalReceipts] = withItems(receipts, [...change.receipts, ...(arrayOf(receipts) ?? [])]);
      updateSettlementViews(state);
      return answer(state.pages[globalInvoices + '/' + invoice.id] ?? change.invoice);
    }
    const acceptanceReply = mutateAcceptance(method, path, { ...clean, idempotency_key: input.idempotency_key }, state, readAt);
    if (acceptanceReply) {
      if (acceptanceReply.status >= 400 || !isRow(acceptanceReply.body)) return acceptanceReply;
      updateSettlementViews(state);
      return answer(state.pages[settlementRoot + 'acceptances/' + acceptanceReply.body.acceptance_id] ?? acceptanceReply.body);
    }
    if (method === 'PUT' && action === 'member-permissions') {
      const current = readAt(path);
      if (!isRow(current) || clean.version !== current.version) return failure(409, '权限已变化，请重新加载');
      const policy = memberPolicy();
      if (!isRow(clean.defaults) || !Array.isArray(clean.members)) return failure(422, '缺少角色或成员设置');
      for (const role of ['PA','QA'] as const) {
        const requested = clean.defaults[role];
        if (!Array.isArray(requested)) return failure(422, '缺少默认权限');
        policy.defaults[role] = policy.actions.filter(a => (a.key === 'project_read' || requested.includes(a.key)) && (role === 'PA' || a.kind === 'read')).map(a => a.key);
      }
      for (const member of policy.members) {
        const draft = clean.members.find(row => isRow(row) && row.person_id === member.person_id);
        const overrides = isRow(draft) && isRow(draft.overrides) ? draft.overrides : {};
        const allowed = policy.actions.filter(a => member.roles.includes('PA') || a.qa_allowed);
        member.overrides = Object.fromEntries(allowed.filter(a => a.key !== 'project_read' && typeof overrides[a.key] === 'boolean').map(a => [a.key,overrides[a.key]]));
        member.effective = allowed.filter(a => a.key === 'project_read' || (overrides[a.key] ?? policy.defaults[member.roles[0]].includes(a.key))).map(a => a.key);
      }
      policy.version = Number(current.version) + 1;
      state.pages[path] = policy;
      return answer(policy);
    }
    if (path === '/api/v1/hr/recruitment-requests/assign') {
      const group = path.slice(0, path.lastIndexOf('/')),
        list = readAt(group),
        rows = arrayOf(list) ?? [];
      const hr = recruitmentOptions.hr_people.find((person) => person.id === clean.hr_person_id);
      const results = (Array.isArray(clean.items) ? clean.items : []).filter(isRow).map((item) => {
        const idx = rows.findIndex((r) => isRow(r) && r.id === item.id);
        const row = rows[idx];
        if (!isRow(row) || !hr || row.version !== item.version || row.status !== 'PENDING_ASSIGNMENT')
          return { id: item.id, success: false, error: '人员或记录状态已变化', request: null };
        const updated = {
          ...row,
          status: 'ACTIVE',
          hr_person_id: hr.id,
          hr_name: hr.name,
          version: Number(row.version) + 1,
          assignment_version: Number(row.assignment_version ?? 0) + 1,
          capabilities: {
            ...(isRow(row.capabilities) ? row.capabilities : {}),
            can_assign: false,
            can_reassign: true,
          },
        };
        rows[idx] = updated;
        state.pages[group + '/' + item.id] = updated;
        return { id: item.id, success: true, error: '', request: updated };
      });
      state.pages[group] = withItems(list, rows);
      return answer({ batch_id: state.next++, results });
    }
    if (path.startsWith('/api/v1/annotation-projects/scheduling/actions/')) {
      const group = path.split('/actions/')[0],
        page = readAt(group + '/rows'),
        members = arrayOf(page) ?? [];
      const statusMap: Record<string, string> = {
        publish: 'PUBLISHED',
        release_date: 'PUBLISHED',
        withdraw: 'WITHDRAWN',
        transfer: 'PENDING',
        loan: 'PENDING',
        rest: 'CONFIRMED',
        claim: 'CLAIMED',
        cancel_rest: 'CANCELLED',
        cancel_claim: 'CANCELLED',
        edit_transfer: 'PENDING',
        cancel_transfer: 'CANCELLED',
        cancel_loan: 'CANCELLED',
        return: 'RETURNED',
        backfill_transfer: 'PENDING',
        backfill_loan: 'PENDING',
      };
      const outcomes = (Array.isArray(clean.rows) ? clean.rows : []).filter(isRow).map((command) => {
        const ix = members.findIndex((r) => isRow(r) && r.person_id === command.person_id),
          row = members[ix];
        if (!isRow(row) || Number(command.version) !== row.version)
          return {
            person_id: command.person_id,
            status: 'FAILED',
            error_code: 'VERSION_CONFLICT',
            version: isRow(row) ? row.version : 0,
          };
        const status = action.startsWith('decide_')
          ? command.approved
            ? 'CONFIRMED'
            : 'REJECTED'
          : statusMap[action];
        if (!status)
          return {
            person_id: row.person_id,
            status: 'FAILED',
            error_code: 'UNKNOWN_ACTION',
            version: row.version,
          };
        const kind = action.includes('loan')
          ? 'SECONDMENT'
          : action.includes('transfer')
            ? 'TRANSFER'
            : action === 'publish'
              ? 'RELEASE'
              : action === 'rest'
                ? 'LEAVE'
                : row.kind;
        const nextActions =
          status === 'PENDING'
            ? kind === 'TRANSFER'
              ? ['decide_transfer', 'cancel_transfer']
              : ['decide_loan', 'cancel_loan']
            : status === 'PUBLISHED'
              ? ['withdraw', 'release_date', 'transfer', 'loan']
              : ['publish', 'transfer', 'loan'];
        const version = Number(row.version) + 1;
        members[ix] = {
          ...row,
          kind,
          status,
          version,
          actions: nextActions,
          arrangement_id: row.arrangement_id ?? state.next++,
          reason: command.reason ?? row.reason,
          starts_on: command.starts_on ?? row.starts_on,
          ends_on: command.ends_on ?? row.ends_on,
          action_project_id: command.new_project_id ?? row.action_project_id,
        };
        return { person_id: row.person_id, status: 'SUCCEEDED', error_code: '', version };
      });
      state.pages[group + '/rows'] = withItems(page, members);
      const confirm = members.filter((r) => isRow(r) && r.status === 'PENDING').length;
      for (const name of ['workspace', 'todo-counts']) {
        const p = group + '/' + name,
          prev = readAt(p);
        if (isRow(prev)) state.pages[p] = { ...prev, confirm };
      }
      return answer(outcomes);
    }
    const model = refName(template ?? {});
    if (model === 'OutputJobOut' && action === 'output-sync-requests' && isRow(generated)) {
      const projectPath = path.slice(0, path.lastIndexOf('/'));
      const configPath = projectPath + '/output-config';
      const config = readAt(configPath);
      if (!isRow(config) || !config.sync_ready) return failure(422, '请先配置并校验产出来源');
      if (input.version !== undefined && input.version !== config.version) return failure(409, '产出来源已更新，请刷新后重试');
      const group = projectPath + '/output-jobs';
      const list = readAt(group),
        id = state.next++;
      const project = readAt(projectPath);
      const dateFrom = String(input.date_from ?? generated.date_from);
      const dateTo = String(input.date_to ?? generated.date_to);
      const rowCount = demoOutputRowsInPeriod(Number(m.params.project_id), dateFrom, dateTo).length;
      const job = {
        ...generated,
        id,
        project_id: Number(m.params.project_id),
        project_name: isRow(project) ? project.project_name : generated.project_name,
        source_version: config.version,
        logical_source_id: config.logical_source_id,
        date_from: dateFrom,
        date_to: dateTo,
        status: 'SUCCEEDED',
        dispatch_status: 'SUCCEEDED',
        processed_count: rowCount,
        updated_count: rowCount,
        error_count: 0,
        error_code: '',
        error_message: '',
        finished_at: timestamp(),
        version: 1,
      };
      state.created.push(id);
      state.pages['/api/v1/annotation-projects/output-jobs/' + id] = { job, diagnostics:[], error_count:0, errors:[], schema_attempts:[] };
      state.pages[group] = withItems(list, [job, ...(arrayOf(list) ?? [])]);
      state.pages[configPath] = { ...config, collection_status: 'SUCCEEDED' };
      return answer(job);
    }
    if (
      (model === 'MonthDaysOut' || model === 'ExternalRateOut') &&
      path.includes('/operating-sources/') &&
      isRow(generated)
    ) {
      const target = path.slice(0, path.lastIndexOf('/')),
        current = readAt(target);
      if (isRow(current)) {
        const key = model === 'MonthDaysOut' ? 'monthly_days' : 'rates';
        const rows: unknown[] = Array.isArray(current[key]) ? current[key] : [];
        const fields =
          key === 'monthly_days'
            ? ['month']
            : ['effective_from', 'person_type', 'pricing_method', 'work_stage'];
        const index = rows.findIndex((r) => isRow(r) && fields.every((k) => r[k] === clean[k]));
        const old = rows[index];
        if (isRow(old) && input.version !== undefined && Number(input.version) !== old.version)
          return failure(409, '配置已更新，请刷新后重试');
        const id = isRow(old) ? old.id : state.next++;
        const updated = {
          ...generated,
          ...clean,
          id,
          project_id: Number(m.params.project_id),
          version: isRow(old) ? Number(old.version) + 1 : 1,
        };
        const items = [...rows];
        if (index >= 0) items[index] = updated;
        else items.unshift(updated);
        state.pages[target] = {
          ...current,
          [key]: items,
          source_version: Number(current.source_version ?? 0) + 1,
        };
        return answer(updated);
      }
    }
    const own = match('GET', path);
    const ownData = own && this.read(own, url, state);
    const ownList = arrayOf(ownData);
    let dynamicIndex = m.route.parts.findLastIndex((p) => p.startsWith('{'));
    // A nested command can return its owning entity (for example the cash
    // entry when editing an allocation). Use that entity's ID and list.
    if (!own && model) {
      for (let i = dynamicIndex; i >= 3; i--) {
        if (!m.route.parts[i].startsWith('{')) continue;
        const ancestor = path
          .split('/')
          .slice(0, i + 1)
          .join('/');
        if (refName(match('GET', ancestor)?.route.shape ?? {}) === model) {
          dynamicIndex = i;
          break;
        }
      }
    }
    let detailPath =
      dynamicIndex >= 0
        ? path
            .split('/')
            .slice(0, dynamicIndex + 1)
            .join('/')
        : '';
    let detailMatch = detailPath ? match('GET', detailPath) : undefined;
    // Find the collection of the affected record. Singleton configuration and
    // action endpoints retain their exact GET representation when there is one.
    let collectionPath = ownList ? path : detailPath.slice(0, detailPath.lastIndexOf('/'));
    let collectionMatch = collectionPath ? match('GET', collectionPath) : undefined;
    const prefix = path.slice(0, path.lastIndexOf('/'));
    const prefixMatch = match('GET', prefix);
    if (
      !own &&
      prefixMatch &&
      prefix !== detailPath &&
      template &&
      refName(template) &&
      refName(prefixMatch.route.shape ?? {}) === refName(template)
    ) {
      const current = readAt(prefix, prefixMatch);
      if (isRow(current)) {
        if (input.version !== undefined && current.version !== input.version)
          return failure(409, '演示记录已更新，请刷新后重试');
        const changed = mergeFields(current, clean);
        if (typeof current.version === 'number') changed.version = current.version + 1;
        state.pages[prefix] = changed;
        return answer(changed);
      }
    }
    const parentAction =
      /^(review|submit|assign|reassign|withdraw|approve|reject|cancel|return|confirm|complete|resubmit|activate|archive|void|claim|relist|unpublish|read|retry|decision)(-|$)/.test(
        action,
      );
    if (
      !own &&
      path !== detailPath &&
      detailMatch &&
      !parentAction &&
      refName(template ?? {}) !== refName(detailMatch.route.shape ?? {})
    ) {
      detailMatch = undefined;
      detailPath = '';
      collectionMatch = undefined;
      collectionPath = '';
    }
    let collection = ownList ? ownData : readAt(collectionPath, collectionMatch);
    let rows = arrayOf(collection);
    let param = m.route.parts[dynamicIndex]?.slice(1, -1) ?? 'id';
    let identity = m.params[param];
    const create = method === 'POST' && (ownList !== undefined || drafts.has(action));
    if (create) {
      identity = String(state.next++);
      state.created.push(Number(identity));
      const child = routes.find(
        (r) =>
          r.method === 'GET' &&
          r.parts.length === m.route.parts.length + 1 &&
          r.path.startsWith(m.route.path + '/{'),
      );
      param = child?.keys.at(-1) ?? 'id';
      detailPath = path + '/' + identity;
      detailMatch = match('GET', detailPath);
      collectionPath = path;
      collectionMatch = own;
      collection = ownData;
      rows = ownList;
    }
    const key = tableKey(rows ?? [], param);
    const index = rows?.findIndex((r) => isRow(r) && String(r[key]) === identity) ?? -1;
    const fromRow = index >= 0 && rows && isRow(rows[index]) ? rows[index] : {};
    const original = own && !ownList && method !== 'POST' ? ownData : readAt(detailPath, detailMatch);
    const current: Row = {
      ...(isRow(generated) ? generated : {}),
      ...(isRow(original) ? original : {}),
      ...fromRow,
    };
    const expected = input.expected_version ?? input.version;
    if (
      !create &&
      expected !== undefined &&
      typeof current.version === 'number' &&
      Number(expected) !== current.version
    )
      return failure(409, '演示记录已更新，请刷新后重试');
    const updated: Row = mergeFields(current, clean);
    if (method === 'PATCH' && m.route.path === projectMasterPath + '/{project_id}') {
      // The list projection can have fewer role details than the authoritative project.
      if (isRow(original)) {
        for (const field of ['pa_ids','qa_lead_ids','deputy_pm_id','mentor_pm_id'])
          updated[field] = Object.hasOwn(clean,field) ? clean[field] : original[field];
      }
      roleLabels(updated);
    }
    if (create && path === '/api/v1/annotation-projects/operations/reports') {
      const previewsPath = path.replace(/reports$/, 'unsubmitted');
      const previews = readAt(previewsPath);
      const pendingRows = arrayOf(previews) ?? [];
      const week = clean.week_start ?? '2026-11-20';
      const sameWeek = (row: unknown) => isRow(row) && row.project_id === clean.project_id && row.week_start === week;
      if (rows?.some(sameWeek)) return failure(409, '该项目业务周已提交');
      const pending = pendingRows.find(sameWeek);
      if (isRow(pending)) {
        Object.assign(updated, pending, clean, { confirmation_status: 'CONFIRMED', calculation_status: 'SUCCEEDED', can_edit: true, first_submitted_at: timestamp() });
        state.pages[previewsPath] = withItems(previews, pendingRows.filter(row => !sameWeek(row)));
        state.pages[`${path.replace(/reports$/, 'projects')}/${clean.project_id}/weeks/${week}`] = null;
      }
    }
    if (model === 'CashEntryOut') {
      let parts = (!create && Array.isArray(current.allocations) ? current.allocations : []).filter(isRow);
      if (Array.isArray(clean.allocations)) {
        const added = clean.allocations.filter(isRow).map((v) => {
          const id = state.next++;
          state.created.push(id);
          return { ...v, id };
        });
        parts = action === 'allocations' ? [...parts, ...added] : added;
      } else if (m.params.allocation_id) {
        parts =
          action === 'unlink'
            ? parts.filter((v) => String(v.id) !== m.params.allocation_id)
            : parts.map((v) => (String(v.id) === m.params.allocation_id ? { ...v, ...clean, id: v.id } : v));
      }
      if (isRow(clean.replacement)) Object.assign(updated, clean.replacement);
      updated.allocations = parts;
      const amount = Math.abs(
        Number((create ? clean.income : updated.income) || 0) -
          Number((create ? clean.expense : updated.expense) || 0),
      );
      const allocated = parts.reduce((total, part) => total + Number(part.amount || 0), 0);
      if (create) {
        updated.income = String(clean.income ?? '0.00');
        updated.expense = String(clean.expense ?? '0.00');
        updated.status = 'ACTIVE';
        updated.inclusion_state = 'POSTED';
        updated.balance_status = 'READY';
      }
      updated.allocation_status = allocated === 0 ? 'unlinked' : allocated < amount ? 'partial' : 'linked';
      updated.allocated_amount = allocated.toFixed(2);
      updated.unallocated_amount = (amount - allocated).toFixed(2);
    }
    if (identity && /^\d+$/.test(identity)) {
      if ('id' in updated || create) updated.id = Number(identity);
      if (param in updated || key === param) updated[param] = Number(identity);
    }
    if ('version' in updated) updated.version = create ? 1 : Number(current.version ?? 0) + 1;
    if ('updated_at' in updated) updated.updated_at = timestamp();
    const status = stage(action, clean, current, path);
    if (status !== undefined) updated.status = status;
    if (action === 'read' || action === 'read-all') updated.read_at = timestamp();
    if (create && action === 'requirements' && !input.status) updated.status = 'DRAFT';
    if (create && action === 'recruitment-requests') updated.status = 'PENDING_REVIEW';
    if (path.includes('/hr/recruitment-requests') && isRow(updated.capabilities)) {
      updated.capabilities = {
        ...updated.capabilities,
        can_review: updated.status === 'PENDING_REVIEW',
        can_resubmit: updated.status === 'REJECTED',
        can_assign: updated.status === 'PENDING_ASSIGNMENT',
      };
      if (action === 'review' && updated.status === 'REJECTED') updated.rejection_reason = input.reason ?? '';
    }
    // A nested resource (e.g. project signing or output configuration) is
    // separate from the parent entity. Preserve its shape and the parent list.
    const nested = own && !ownList && path !== detailPath;
    if (nested) {
      const singleton = mergeFields(isRow(ownData) ? ownData : {}, clean);
      if ('version' in singleton) singleton.version = Number((ownData as Row).version ?? 0) + 1;
      state.pages[path] = singleton;
      return answer(singleton);
    }
    if (method === 'DELETE') {
      state.pages[detailPath || path] = null;
      if (rows)
        state.pages[collectionPath] = withItems(
          collection,
          rows.filter((_, i) => i !== index),
        );
      return answer(generated);
    }
    if (detailPath && (detailMatch || rows)) state.pages[detailPath] = updated;
    if (rows && identity) {
      const next = rows.slice();
      if (index >= 0) next[index] = updated;
      else if (create) next.unshift(updated);
      state.pages[collectionPath] = withItems(collection, next);
    }
    if (model === 'CashEntryOut' && rows) {
      const balancePath = '/api/v1/annotation-projects/cash-balance',
        base = readAt(balancePath);
      if (isRow(base)) {
        const journal = (arrayOf(state.pages[collectionPath]) ?? []).filter(isRow);
        const active = journal
          .filter((r) => r.status !== 'VOIDED')
          .sort(
            (a, b) =>
              String(a.business_date).localeCompare(String(b.business_date)) || Number(a.id) - Number(b.id),
          );
        let balance = Number(base.opening_amount),
          income = 0,
          expense = 0;
        const trend = new Map<string, string>();
        for (const r of active) {
          r.balance_before = balance.toFixed(2);
          income += Number(r.income || 0);
          expense += Number(r.expense || 0);
          balance = Number(base.opening_amount) + income - expense;
          r.balance = balance.toFixed(2);
          trend.set(String(r.business_date), String(r.balance));
          state.pages[collectionPath + '/' + r.id] = r;
        }
        state.pages[balancePath] = {
          ...base,
          period_income: income.toFixed(2),
          period_expense: expense.toFixed(2),
          period_closing: balance.toFixed(2),
          current_balance: balance.toFixed(2),
          trend: [...trend].map(([date, value]) => ({ date, balance: value })),
        };
      }
    }
    if (path.startsWith('/api/v1/approvals/todos/') && action === 'review') {
      const pending = (arrayOf(state.pages[collectionPath]) ?? []).filter(
        (r) => isRow(r) && r.status === 'PENDING',
      );
      state.pages[collectionPath + '/count'] = { count: pending.length };
      updated.can_review = false;
      const associated = updated.type === 'PROJECT_QUOTATION' ? 'quotation' : 'application';
      const related = updated[associated];
      if (isRow(related)) {
        const result = { ...related, status: updated.status, version: Number(related.version ?? 0) + 1 };
        updated[associated] = result;
        const domain =
          '/api/v1/annotation-projects/' + (associated === 'quotation' ? 'quotations' : 'applications');
        const rid = updated[associated === 'quotation' ? 'quote_id' : 'application_id'] ?? related.id;
        if (rid != null) {
          state.pages[domain + '/' + rid] = result;
          const list = readAt(domain, match('GET', domain)),
            members = arrayOf(list);
          if (members)
            state.pages[domain] = withItems(
              list,
              members.map((row) =>
                isRow(row) && String(row.quote_id ?? row.id ?? row.application_id) === String(rid)
                  ? { ...row, ...result }
                  : row,
              ),
            );
        }
        return answer(result);
      }
    }
    if (own && !rows) state.pages[path] = updated;
    if (!own && !detailMatch && !rows) {
      // A command can feed a differently named read model. Match its output
      // schema to a collection rather than putting the request into an unrelated list.
      const model = refName(template ?? {});
      const related = routes.find((r) => {
        if (r.method !== 'GET' || !r.shape || !model || r.keys.some((k) => !(k in m.params))) return false;
        const s = reference(refName(r.shape)) ?? r.shape;
        return (
          refName(s.properties?.items?.items ?? s.items ?? {}) === model && r.parts[3] === m.route.parts[3]
        );
      });
      if (related) {
        const target = resolvePath(related.path, m.params),
          cm = match('GET', target);
        const before = readAt(target, cm),
          items = arrayOf(before) ?? [];
        const id = state.next++;
        state.created.push(id);
        updated.id = id;
        state.pages[target] = withItems(before, [updated, ...items]);
      }
    }
    if (template?.type === 'array') return answer(Array.isArray(clean.rows) ? clean.rows : generated);
    if (!template || !isRow(generated)) return answer(generated);
    return answer({
      ...generated,
      ...Object.fromEntries(
        Object.keys(generated)
          .filter((k) => k in updated)
          .map((k) => [k, updated[k]]),
      ),
    });
  }
}
