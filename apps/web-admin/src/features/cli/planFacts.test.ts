import { describe, expect, it } from 'vitest';
import {
  describeGroupSummary,
  hasNestedStructure,
  isCollapsibleCodeField,
  isCompactAtomicValue,
  isStructuredGroupValue,
  resolveFactLabel,
  shouldCollapseFactText,
  splitObjectEntries,
  summarizeFactText,
} from './planFacts';

describe('planFacts helpers', () => {
  it('distinguishes flat records from nested object and object-array structures', () => {
    expect(hasNestedStructure({ members: [12], evidence: '合同', downstream: ['财务交接'] })).toBe(false);
    expect(hasNestedStructure({ emptyObj: {}, emptyArr: [] })).toBe(false);
    expect(hasNestedStructure({ task: { round: 1, status: 'PENDING' } })).toBe(true);
    expect(hasNestedStructure({ customer: [{ pk: 8, status: 'ACTIVE' }] })).toBe(true);
    expect(isStructuredGroupValue({})).toBe(false);
    expect(isStructuredGroupValue(['a', 'b'])).toBe(false);
    expect(isStructuredGroupValue([{ pk: 1 }])).toBe(true);
  });

  it('splits scalar and nested entries while preserving declaration order', () => {
    const { scalarEntries, groupEntries } = splitObjectEntries({
      object: 'digest-1',
      project: { project_id: 1323, status: 'CLOSED' },
      group: null,
      customer: [{ pk: 8, status: 'ACTIVE' }],
      commercial: { facts_digest: 'a'.repeat(64) },
      empty: {},
    });
    expect(scalarEntries.map(([key]) => key)).toEqual(['object', 'group', 'empty']);
    expect(groupEntries.map(([key]) => key)).toEqual(['project', 'customer', 'commercial']);
  });

  it('marks short enums, numbers, and identifiers as compact atomic values', () => {
    for (const token of ['CLOSED', 'ACTIVE', 'PENDING', '1323', '1', '9007199254740993.01', '2026-10-01', 'approval.acceptance.approve']) {
      expect(isCompactAtomicValue(token), token).toBe(true);
    }
    expect(isCompactAtomicValue('同意验收')).toBe(false);
    expect(isCompactAtomicValue('two words')).toBe(false);
    expect(isCompactAtomicValue('a'.repeat(33))).toBe(false);
    expect(isCompactAtomicValue('')).toBe(false);
  });

  it('collapses long tokens, SHA-256 digests, and generic long text while keeping short text intact', () => {
    const sha256 = 'a1b2c3d4'.repeat(8);
    expect(isCollapsibleCodeField('facts_digest', sha256)).toBe(true);
    expect(isCollapsibleCodeField('evidence', sha256)).toBe(true);
    expect(isCollapsibleCodeField('evidence', '合同')).toBe(false);
    expect(shouldCollapseFactText(sha256, 'evidence')).toBe(true);
    expect(shouldCollapseFactText('合同', 'evidence')).toBe(false);
    expect(shouldCollapseFactText('x'.repeat(121), 'reason')).toBe(true);
    expect(shouldCollapseFactText('x'.repeat(120), 'reason')).toBe(false);
    expect(summarizeFactText(sha256, true)).toBe('a1b2c3d4a1b2…a1b2c3d4');
    expect(summarizeFactText(`HEAD_${'A'.repeat(100)}_TAIL`, true)).toContain('…');
  });

  it('describes group summaries and resolves known vs unknown field labels', () => {
    expect(describeGroupSummary({ a: 1, b: 2 })).toBe('2 个字段');
    expect(describeGroupSummary([{ pk: 1 }])).toBe('共 1 项');
    expect(resolveFactLabel('round')).toEqual({ zh: '审批轮次', key: 'round' });
    expect(resolveFactLabel('affected_count')).toEqual({ zh: '预计影响人数', key: 'affected_count' });
    expect(resolveFactLabel('affected_people')).toEqual({ zh: '受影响人员', key: 'affected_people' });
    expect(resolveFactLabel('sync_binding_count')).toEqual({ zh: '同步目标授权数', key: 'sync_binding_count' });
    expect(resolveFactLabel('sync_binding_ids')).toEqual({ zh: '指定同步授权 ID', key: 'sync_binding_ids' });
    expect(resolveFactLabel('targets')).toEqual({ zh: '变更目标列表', key: 'targets' });
    expect(resolveFactLabel('custom_unknown_key')).toEqual({ key: 'custom_unknown_key' });
  });
});
