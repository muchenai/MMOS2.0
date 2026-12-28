import { expect, it } from 'vitest';
import { linkError, linkHistoryAction, linkHistoryResult } from './presentation';

it.each(['APP_NOT_VISIBLE', 'NAME_MISMATCH', 'IDENTITY_OCCUPIED', 'PERMISSION_CHANGED', 'PREVIEW_EXPIRED', 'IDENTITY_ANCHOR_INVALID', 'READ_RETRIES_EXHAUSTED', 'ENQUEUE_FAILED'])('explains %s and a safe next action', code => {
  expect(linkError(code)).toMatch(/[\u4e00-\u9fff]/);
  expect(linkError(code)).toMatch(/请/);
  expect(linkError(code)).not.toContain(code);
});
it('never echoes unknown errors or declares an invisible app identity nonexistent', () => {
  expect(linkError('APP_NOT_VISIBLE')).toMatch(/当前应用.*不可见/);
  expect(linkError('secret upstream payload')).not.toContain('secret upstream payload');
});
it('translates person_identity_link action codes and results to Chinese labels without raw code leaks', () => {
  expect(linkHistoryAction('person_identity_link.previewed')).toBe('生成身份关联预检');
  expect(linkHistoryAction('person_identity_link.confirmed')).toBe('确认身份关联');
  expect(linkHistoryAction('person_identity_link.applied')).toBe('执行身份关联');
  expect(linkHistoryAction('person_identity_link.failed')).toBe('身份关联失败');
  expect(linkHistoryAction('person_identity_link.future_unknown')).toBe('身份关联操作');
  expect(linkHistoryAction('person_identity_link.future_unknown')).not.toContain('person_identity_link');

  expect(linkHistoryResult('READY', '')).toBe('可关联');
  expect(linkHistoryResult('UNCHANGED', '')).toBe('核验无变更');
  expect(linkHistoryResult('CONFIRMED', '')).toBe('已确认，等待执行');
  expect(linkHistoryResult('APPLIED', '')).toBe('已关联');
  expect(linkHistoryResult('BLOCKED', 'APP_NOT_VISIBLE')).toMatch(/当前应用.*不可见/);
  expect(linkHistoryResult('UNKNOWN_CODE', '')).not.toContain('UNKNOWN_CODE');
});
