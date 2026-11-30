import { expect, it } from 'vitest';
import type { Schema } from './api';
import { aggregateOutputDays, aggregatePersonOutput } from './projectPersonOutput';

type Fact = Schema['OutputFactOut'];
function fact(id: number, changes: Partial<Fact> = {}): Fact {
  return {
    id, project_id: 13, logical_source_id: 'SOURCE-13', person_key: 'PERSON-1',
    employee_no: 'E001', person_name: '林清', person_type: '全职', person_category: 'internal',
    person_category_reason: '', can_view_person: true, person_view_reason: '',
    confirmation_status: '已确认', quantity_unit: '条', effective_quantity: '0.1',
    source_effective_quantity: '0.1', effective_quantity_basis: 'SOURCE',
    normalized_fields: { '产出量': '0.1', '出勤工时': '8', '项目结算工时': '7' },
    record_kind: 'DETAIL', parent_record_key: '', source_record_key: 'ROW-' + id,
    subproject_identifier: '', work_date: '2026-11-02', work_type: '图像标注',
    missing_columns: [], updated_at: '2026-11-03T18:00:00+08:00', ...changes,
  };
}

it('aggregates a person across days with exact decimals and preserved work types/statuses', () => {
  const [person] = aggregatePersonOutput([
    fact(1),
    fact(2, { work_date: '2026-11-03', work_type: '图像复核', confirmation_status: '待确认', effective_quantity: '0.2',
      normalized_fields: { '产出量': '0.2', '出勤工时': '4.5', '项目结算工时': '3.5' } }),
  ]);
  expect(person).toMatchObject({
    projectId: 13, sourceId: 'SOURCE-13', personKey: 'PERSON-1', name: '林清', employeeNo: 'E001', category: 'internal',
    firstDate: '2026-11-02', lastDate: '2026-11-03', dayCount: 2, recordCount: 2, canViewPerson: true, accessReason: '',
    output: { value: '0.3', complete: true }, effectiveOutput: { value: '0.3', complete: true },
    attendanceHours: { value: '12.5', complete: true }, settlementHours: { value: '10.5', complete: true },
  });
  expect(new Set(person.workTypes)).toEqual(new Set(['图像标注', '图像复核']));
  expect(new Set(person.confirmationStatuses)).toEqual(new Set(['已确认', '待确认']));
  expect(new Set(person.factIds)).toEqual(new Set([1, 2]));
});

it('keeps a single latest duplicate fact and excludes source summary rows', () => {
  const [person] = aggregatePersonOutput([
    fact(1), fact(9, { record_kind: 'SUMMARY' }),
    fact(1, { updated_at: '2026-11-04T18:00:00+08:00', effective_quantity: '2',
      normalized_fields: { '产出量': '3', '出勤工时': '4', '项目结算工时': '2' } }),
    fact(1),
  ]);
  expect(person.recordCount).toBe(1);
  expect(person.output.value).toBe('3');
  expect(person.effectiveOutput.value).toBe('2');
  expect(person.factIds).toEqual([1]);
});

it('keeps distinct stable identities apart even if their names match', () => {
  expect(aggregatePersonOutput([fact(1), fact(2, { person_key: 'PERSON-2' })])).toHaveLength(2);
  expect(aggregatePersonOutput([fact(1), fact(2, { project_id: 14 })])).toHaveLength(2);
  expect(aggregatePersonOutput([fact(1), fact(1, { logical_source_id: 'OLD-SOURCE' })])).toHaveLength(2);
});

it('uses source employee identity as fallback and keeps wholly unresolved records separate', () => {
  const fallback = aggregatePersonOutput([fact(1, { person_key: '' }), fact(2, { person_key: '' })]);
  expect(fallback).toHaveLength(1);
  expect(fallback[0]).toMatchObject({ employeeNo: 'E001', personKey: '', canViewPerson: false });
  expect(aggregatePersonOutput([
    fact(1, { person_key: '', employee_no: '' }), fact(2, { person_key: '', employee_no: '' }),
  ])).toHaveLength(2);
  expect(aggregatePersonOutput([
    fact(1, { person_key: '' }), fact(2, { person_key: '', person_category: 'external' }),
  ])).toHaveLength(2);
});

it('requires every row to allow the dedicated person drilldown', () => {
  const [person] = aggregatePersonOutput([fact(1), fact(2, { can_view_person: false, person_view_reason: '人员关联冲突' })]);
  expect(person.canViewPerson).toBe(false);
  expect(person.accessReason).toBe('人员关联冲突');
});

it('marks conflicting personnel categories as unresolved and retains latest visible identity', () => {
  const [person] = aggregatePersonOutput([fact(1), fact(2, { work_date: '2026-11-04', person_name: '林青', person_category: 'external' })]);
  expect(person.category).toBe(null);
  expect(person.name).toBe('林青');
});

it('splits mixed quantity units while independently totaling hours', () => {
  const [person] = aggregatePersonOutput([
    fact(1), fact(2, { quantity_unit: '张', effective_quantity: '2',
      normalized_fields: { '产出量': '3', '出勤工时': '4', '项目结算工时': '3.5' } }),
  ]);
  expect(person.output).toEqual({ value: null, complete: false });
  expect(person.effectiveOutput).toEqual({ value: null, complete: false });
  expect(person.quantitiesByUnit.map(group => [group.unit, group.output.value, group.effectiveOutput.value]))
    .toEqual(expect.arrayContaining([['条', '0.1', '0.1'], ['张', '3', '2']]));
  expect(person.attendanceHours.value).toBe('12');
  expect(person.settlementHours.value).toBe('10.5');
});

it('totals source quantities without a unit in both the person list and daily detail', () => {
  const facts = [fact(1, { quantity_unit: null }), fact(2, { quantity_unit: '', effective_quantity: '2',
    normalized_fields: { '产出量': '3' } })];
  for (const row of [aggregatePersonOutput(facts)[0], aggregateOutputDays(facts)[0]]) {
    expect(row.output.value).toBe('3.1');
    expect(row.effectiveOutput.value).toBe('2.1');
  }
  const [mixed] = aggregatePersonOutput([...facts, fact(3)]);
  expect(mixed.quantitiesByUnit).toHaveLength(2);
  expect(mixed.output.value).toBe(null);
});

it.each([undefined, 'invalid', '1,000', Infinity, '1e18', '0.0000001'])('keeps missing or invalid numeric value %s distinct from zero', value => {
  const [person] = aggregatePersonOutput([fact(1), fact(2, {
    effective_quantity: undefined,
    normalized_fields: { '产出量': value, '出勤工时': '0', '项目结算工时': '0' },
  })]);
  expect(person.output).toEqual({ value: null, complete: false });
  expect(person.effectiveOutput).toEqual({ value: null, complete: false });
  expect(person.attendanceHours).toEqual({ value: '8', complete: true });
  expect(person.settlementHours).toEqual({ value: '7', complete: true });
});

it.each([null, '', '   '])('treats present blank %s as zero consistently with backend metrics', value => {
  const [person] = aggregatePersonOutput([fact(1), fact(2, {
    normalized_fields: { '产出量': value, '出勤工时': value, '项目结算工时': value },
    effective_quantity: value,
  })]);
  expect(person.output).toEqual({ value: '0.1', complete: true });
  expect(person.effectiveOutput).toEqual({ value: '0.1', complete: true });
  expect(person.attendanceHours).toEqual({ value: '8', complete: true });
  expect(person.settlementHours).toEqual({ value: '7', complete: true });
});

it('honors missing columns even when stale normalized values are retained', () => {
  const [person] = aggregatePersonOutput([fact(1, { missing_columns: ['产出量', '有效产出量', '出勤工时', '项目结算工时'] })]);
  for (const total of [person.output, person.effectiveOutput, person.attendanceHours, person.settlementHours]) {
    expect(total).toEqual({ value: null, complete: false });
  }
});

it('accepts backend Decimal syntax without floating point arithmetic', () => {
  const [person] = aggregatePersonOutput([fact(1, {
    normalized_fields: { '产出量': '+.5', '出勤工时': '1.5e1', '项目结算工时': '-.25' },
    effective_quantity: '2e-1',
  })]);
  expect(person.output.value).toBe('0.5');
  expect(person.effectiveOutput.value).toBe('0.2');
  expect(person.attendanceHours.value).toBe('15');
  expect(person.settlementHours.value).toBe('-0.25');
});

it('preserves decimal precision beyond floating point integer limits', () => {
  const [person] = aggregatePersonOutput([fact(1, {
    normalized_fields: { '产出量': '9007199254740993.1', '出勤工时': '0.0001', '项目结算工时': '0.0002' },
  }), fact(2)]);
  expect(person.output.value).toBe('9007199254740993.2');
  expect(person.attendanceHours.value).toBe('8.0001');
  expect(person.settlementHours.value).toBe('7.0002');
});

it('groups each person day separately, retaining multiple work types on the same date', () => {
  const days = aggregateOutputDays([
    fact(1), fact(2, { work_type: '复核' }),
    fact(3, { work_date: '2026-11-03' }), fact(4, { record_kind: 'SUMMARY' }),
  ]);
  expect(days.map(day => day.date)).toEqual(['2026-11-03', '2026-11-02']);
  expect(days[1]).toMatchObject({ recordCount: 2, output: { value: '0.2', complete: true },
    attendanceHours: { value: '16', complete: true }, settlementHours: { value: '14', complete: true } });
  expect(days[1].workTypes).toEqual(['图像标注', '复核']);
  expect(aggregateOutputDays([fact(1), fact(2, { person_key: 'PERSON-2' })])).toHaveLength(2);
});

it('returns empty summaries for empty or summary-only input', () => {
  expect(aggregatePersonOutput([])).toEqual([]);
  expect(aggregatePersonOutput([fact(1, { record_kind: 'SUMMARY' })])).toEqual([]);
  expect(aggregateOutputDays([])).toEqual([]);
});
