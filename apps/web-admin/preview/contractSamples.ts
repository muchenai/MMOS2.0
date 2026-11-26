import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { previewProjects } from '../../../tests/e2e/fixtures/preview/project-catalog';
import { financeFieldKeys } from '../src/shared/finance/fieldKeys';

// This module is loaded by the standalone Vite preview server only.
export type Row = Record<string, unknown>;
export type Shape = {
  $ref?: string;
  type?: string;
  format?: string;
  enum?: unknown[];
  const?: unknown;
  default?: unknown;
  anyOf?: Shape[];
  oneOf?: Shape[];
  allOf?: Shape[];
  properties?: Record<string, Shape>;
  items?: Shape;
  required?: string[];
  additionalProperties?: Shape | boolean;
  minimum?: number;
  minItems?: number;
};
type Method = {
  parameters?: { name: string; in: string; schema: Shape }[];
  responses: Record<string, { content?: Record<string, { schema: Shape }> }>;
};
type Contract = {
  paths: Record<string, Record<string, Method>>;
  components: { schemas: Record<string, Shape> };
};
export const contract: Contract = JSON.parse(
  readFileSync(resolve(__dirname, '../../../contracts/openapi/schema.json'), 'utf8'),
);
export const isRow = (value: unknown): value is Row =>
  !!value && typeof value === 'object' && !Array.isArray(value);
export const refName = (shape: Shape) => shape.$ref?.split('/').pop() ?? '';
export const reference = (name: string) => contract.components.schemas[name];
export const employees = ['林清', '周然', '沈晓', '陈宁', '许安'];
export const ids: Record<string, number[]> = {
  project_id: previewProjects.map((p) => p.project_id),
  parent_id: [12, 13, 14],
  person_id: [7, 8, 9, 10, 11],
  pm_id: [7, 8, 9],
  customer_id: [1, 2, 3],
  company_id: [1, 2, 3],
  organization_id: [2, 3, 4],
  position_id: [3, 4, 5],
  task_id: [5, 6, 7, 8],
  requirement_id: [31, 32, 33],
  application_id: [9, 10, 11],
  quote_id: [21, 22, 23],
  invoice_id: [1, 2, 3],
  receipt_id: [1, 2, 3],
  attachment_index: [0, 1, 2],
};
export const sampleUUID = '22000000-0000-4000-8000-000000000001';
export const allFields = Object.fromEntries(
  Object.values(financeFieldKeys)
    .flat()
    .map((key) => [key, { read: 'full', editable: true, exportable: true }]),
);
export const readFields = Object.fromEntries(
  Object.entries(financeFieldKeys).map(([resource, keys]) => [
    resource,
    Object.fromEntries(keys.map((key) => [key, allFields[key]])),
  ]),
);

const profiles = [
  { org: '数据交付一部', position: '语音质检员', bank: '演示银行滨江支行', amount: 18600, hours: 8 },
  { org: '智能驾驶交付组', position: '图像标注工程师', bank: '演示银行科创支行', amount: 32400, hours: 7.5 },
  { org: '语料研发中心', position: '语料审核员', bank: '演示银行开发区支行', amount: 12750, hours: 8 },
];

export function idAt(key: string, n: number) {
  const values = ids[key] ?? [1, 2, 3];
  return values[n % values.length];
}
const named: [RegExp, string[]][] = [
  [/BankAccount|BankBalance/, ['交付结算基本户', '项目费用账户', '人事往来账户']],
  [/Bank/, profiles.map((p) => p.bank)],
  [/Position|Workstation/, profiles.map((p) => p.position)],
  [/Department|Organization/, profiles.map((p) => p.org)],
  [/Location/, ['杭州交付中心', '苏州协作中心', '远程办公']],
  [/Customer|Company/, ['远川智能', '星行科技', '行知汽车']],
  [/Contact/, ['宋言', '韩舟', '顾禾']],
  [/Contract|Renewal/, ['语音质检服务协议', '数据复核框架协议', '语料标注服务协议']],
  [/Project|Trial|Requirement/, previewProjects.map((p) => p.project_name)],
  [/Role|Permission/, ['交付专员', '项目经理', '财务复核']],
  [/Person|Employee|Candidate|Member|Staff|Recruit|Onboarding|Manager/, employees],
  [/Attachment|File/, ['交付核对样表.pdf', '结算说明.pdf', '验收说明.pdf']],
];
function label(model: string, n: number) {
  const choices = named.find(([re]) => re.test(model))?.[1] ?? ['交付进度核对', '批次质量复核', '验收资料整理'];
  return choices[n % choices.length];
}
export type Context = { index: number; params: Record<string, string>; query: URLSearchParams };
function scalar(shape: Shape, key: string, model: string, ctx: Context): unknown {
  const i = ctx.index,
    p = previewProjects[i % previewProjects.length],
    f = profiles[i % profiles.length];
  const exact = ctx.params[key];
  if (shape.type === 'integer' || shape.type === 'number') {
    if (exact && /^\d+$/.test(exact)) return Number(exact);
    if (key === 'id' || key.endsWith('_id')) return idAt(key, i);
    if (/version|revision/.test(key)) return 1;
    if (/amount|price|balance|salary/.test(key)) return f.amount;
    if (/hour/.test(key)) return f.hours;
    return Math.max(shape.minimum ?? 0, /count|total/.test(key) ? 3 : i + 1);
  }
  if (shape.type === 'boolean')
    return /^(can_|selectable|enabled|visible|available|permitted|confirmed|complete|active|ok$|configured|is_current)/.test(
      key,
    );
  if (shape.type === 'null') return null;
  if (exact) return exact;
  if (shape.format === 'uuid') return sampleUUID;
  if (shape.format === 'date-time' || /_at$/.test(key)) return '2026-11-23T09:30:00+08:00';
  if (key === 'week_start') return '2026-11-20';
  if (key === 'week_end') return '2026-11-26';
  if (shape.format === 'date' || /_date$|^date$|_on$/.test(key)) return '2026-11-23';
  if (/month$/.test(key)) return '2026-11';
  if (/url|_link$|secret|token|password|credential|email|mobile|phone|id_card/.test(key)) return '';
  if (/account_number|bank_account/.test(key)) return 'DEMO-ACCOUNT-00' + (i + 1);
  if (/employee_no|employee_number/.test(key)) return 'DEMO-E00' + (i + 7);
  if (/project_code/.test(key)) return p.project_code;
  if (/project_name/.test(key)) return p.project_name;
  if (/customer_name|company_name|holder_name/.test(key)) return p.customer_name;
  if (/department|organization_name/.test(key)) return f.org;
  if (/position_name/.test(key)) return f.position;
  if (/bank_name|branch_name/.test(key)) return f.bank;
  if (/file_name|original_name/.test(key)) return '演示凭证-' + (i + 1) + '.pdf';
  if (
    /pm_name|operator|employee_name|person_name|applicant_name|manager_name|actor_name|display_name|created_by_name/.test(
      key,
    )
  )
    return employees[i % employees.length];
  if (key === 'currency') return 'CNY';
  if (key === 'quantity_unit' || key === 'reference_unit') return '件';
  if (key === 'key' || key.endsWith('_key')) return 'DEMO-' + (model || 'ROW') + '-' + (i + 1);
  if (key === 'id' || key.endsWith('_id')) return String(idAt(key, i));
  if (/margin|rate|ratio/.test(key)) return '0.18';
  if (/balance|amount|price|salary|cost|income|expense|profit|quantity|hours|subtotal/.test(key))
    return String(f.amount.toFixed(2));
  if (/error|failure_reason|warning|blocked_reason/.test(key)) return '';
  if (/status|state/.test(key)) return 'ACTIVE';
  if (/code|serial|_no$|_number$/.test(key)) return 'DEMO-' + String(i + 1).padStart(3, '0');
  if (/name|title|label|subject/.test(key)) return label(model, i);
  if (/remark|summary|description|reason|comment|note/.test(key))
    return [
      '首批样本通过复核，进入常规交付。',
      '本周完成批次验收，等待月度对账。',
      '已按最新标注口径补充核验。',
    ][i % 3];
  if (shape.default !== undefined) return shape.default;
  return '';
}

// Keep nested history and relationship arrays finite. Top-level lists receive three
// consistent records; nullable references stay absent unless explicitly represented.
export function sample(shape: Shape, ctx: Context, key = '', model = '', depth = 0): unknown {
  if (depth > 12) return null;
  if (shape.$ref) return sample(reference(refName(shape)), ctx, key, refName(shape), depth + 1);
  if (shape.const !== undefined) return shape.const;
  if (shape.enum?.length) return shape.enum[ctx.index % shape.enum.length];
  const variants = shape.anyOf ?? shape.oneOf;
  if (variants) {
    const choice = variants.find((v) => v.type !== 'null');
    if (
      !choice ||
      (variants.some((v) => v.type === 'null') &&
        (choice.$ref || /token|secret|error|issue|link|url|archived_at|deleted_at/.test(key)))
    )
      return null;
    return sample(choice, ctx, key, model, depth);
  }
  if (shape.allOf) return Object.assign({}, ...shape.allOf.map((s) => sample(s, ctx, key, model, depth)));
  if (shape.type === 'array') {
    const count =
      depth <= 2 ||
      (depth <= 3 &&
        ['items', 'rows', 'projects', 'people', 'accounts', 'banks', 'companies', 'options'].includes(key))
        ? 3
        : (shape.minItems ?? 0);
    return Array.from({ length: count }, (_, index) =>
      sample(shape.items ?? {}, { ...ctx, index }, '', model, depth + 1),
    );
  }
  if (shape.type === 'object' || shape.properties) {
    if (key === 'field_access') return allFields;
    if (key === 'finance_fields') return readFields;
    return Object.fromEntries(
      Object.entries(shape.properties ?? {}).map(([k, s]) => [k, sample(s, ctx, k, model, depth + 1)]),
    );
  }
  return scalar(shape, key, model, ctx);
}

// Project an action's result into its declared response. Commands can return a job,
// acknowledgement, or an envelope whose shape differs from the edited resource.
export function responseFor(shape: Shape, value: unknown, ctx: Context): unknown {
  if (shape.$ref) return responseFor(reference(refName(shape)), value, ctx);
  if (value === undefined) return sample(shape, ctx);
  const alternatives = shape.anyOf ?? shape.oneOf;
  if (alternatives) {
    if (value === null && alternatives.some((s) => s.type === 'null')) return null;
    const choices = alternatives
      .map((s) => ({ s, definition: s.$ref ? reference(refName(s)) : s }))
      .filter((c) => c.definition.type !== 'null');
    if (isRow(value))
      choices.sort(
        (a, b) =>
          Object.keys(b.definition.properties ?? {}).filter((k) => k in value).length -
          Object.keys(a.definition.properties ?? {}).filter((k) => k in value).length,
      );
    return choices.length ? responseFor(choices[0].s, value, ctx) : null;
  }
  if (shape.const !== undefined) return shape.const;
  if (shape.enum) return shape.enum.includes(value) ? value : sample(shape, ctx);
  if (shape.type === 'object') {
    const obj = isRow(value) ? value : {};
    if (!shape.properties) return obj;
    return Object.fromEntries(
      Object.entries(shape.properties)
        .filter(([k]) => k in obj || shape.required?.includes(k))
        .map(([k, v]) => [k, responseFor(v, obj[k], ctx)]),
    );
  }
  if (shape.type === 'array')
    return Array.isArray(value)
      ? value.map((v, i) => responseFor(shape.items ?? {}, v, { ...ctx, index: i }))
      : sample(shape, ctx);
  if (shape.type === 'null') return null;
  if (shape.type === 'string' && typeof value === 'number') return String(value);
  if (shape.type === 'integer' || shape.type === 'number') {
    const n = typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value) ? Number(value) : value;
    return typeof n === 'number' && Number.isFinite(n) ? n : sample(shape, ctx);
  }
  return shape.type && typeof value !== shape.type ? sample(shape, ctx) : value;
}
