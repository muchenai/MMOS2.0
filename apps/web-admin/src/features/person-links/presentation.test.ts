import { expect, it } from 'vitest';
import { linkError } from './presentation';

it.each(['APP_NOT_VISIBLE', 'NAME_MISMATCH', 'IDENTITY_OCCUPIED', 'PERMISSION_CHANGED', 'PREVIEW_EXPIRED', 'IDENTITY_ANCHOR_INVALID', 'READ_RETRIES_EXHAUSTED', 'ENQUEUE_FAILED'])('explains %s and a safe next action', code => {
  expect(linkError(code)).toMatch(/[\u4e00-\u9fff]/);
  expect(linkError(code)).toMatch(/请/);
  expect(linkError(code)).not.toContain(code);
});
it('never echoes unknown errors or declares an invisible app identity nonexistent', () => {
  expect(linkError('APP_NOT_VISIBLE')).toMatch(/当前应用.*不可见/);
  expect(linkError('secret upstream payload')).not.toContain('secret upstream payload');
});
