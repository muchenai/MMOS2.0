import type { Schema } from '../src/features/projects/api';
import { acceptanceCapabilities, acceptancePath, acceptanceSource, acceptanceStageCounts, acceptanceSummary, canStartAcceptance, type AcceptanceProject } from './acceptanceFixtures';
import { isRow, type Row } from './contractSamples';

type Acceptance = Schema['AcceptanceOut'];
type State = { next: number; created: number[]; pages: Record<string, unknown> };
type Reply = { status: number; body: unknown };
const base = '/api/v1/annotation-projects/projects';
const editable = new Set(['DRAFT', 'NEEDS_CHANGES', 'WITHDRAWN']);
const rows = (page: unknown): Row[] => isRow(page) && Array.isArray(page.items) ? page.items.filter(isRow) : [];
const fail = (status: number, detail: string): Reply => ({ status, body: { detail } });
const fields = ['title', 'delivery_scope', 'amount', 'material_url', 'is_final', 'period_start', 'period_end',
  'quantity_description', 'evidence_file_id', 'acceptance_file_id', 'acceptance_url', 'remarks'];

function normalizedAmount(value: unknown) {
  const [whole, fraction = ''] = String(value).split('.');
  return whole.replace(/^0+(?=\d)/, '') + '.' + fraction.padEnd(2, '0');
}

function validPeriod(start: unknown, end: unknown) {
  const valid = (date: unknown) => typeof date === 'string' && /^\d{4}-\d\d-\d\d$/.test(date)
    && Number.isFinite(Date.parse(date)) && new Date(date).toISOString().slice(0, 10) === date;
  return (!start || valid(start)) && (!end || valid(end)) && (!start || !end || String(start) <= String(end));
}

function draft(project: Row, id: number, sequence: number, body: Row, now: string): Acceptance {
  const source = acceptanceSource(project as AcceptanceProject, project);
  return acceptanceCapabilities({
    acceptance_id: id, project_id: Number(project.project_id), project_code: String(project.project_code),
    project_name: String(project.project_name), project_status: String(project.status), sequence,
    title: String(body.title || project.project_name + ' · 第' + sequence + '阶段交付'), delivery_scope: String(body.delivery_scope ?? ''),
    amount: String(body.amount), material_url: String(body.material_url ?? ''), is_final: body.is_final === true,
    status: 'DRAFT', version: 1, submission_number: 0, evidence_url: '', confirmed_on: null,
    recorded_by_id: 10, recorded_by_name: '陈宁', created_at: now, updated_at: now,
    can_edit: true, can_submit: true, can_review: false, can_approve: false, can_return: false,
    can_confirm: false, can_customer_return: false, can_void: false, can_view_history: true,
    revisions: [], source, workflow_version: 2, acceptance_no: null,
    period_start: body.period_start as string | null ?? null, period_end: body.period_end as string | null ?? null,
    quantity_description: String(body.quantity_description ?? ''), evidence_file_id: body.evidence_file_id as number | null ?? null,
    acceptance_file_id: body.acceptance_file_id as number | null ?? null, evidence_file_name: body.evidence_file_id ? '验收截图.pdf' : '',
    acceptance_file_name: body.acceptance_file_id ? '验收资料.pdf' : '', acceptance_url: String(body.acceptance_url ?? ''),
    remarks: String(body.remarks ?? ''), submitted_by_id: null, submitted_at: null, approved_by_id: null, approved_at: null,
    effective_at: null, billing_error_code: '', billing_request_status: null, invoice_status: 'NOT_APPLICABLE', receipt_status: 'NOT_APPLICABLE',
    can_withdraw: false, can_retry_billing: false, company_id: Number(project.customer_id ?? 1),
    company_snapshot: isRow(project.company_snapshot) ? project.company_snapshot : {}, approval_group_id: null, review_todo_id: null, flow_revision: 7,
  });
}

/** Local-only acceptance commands keep the same REST contract as the server. */
export function mutateAcceptance(method: string, path: string, body: Row, state: State,
  readAt: (path: string) => unknown): Reply | undefined {
  const match = new RegExp('^' + acceptancePath + '(?:/(\\d+)(?:/(submit|withdraw|review|confirm|void|retry-billing))?)?$').exec(path);
  if (!match || method === 'GET') return undefined;
  const list = rows(readAt(acceptancePath));
  const creating = !match[1] && method === 'POST';
  const action = creating ? 'CREATE' : match[2] ?? 'EDIT';
  if (!creating && !['PATCH', 'POST'].includes(method)) return undefined;
  let current = creating ? undefined : readAt(acceptancePath + '/' + match[1]);
  if (!creating && (!isRow(current) || !list.some(row => row.acceptance_id === Number(match[1])))) return fail(404, '验收记录不存在');
  const projectId = creating ? Number(body.project_id) : Number((current as Row).project_id);
  const project = readAt(base + '/' + projectId);
  if (!isRow(project) || project.project_id !== projectId) return fail(422, '请选择有效的验收项目');
  if (!canStartAcceptance(project) && (creating || project.status !== 'CLOSED')) return fail(409, '当前项目阶段不可发起或办理验收');
  if (creating && (!Number.isSafeInteger(body.project_id) || body.workflow_version !== 2)) return fail(422, '请选择项目并使用当前验收流程');
  if (!creating && (!Number.isSafeInteger(body.version) || body.version !== (current as Row).version)) return fail(409, '验收已更新，请刷新后重试');
  if (creating && (typeof body.idempotency_key !== 'string' || !body.idempotency_key)) return fail(422, '缺少本次验收请求标识');
  if (creating || action === 'EDIT') {
    if (!creating && !editable.has(String((current as Row).status))) return fail(409, '当前验收状态不可编辑');
    if (!/^\d{1,16}(?:\.\d{1,2})?$/.test(String(body.amount))) return fail(422, '验收金额应为非负数且最多两位小数');
    if (!validPeriod(body.period_start, body.period_end)) return fail(422, '请填写有效的验收起止日期');
    if (body.quantity_description && (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(String(body.quantity_description)) || Number(body.quantity_description) <= 0)) return fail(422, '验收数据量应为大于零的数字');
  }
  const now = new Date().toISOString();
  if (creating) {
    const sequence = list.filter(row => row.project_id === projectId).reduce((maximum, row) => Math.max(maximum, Number(row.sequence)), 0) + 1;
    const id = state.next++;
    state.created.push(id);
    current = draft(project, id, sequence, body, now);
  }
  const before = current as Acceptance;
  let changed: Acceptance = { ...before, updated_at: now, version: creating ? 1 : before.version + 1 };
  if (creating || action === 'EDIT') {
    Object.assign(changed, Object.fromEntries(fields.filter(key => Object.hasOwn(body, key)).map(key => [key, body[key]])));
    changed.amount = normalizedAmount(body.amount);
  } else if (action === 'submit') {
    if (!editable.has(before.status)) return fail(409, '当前验收状态不可提交');
    if (!changed.period_start || !changed.period_end || !validPeriod(changed.period_start, changed.period_end)
      || !changed.evidence_file_id || !changed.quantity_description.trim()) return fail(422, '提交验收需要起止日期、数据量和验收截图');
    const used = new Set(list.map(row => row.acceptance_no));
    let next = 9000;
    while (used.has('YS2611' + next)) next++;
    changed = { ...changed, status: 'SUBMITTED', submission_number: before.submission_number + 1,
      acceptance_no: before.acceptance_no ?? 'YS2611' + next, submitted_by_id: 10, submitted_at: now };
  } else if (action === 'withdraw') {
    if (before.status !== 'SUBMITTED') return fail(409, '仅待审核验收可以撤回');
    if (before.submitted_by_id !== 10) return fail(403, '仅提交人可以撤回验收申请');
    changed.status = 'WITHDRAWN';
  } else if (action === 'review') {
    if (before.status !== 'SUBMITTED') return fail(409, '当前验收状态不可审核');
    if (before.submitted_by_id === 10) return fail(403, '提交人不能审核自己的验收申请');
    if (typeof body.approve !== 'boolean' || !body.approve && !String(body.reason ?? '').trim()) return fail(422, '请选择审核结果，退回时填写原因');
    if (!validPeriod(body.period_start ?? before.period_start, body.period_end ?? before.period_end)) return fail(422, '请填写有效的验收起止日期');
    changed.period_start = body.period_start as string ?? before.period_start;
    changed.period_end = body.period_end as string ?? before.period_end;
    changed.status = body.approve ? 'ACCEPTED' : 'NEEDS_CHANGES';
    if (body.approve) changed = { ...changed, approved_by_id: 10, approved_at: now, effective_at: now,
      confirmed_on: now.slice(0, 10), billing_request_status: 'PENDING', invoice_status: 'UNINVOICED', receipt_status: 'UNPAID' };
  } else {
    return fail(409, '当前验收流程不支持此操作');
  }
  const closed = changed.is_final && changed.status === 'ACCEPTED';
  if (closed) changed.project_status = 'CLOSED';
  changed = acceptanceCapabilities(changed);
  changed.revisions = [...before.revisions, { id: Number(changed.acceptance_id) * 100 + changed.version,
    action: action === 'review' ? body.approve ? 'APPROVE' : 'RETURN' : action.toUpperCase(), reason: String(body.reason ?? ''),
    before: { status: before.status, amount: before.amount }, after: { status: changed.status, amount: changed.amount },
    recorded_by_id: 10, recorded_by_name: '陈宁', recorded_at: now }];
  const items = (creating ? [changed, ...list] : list.map(row => row.acceptance_id === changed.acceptance_id ? changed : row))
    .map(row => closed && row.project_id === projectId ? { ...row, project_status: 'CLOSED' } : row);
  state.pages[acceptancePath] = { items, count: items.length, summary: acceptanceStageCounts(items as Acceptance[]) };
  state.pages[acceptancePath + '/' + changed.acceptance_id] = changed;
  if (closed) for (const batch of items) {
    if (batch.project_id === projectId) state.pages[acceptancePath + '/' + batch.acceptance_id] = batch;
  }
  const projectBatches = items.filter(row => row.project_id === projectId) as Acceptance[];
  const summaryPath = base + '/' + projectId + '/settlement-summary';
  const summary = readAt(summaryPath);
  if (isRow(summary)) {
    const acceptedAmount = projectBatches.filter(row => row.status === 'ACCEPTED').reduce((total, row) => total + Number(row.amount), 0);
    state.pages[summaryPath] = { ...summary, batches: projectBatches, accepted_amount: acceptedAmount.toFixed(2), ...(closed ? { project_status: 'CLOSED' } : {}) };
  }
  const updatedProject = { ...project, acceptance_summary: acceptanceSummary(projectBatches), ...(closed ? { status: 'CLOSED' } : {}) };
  state.pages[base + '/' + projectId] = updatedProject;
  const projects = readAt(base);
  if (isRow(projects)) state.pages[base] = { ...projects,
    items: rows(projects).map(row => row.project_id === projectId ? { ...row, acceptance_summary: updatedProject.acceptance_summary, ...(closed ? { status: 'CLOSED' } : {}) } : row) };
  return { status: 200, body: changed };
}
