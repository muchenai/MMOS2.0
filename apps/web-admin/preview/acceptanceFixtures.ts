import type { Schema } from '../src/features/projects/api';
import { demoQuote, sampleMonthlyDays } from './billingSamples';
import type { Row } from './contractSamples';

export const acceptancePath = '/api/v1/annotation-projects/acceptances';
type Acceptance = Schema['AcceptanceOut'];
export type AcceptanceProject = {
  project_id: number; project_code: string; project_name: string; status: string;
  pm_name: string; customer_name: string; started_on: string;
};
const editableStatuses = new Set(['DRAFT', 'NEEDS_CHANGES', 'WITHDRAWN']);

export function acceptanceCapabilities(batch: Acceptance): Acceptance {
  const editable = editableStatuses.has(batch.status);
  const canReview = batch.status === 'SUBMITTED' && batch.submitted_by_id !== 10;
  return { ...batch, can_edit: editable, can_submit: editable, can_withdraw: batch.status === 'SUBMITTED' && batch.submitted_by_id === 10,
    can_review: canReview, can_approve: canReview, can_return: canReview,
    can_confirm: false, can_customer_return: false, can_void: false, can_view_history: true,
    can_retry_billing: batch.status === 'PROCESSING' };
}

// Local preview grants the project actions; lifecycle eligibility still follows the server.
export function canStartAcceptance(project: Row) {
  if (project.is_legacy === true) return false;
  const status = String(project.status);
  if (Number(project.flow_revision ?? 7) >= 7) return ['OPERATING', 'PAUSED', 'STAGE_DELIVERED', 'FINAL_DELIVERED'].includes(status);
  return status === 'OPERATING' || Number(project.commercial_workflow_version) === 2 && status === 'PAUSED';
}

export function acceptanceSource(project: AcceptanceProject, detail: Row) {
  const quote = demoQuote(project.project_id);
  return { project_id: project.project_id, project_code: project.project_code, project_name: project.project_name,
    customer_id: detail.customer_id, customer_name: project.customer_name, pm_id: detail.pm_id, pm_name: project.pm_name,
    pricing_method: quote.method, unit_price: quote.price.toFixed(2), currency: 'CNY' };
}

/** The two accepted stages and the submitted stage share IDs across all preview modules. */
export function projectAcceptanceBatches(project: AcceptanceProject, detail: Row): Acceptance[] {
  if (!['OPERATING', 'PAUSED', 'ACCEPTING', 'STAGE_DELIVERED', 'FINAL_DELIVERED', 'CLOSED', 'DELIVERY_COMPLETED', 'COMPLETED'].includes(project.status)
    || project.started_on > '2026-10-23') return [];
  const source = acceptanceSource(project, detail);
  const quote = demoQuote(project.project_id);
  const stages = [
    { start: project.started_on, end: '2026-10-23', submitted: '2026-10-26', confirmed: '2026-11-02', pieces: 2000, hours: 200 },
    { start: '2026-10-26', end: '2026-11-06', submitted: '2026-11-09', confirmed: '2026-11-12', pieces: 1600, hours: 160 },
    { start: '2026-11-09', end: '2026-11-20', submitted: '2026-11-23', confirmed: null, pieces: 1400, hours: 120 },
  ];
  return stages.map((stage, index) => {
    const sequence = index + 1;
    const accepted = stage.confirmed !== null;
    const id = 20000 + project.project_id * 10 + sequence;
    const quantity = quote.method === '计件' ? stage.pieces : stage.hours;
    const divisor = quote.method === '包天' ? 8 : quote.method === '包月' ? 8 * sampleMonthlyDays : 1;
    const amount = (quantity * quote.price / divisor).toFixed(2);
    const createdAt = stage.end + 'T17:00:00+08:00';
    const submittedAt = stage.submitted + 'T09:30:00+08:00';
    const confirmedAt = stage.confirmed ? stage.confirmed + 'T14:20:00+08:00' : null;
    const event = (action: string, recorded_at: string, number: number, reason: string) => ({
      id: id * 10 + number, action, reason, before: {}, after: {},
      recorded_by_id: action === 'APPROVE' ? 12 : Number(detail.pm_id ?? 7),
      recorded_by_name: action === 'APPROVE' ? '宋言' : project.pm_name, recorded_at,
    });
    return acceptanceCapabilities({
      acceptance_id: id, project_id: project.project_id, project_code: project.project_code,
      project_name: project.project_name, project_status: project.status, sequence,
      title: project.project_name + ' · 第' + sequence + '阶段交付',
      delivery_scope: '生产数据、双人复核结果、争议样本处理记录及验收清单', amount,
      material_url: 'http://127.0.0.1:4175/api/v1/integrations/files/1/preview',
      is_final: index === 2 && ['ACCEPTING', 'FINAL_DELIVERED', 'CLOSED', 'COMPLETED'].includes(project.status),
      status: accepted ? 'ACCEPTED' : 'SUBMITTED', version: accepted ? 3 : 2, submission_number: 1,
      evidence_url: 'http://127.0.0.1:4175/api/v1/integrations/files/1/preview', confirmed_on: stage.confirmed,
      recorded_by_id: Number(detail.pm_id ?? 7), recorded_by_name: project.pm_name,
      created_at: createdAt, updated_at: confirmedAt ?? submittedAt, workflow_version: 2,
      acceptance_no: 'YS2611' + String(project.project_id * 10 + sequence).padStart(4, '0'),
      period_start: stage.start, period_end: stage.end,
      quantity_description: String(quantity),
      evidence_file_id: 1, acceptance_file_id: 1, evidence_file_name: '阶段交付核对截图.pdf',
      acceptance_file_name: '第' + sequence + '阶段验收清单.pdf', acceptance_url: '',
      remarks: (accepted ? '客户已确认本阶段交付范围和申报金额，验收已生效。' : '抽检已完成，等待内部审核本阶段验收申请。')
        + (quote.method === '计件' ? '按已复核有效数量计价。' : '数据量为结算工时，按' + quote.method + '报价换算。'),
      submitted_by_id: Number(detail.pm_id ?? 7), submitted_at: submittedAt,
      approved_by_id: accepted ? 12 : null, approved_at: confirmedAt, effective_at: confirmedAt,
      billing_error_code: '', billing_request_status: accepted ? 'PENDING' : null,
      invoice_status: accepted ? 'UNINVOICED' : 'NOT_APPLICABLE', receipt_status: accepted ? 'UNPAID' : 'NOT_APPLICABLE',
      review_todo_id: null, company_id: Number(detail.customer_id ?? 1),
      company_snapshot: { short_name: project.customer_name, full_name: project.customer_name + '有限公司' },
      approval_group_id: null, flow_revision: 7, source,
      // Tax is unconfirmed in the demo; explicit nulls keep list and detail from sampling different values.
      tax_basis: null, tax_amount: null, net_amount: null, tax_confirmed_by_id: null, tax_confirmed_at: null,
      can_correct_tax: false,
      can_edit: false, can_submit: false, can_review: false, can_approve: false, can_return: false,
      can_confirm: false, can_customer_return: false, can_void: false, can_view_history: true,
      can_withdraw: false, can_retry_billing: false,
      revisions: [event('CREATE', createdAt, 1, '整理本阶段交付数据及验收材料。'),
        event('SUBMIT', submittedAt, 2, '提交阶段验收。'),
        ...(confirmedAt ? [event('APPROVE', confirmedAt, 3, '已核对阶段交付清单，验收通过。')] : [])],
    });
  });
}

export function acceptanceSummary(batches: (Pick<Acceptance, 'status'> & Partial<Pick<Acceptance, 'is_final'>>)[]) {
  const active = batches.filter(batch => batch.status !== 'VOIDED');
  if (!active.length) return '尚未送验';
  const stagePassed = active.filter(batch => batch.status === 'ACCEPTED' && !batch.is_final).length;
  const finalPassed = active.some(batch => batch.status === 'ACCEPTED' && batch.is_final);
  const parts = [...(stagePassed ? [`${stagePassed} 批已通过`] : []), ...(finalPassed ? ['最终验收已通过'] : [])];
  const labels = { SUBMITTED: '待审核', INTERNAL_APPROVED: '待客户确认', PROCESSING: '待财务交接',
    DRAFT: '草稿', NEEDS_CHANGES: '待修改', WITHDRAWN: '已撤回' };
  for (const [status, label] of Object.entries(labels)) {
    const count = active.filter(batch => batch.status === status).length;
    if (count) parts.push(`${count} 批${label}`);
  }
  return parts.join('，');
}

export function acceptanceStageMatches(status: unknown, stage: string | null) {
  if (stage === 'REVIEW') return status === 'SUBMITTED';
  if (stage === 'CHANGES') return ['DRAFT', 'NEEDS_CHANGES', 'WITHDRAWN'].includes(String(status));
  if (stage === 'ACCEPTED') return status === 'ACCEPTED' || status === 'PROCESSING';
  return true;
}

export function acceptanceStageCounts(batches: Pick<Acceptance, 'status'>[]) {
  return Object.fromEntries(['ALL', 'REVIEW', 'CHANGES', 'ACCEPTED'].map(stage =>
    [stage, batches.filter(batch => acceptanceStageMatches(batch.status, stage)).length]));
}
