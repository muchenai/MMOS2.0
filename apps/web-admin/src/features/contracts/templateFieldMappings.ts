export interface TemplateFieldMappingItem {
  var: string;
  source: 'system' | 'computed' | 'manual' | 'application';
  resolver_key?: string;
  required: boolean;
  default_value: string;
  empty_display: string;
  format: string;
}

export const CONTRACT_LOCKED_SYSTEM_VARS = new Set<string>([
  '公司名称',
  '法定代表人',
  '公司注册地址',
  '公司联系电话',
  '员工姓名',
  '员工编号',
  '手机号',
  '身份证号',
  '合同开始日期',
  '合同结束日期',
  '合同年限',
  '试用期月数',
]);

export const CERTIFICATE_LOCKED_SYSTEM_VARS = new Set<string>([
  '公司名称',
  '法定代表人',
  '公司注册地址',
  '公司联系电话',
  '员工姓名',
  '员工编号',
  '身份证号',
  '飞书接收人',
  '入职日期',
  '最后工作日',
  '开具日期',
  '申请编号',
]);

export function normalizeFieldMappings(raw: unknown): TemplateFieldMappingItem[] {
  if (!Array.isArray(raw)) return [];
  const out: TemplateFieldMappingItem[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const rec = item as Record<string, unknown>;
    const v = String(rec.var ?? '').trim();
    if (!v || seen.has(v)) continue;
    seen.add(v);
    const srcRaw = String(rec.source ?? 'manual').trim().toLowerCase();
    const source: TemplateFieldMappingItem['source'] =
      srcRaw === 'system' || srcRaw === 'computed' || srcRaw === 'application'
        ? srcRaw
        : 'manual';
    out.push({
      var: v,
      source,
      resolver_key: typeof rec.resolver_key === 'string' ? rec.resolver_key : '',
      required: Boolean(rec.required),
      default_value: String(rec.default_value ?? ''),
      empty_display: String(rec.empty_display ?? ''),
      format: String(rec.format ?? ''),
    });
  }
  return out;
}
