import type { components, paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

type Schemas = components['schemas'];

export type CostGradeStandardsOut = Schemas['CostGradeStandardsOut'];
export type CostGradeStandardItemOut = Schemas['CostGradeStandardItemOut'];
export type CostGradeStandardMetadataUpdateIn = Schemas['CostGradeStandardMetadataUpdateIn'];
export type CostGradeStandardDraftItemIn = Schemas['CostGradeStandardDraftItemIn'];

export type CostGradeMappingsOut = Schemas['CostGradeMappingsOut'];
export type CostGradeDeliveryDeptIn = Schemas['CostGradeDeliveryDeptIn'];
export type CostGradeDeliveryDeptOut = Schemas['CostGradeDeliveryDeptOut'];
export type CostGradePositionMappingIn = Schemas['CostGradePositionMappingIn'];
export type CostGradePositionMappingOut = Schemas['CostGradePositionMappingOut'];
export type CostGradeMappingValidateIn = Schemas['CostGradeMappingValidateIn'];
export type CostGradeMappingValidateOut = Schemas['CostGradeMappingValidateOut'];

export type CostGradeReevaluationPreviewIn = Schemas['CostGradeReevaluationPreviewIn'];
export type CostGradeReevaluationBatchOut = Schemas['CostGradeReevaluationBatchOut'];
export type CostGradeReevaluationBatchListOut = Schemas['CostGradeReevaluationBatchListOut'];
export type CostGradeReevaluationItemOut = Schemas['CostGradeReevaluationItemOut'];
export type CostGradeReevaluationPublishIn = Schemas['CostGradeReevaluationPublishIn'];

export type CostGradeTimelineOut = Schemas['CostGradeTimelineOut'];
export type CostGradeTimelineItemOut = Schemas['CostGradeTimelineItemOut'];

export type SpecialistMNonzeroReviewOut = Schemas['SpecialistMNonzeroReviewOut'];
export type SpecialistMNonzeroItemOut = Schemas['SpecialistMNonzeroItemOut'];

export type CostGradeRecalculationsOut = Schemas['CostGradeRecalculationsOut'];
export type CostGradeRecalculationRowOut = Schemas['CostGradeRecalculationRowOut'];
export type CostGradeRecalcRetryOut = Schemas['CostGradeRecalcRetryOut'];

export type OrganizationOut = Schemas['OrganizationOut'];
export type PositionOut = Schemas['PositionOut'];

export type ReevaluationsListQuery = NonNullable<
  paths['/api/v1/payroll/cost-grade-center/reevaluations']['get']['parameters']['query']
>;
export type ReevaluationDetailQuery = NonNullable<
  paths['/api/v1/payroll/cost-grade-center/reevaluations/{batch_id}']['get']['parameters']['query']
>;
export type RecalculationsQuery = NonNullable<
  paths['/api/v1/payroll/cost-grade-center/recalculations']['get']['parameters']['query']
>;
export type SpecialistMNonzeroQuery = NonNullable<
  paths['/api/v1/payroll/cost-grade-center/reviews/specialist-m-nonzero']['get']['parameters']['query']
>;

export const COST_GRADE_LABELS_ORDER = [
  'L0',
  'L1',
  'L2',
  'L3',
  'L4',
  'L5',
  'L6',
  'L7',
  'L8',
  '线上实习生',
  '线下实习生',
  '小语种实习生线上',
  '小语种实习生线下',
  'QA',
  'PA',
  'PM',
] as const;

export const GRADE_BAND_LABELS = ['L0', 'L1', 'L2', 'L3', 'L4', 'L5', 'L6', 'L7', 'L8'] as const;
export const MANAGEMENT_TARGET_LABELS = ['PM', 'PA', 'QA'] as const;
export const INTERN_TARGET_LABELS = [
  '线上实习生',
  '线下实习生',
  '小语种实习生线上',
  '小语种实习生线下',
] as const;

export const PATH_TYPE_LABELS: Record<string, string> = {
  FIXED_MANAGEMENT: '项目管理固定档',
  DELIVERY_INTERN: '交付实习生档',
  PROFESSIONAL_BAND: '专业序列薪资区间',
};

export const LOCATION_MODE_LABELS: Record<string, string> = {
  ANY: '不限地点',
  ONLINE: '仅线上地点',
  OFFLINE: '仅线下地点',
};

export const MEDIAN_UNIT_LABELS: Record<string, string> = {
  MONTHLY: '元/月',
  DAILY: '元/天',
};

export const REEVAL_CHANGE_CATEGORY_META: Record<string, { label: string; color: string }> = {
  UPGRADED: { label: '升档', color: 'green' },
  DOWNGRADED: { label: '降档', color: 'orange' },
  ADDED: { label: '新增标签', color: 'blue' },
  CANCELLED: { label: '取消标签', color: 'red' },
  SPECIAL_PRESERVED: { label: '特殊方案保留', color: 'purple' },
  MANUAL_PRESERVED: { label: '保留本月人工纠错', color: 'volcano' },
  MANUAL_OVERWRITTEN: { label: '覆盖本月人工纠错', color: 'magenta' },
  PENDING_SALARY: { label: '缺薪资待补', color: 'gold' },
  UNCHANGED: { label: '无变化', color: 'default' },
};

export const REEVAL_BATCH_STATUS_META: Record<string, { label: string; color: string }> = {
  PREVIEW: { label: '试算预览', color: 'blue' },
  RUNNING: { label: '执行中', color: 'processing' },
  COMPLETED: { label: '已完成', color: 'green' },
  PARTIAL_FAILED: { label: '部分失败待重试', color: 'error' },
};

export const REEVAL_BATCH_MODE_LABELS: Record<string, string> = {
  RULE_CHANGE: '规则/映射改版重评',
  CUTOVER_CALIBRATION: '上线存量全量校准',
};

export const RECALC_STATUS_META: Record<string, { label: string; color: string }> = {
  PENDING: { label: '排队中', color: 'default' },
  RUNNING: { label: '执行中', color: 'processing' },
  SUCCEEDED: { label: '已完成', color: 'success' },
  FAILED: { label: '部分失败待重试', color: 'error' },
};

export const RECALC_ERROR_LABELS: Record<string, string> = {
  recalculation_failed: '项目成本重算执行异常，请稍后重试',
  project_recalculation_failed: '部分项目成本重算失败，已保留上次成功结果',
  timeout: '重算执行超时，请点击重试',
  locked: '目标项目正在重算中，请稍后重试',
  missing_rate: '部分成本等级缺少当月日成本单价',
};

export const MONTHLY_LABEL_STATUS_LABELS: Record<string, string> = {
  EXEMPT: '无（职能豁免）',
  CANCELLED: '已取消（转出至职能）',
  PENDING: '待补标签',
  AUTO_STANDARD: '常规自动生效',
  SPECIAL_PLAN: '特殊方案覆盖',
  MANUAL: '人工纠错覆盖',
};

export function formatRecalcError(code: string | null | undefined): string {
  if (!code) return '—';
  return RECALC_ERROR_LABELS[code] ?? '项目重算执行异常，请由财务重试';
}

export function formatHourlyRate2dp(raw: string | null | undefined): string {
  if (!raw) return '—';
  const num = Number(raw);
  if (!Number.isFinite(num)) return raw;
  return num.toFixed(2);
}

export function formatMoneyDisplay(raw: string | number | null | undefined): string {
  if (raw == null || raw === '') return '—';
  const num = Number(raw);
  if (!Number.isFinite(num)) return String(raw);
  return num.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function formatIntegerMoney(raw: number | null | undefined): string {
  if (raw == null || !Number.isFinite(raw)) return '—';
  return raw.toLocaleString('zh-CN');
}

export function formatLabelWithStatus(label: string | null | undefined, status: string | null | undefined): string {
  if (label) return label;
  if (status && MONTHLY_LABEL_STATUS_LABELS[status]) return MONTHLY_LABEL_STATUS_LABELS[status];
  return '无';
}

export interface GradeBandDraft {
  label: string;
  salary_lower: number | null;
  salary_upper: number | null;
}

/**
 * 校验 L0-L8 薪资上下限连续性（下限 < 上限且为正整数，且 L[k].lower === L[k-1].upper + 1）。
 * 返回 label -> 中文错误提示映射。
 */
export function validateGradeBandsContinuity(bands: GradeBandDraft[]): Map<string, string> {
  const errors = new Map<string, string>();
  const byLabel = new Map(bands.map(item => [item.label, item]));
  for (let i = 0; i < GRADE_BAND_LABELS.length; i += 1) {
    const label = GRADE_BAND_LABELS[i];
    const row = byLabel.get(label);
    const low = row?.salary_lower;
    const high = row?.salary_upper;
    if (low == null || high == null || !Number.isInteger(low) || !Number.isInteger(high) || low <= 0 || high <= 0) {
      errors.set(label, `${label} 薪资下限与上限均须为正整数`);
      continue;
    }
    if (low >= high) {
      errors.set(label, `${label} 薪资下限必须小于薪资上限`);
      continue;
    }
    if (i > 0) {
      const prevLabel = GRADE_BAND_LABELS[i - 1];
      const prevHigh = byLabel.get(prevLabel)?.salary_upper;
      if (prevHigh != null && Number.isInteger(prevHigh) && low !== prevHigh + 1) {
        errors.set(label, `${label} 薪资下限必须等于 ${prevLabel} 薪资上限 + 1，请修正后重试`);
      }
    }
  }
  return errors;
}

export const costGradeCenterApi = {
  standards: (month?: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/cost-grade-center/standards', {
        params: { query: month ? { month } : {} },
        signal,
      }),
    ),

  updateStandardMetadata: (label: string, body: CostGradeStandardMetadataUpdateIn) =>
    result(
      erpApi.PUT('/api/v1/payroll/cost-grade-center/standards/{label}', {
        params: { path: { label } },
        body,
      }),
    ),

  saveGradeRate: (label: string, month: string, dailyRate: string, expectedVersion: string) =>
    result(
      erpApi.PUT('/api/v1/payroll/cost-grade-rates/{label}', {
        params: { path: { label } },
        body: { month, daily_rate: dailyRate, expected_version: expectedVersion },
      }),
    ),

  mappings: (month?: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/cost-grade-center/mappings', {
        params: { query: month ? { month } : {} },
        signal,
      }),
    ),

  validateMappings: (body: CostGradeMappingValidateIn) =>
    result(
      erpApi.POST('/api/v1/payroll/cost-grade-center/mappings/validate', {
        body,
      }),
    ),

  previewReevaluation: (body: CostGradeReevaluationPreviewIn) =>
    result(
      erpApi.POST('/api/v1/payroll/cost-grade-center/reevaluations/preview', {
        body,
      }),
    ),

  listReevaluations: (query?: Partial<ReevaluationsListQuery>, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/cost-grade-center/reevaluations', {
        params: { query },
        signal,
      }),
    ),

  getReevaluationBatch: (
    batchId: number,
    query?: Partial<ReevaluationDetailQuery>,
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/cost-grade-center/reevaluations/{batch_id}', {
        params: { path: { batch_id: batchId }, query },
        signal,
      }),
    ),

  publishReevaluation: (batchId: number, body: CostGradeReevaluationPublishIn) =>
    result(
      erpApi.POST('/api/v1/payroll/cost-grade-center/reevaluations/{batch_id}/publish', {
        params: { path: { batch_id: batchId } },
        body,
      }),
    ),

  personTimeline: (personId: number, page = 1, limit = 50, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/cost-grade-center/people/{person_id}/timeline', {
        params: { path: { person_id: personId }, query: { page, limit } },
        signal,
      }),
    ),

  specialistMNonzero: (query?: Partial<SpecialistMNonzeroQuery>, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/cost-grade-center/reviews/specialist-m-nonzero', {
        params: { query },
        signal,
      }),
    ),

  recalculations: (query?: Partial<RecalculationsQuery>, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/cost-grade-center/recalculations', {
        params: { query },
        signal,
      }),
    ),

  retryRecalculation: (changeId: string) =>
    result(
      erpApi.POST('/api/v1/payroll/cost-grade-center/recalculations/{change_id}/retry', {
        params: { path: { change_id: changeId } },
      }),
    ),

  departmentsOptional: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/organization/departments', { signal }), false),

  positionsOptional: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/organization/positions', { signal }), false),
};
