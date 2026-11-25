import type { Schema } from './api';

type Fact = Schema['OutputFactOut'];
export type OutputTotal = { value: string | null; complete: boolean };
export type UnitOutputTotal = { key: string; unit: string; output: OutputTotal; effectiveOutput: OutputTotal };
type OutputSummary = {
  recordCount: number;
  quantityUnits: string[];
  quantitiesByUnit: UnitOutputTotal[];
  workTypes: string[];
  confirmationStatuses: string[];
  output: OutputTotal;
  effectiveOutput: OutputTotal;
  attendanceHours: OutputTotal;
  settlementHours: OutputTotal;
  factIds: number[];
};
export type PersonOutputSummary = OutputSummary & {
  key: string;
  projectId: number;
  sourceId: string;
  personKey: string;
  name: string;
  employeeNo: string;
  category: string | null;
  firstDate: string;
  lastDate: string;
  dayCount: number;
  canViewPerson: boolean;
  accessReason: string;
};
export type PersonOutputDay = OutputSummary & { key: string; date: string };

function decimal(value: unknown) {
  // Match the backend's distinction between a present blank and an absent column.
  if (value === null || typeof value === 'string' && !value.trim()) return { coefficient: 0n, scale: 0 };
  if (typeof value !== 'string' && typeof value !== 'number') return null;
  const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(String(value).trim());
  if (!match) return null;
  const fraction = match[3] ?? match[4] ?? '';
  const digits = ((match[2] ?? '') + fraction).replace(/^0+/, '') || '0';
  const exponent = Number(match[5] ?? 0);
  const scale = fraction.length - exponent;
  if (!Number.isSafeInteger(exponent) || scale > 6 || digits !== '0' && digits.length - scale > 18) return null;
  const coefficient = BigInt((match[1] === '-' ? '-' : '') + digits);
  if (!coefficient) return { coefficient: 0n, scale: 0 };
  return scale < 0 ? { coefficient: coefficient * 10n ** BigInt(-scale), scale: 0 } : { coefficient, scale };
}

function sum(values: unknown[]): OutputTotal {
  const numbers = values.map(decimal);
  if (numbers.some(number => number === null)) return { value: null, complete: false };
  const valid = numbers.filter(number => number !== null);
  const scale = valid.reduce((maximum, number) => Math.max(maximum, number.scale), 0);
  const coefficient = valid.reduce((total, number) => total + number.coefficient * 10n ** BigInt(scale - number.scale), 0n);
  const absolute = (coefficient < 0n ? -coefficient : coefficient).toString().padStart(scale + 1, '0');
  const fraction = scale ? absolute.slice(-scale).replace(/0+$/, '') : '';
  const whole = scale ? absolute.slice(0, -scale) : absolute;
  return { value: `${coefficient < 0n ? '-' : ''}${whole}${fraction ? '.' + fraction : ''}`, complete: true };
}

const text = (value: unknown) => typeof value === 'string' ? value.trim() : '';
const unique = (values: string[]) => [...new Set(values)];
const normalized = (fact: Fact, column: string) => fact.missing_columns.includes(column) ? undefined : fact.normalized_fields[column];
const effective = (fact: Fact) => fact.missing_columns.includes('有效产出量') ? undefined : fact.effective_quantity;

/** Each stored fact is counted once, regardless of overlapping response pages. */
function detailFacts(facts: Fact[]) {
  const byId = new Map<string, Fact>();
  for (const fact of facts) {
    if (fact.record_kind !== 'DETAIL') continue;
    const key = JSON.stringify([fact.project_id, fact.logical_source_id, fact.id]);
    const previous = byId.get(key);
    if (!previous || fact.updated_at >= previous.updated_at) byId.set(key, fact);
  }
  return [...byId.values()];
}

function summary(facts: Fact[]): OutputSummary {
  const quantityUnits = unique(facts.map(fact => text(fact.quantity_unit)));
  const uniformQuantity = quantityUnits.length === 1 && quantityUnits[0] !== '';
  const unknown: OutputTotal = { value: null, complete: false };
  const unitGroups = new Map<string, Fact[]>();
  for (const fact of facts) {
    const unit = text(fact.quantity_unit);
    const key = unit ? JSON.stringify(['unit', unit]) : JSON.stringify(['unknown', fact.id]);
    const group = unitGroups.get(key) ?? [];
    group.push(fact);
    unitGroups.set(key, group);
  }
  return {
    recordCount: facts.length,
    quantityUnits,
    quantitiesByUnit: [...unitGroups].map(([key, records]) => ({
      key, unit: text(records[0].quantity_unit),
      output: sum(records.map(fact => normalized(fact, '产出量'))),
      effectiveOutput: sum(records.map(effective)),
    })),
    workTypes: unique(facts.map(fact => text(fact.work_type)).filter(Boolean)),
    confirmationStatuses: unique(facts.map(fact => text(fact.confirmation_status)).filter(Boolean)),
    output: uniformQuantity ? sum(facts.map(fact => normalized(fact, '产出量'))) : unknown,
    effectiveOutput: uniformQuantity ? sum(facts.map(effective)) : unknown,
    attendanceHours: sum(facts.map(fact => normalized(fact, '出勤工时'))),
    settlementHours: sum(facts.map(fact => normalized(fact, '项目结算工时'))),
    factIds: facts.map(fact => fact.id),
  };
}

function identity(fact: Fact) {
  const person = text(fact.person_key);
  const employee = text(fact.employee_no);
  const category = text(fact.person_category);
  const identifier = person ? ['person', person] : employee ? ['employee', category, employee] : ['unresolved', fact.id];
  return JSON.stringify([fact.project_id, fact.logical_source_id, ...identifier]);
}

export function aggregatePersonOutput(input: Fact[]): PersonOutputSummary[] {
  const groups = new Map<string, Fact[]>();
  for (const fact of detailFacts(input)) {
    const key = identity(fact);
    const group = groups.get(key) ?? [];
    group.push(fact);
    groups.set(key, group);
  }
  return [...groups].map(([key, facts]) => {
    facts.sort((left, right) => right.work_date.localeCompare(left.work_date) || right.updated_at.localeCompare(left.updated_at) || right.id - left.id);
    const latest = facts[0];
    const dates = unique(facts.map(fact => fact.work_date)).sort();
    const categories = unique(facts.map(fact => text(fact.person_category)));
    const personKey = text(latest.person_key);
    const canViewPerson = Boolean(personKey) && facts.every(fact => fact.can_view_person === true && text(fact.person_key) === personKey);
    return {
      ...summary(facts), key,
      projectId: latest.project_id,
      sourceId: latest.logical_source_id,
      personKey,
      name: text(latest.person_name) || '姓名待核对',
      employeeNo: text(latest.employee_no),
      category: categories.length === 1 ? categories[0] || null : null,
      firstDate: dates[0],
      lastDate: dates[dates.length - 1],
      dayCount: dates.length,
      canViewPerson,
      accessReason: canViewPerson ? '' : facts.map(fact => text(fact.person_view_reason)).find(Boolean) || '无法定位人员',
    };
  }).sort((left, right) => right.lastDate.localeCompare(left.lastDate) || left.name.localeCompare(right.name, 'zh-CN') || left.key.localeCompare(right.key));
}

/** Call with the selected person's authorized facts. Multiple work types remain visible. */
export function aggregateOutputDays(input: Fact[]): PersonOutputDay[] {
  const groups = new Map<string, Fact[]>();
  for (const fact of detailFacts(input)) {
    const key = JSON.stringify([identity(fact), fact.work_date]);
    const group = groups.get(key) ?? [];
    group.push(fact);
    groups.set(key, group);
  }
  return [...groups].map(([key, facts]) => ({ ...summary(facts), key, date: facts[0].work_date }))
    .sort((left, right) => right.date.localeCompare(left.date) || left.key.localeCompare(right.key));
}
