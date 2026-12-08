export const trainingStageLabels: Record<string, string> = {
  training: '培训中', passed: '培训通过', eliminated: '已淘汰', reserve: '培训储备', day_1: '培训第1天', day_2: '培训第2天',
};

export const anomalyLabels: Record<string, string> = {
  ACCOUNT_UNACTIVATED: '账号未激活', CONTRACT_UNSIGNED: '合同未签',
  MATERIAL_INCOMPLETE: '资料不全', INTENT_UNCONFIRMED: '入职意愿待确认',
};

export const workTypeLabels: Record<string, string> = {
  ANNOTATION: '标注',
  LABELING: '标注',
  QA: '质检',
  QUALITY: '质检',
  INSPECTION: '质检',
  TRIAL: '试标',
  COLLECTION: '采集',
  REVIEW: '审核',
  AUDIT: '审核',
  OFFICIAL: '正式',
};

export function workTypeLabel(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return '';
  return workTypeLabels[trimmed.toUpperCase()] ?? trimmed;
}

export function formatWorkTypes(types?: readonly string[] | null): string {
  if (!types?.length) return '—';
  const labels = [...new Set(types.map(workTypeLabel).filter(Boolean))];
  return labels.length ? labels.join('、') : '—';
}
