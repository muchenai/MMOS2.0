import { expect, it } from 'vitest';
import { outputError } from './presentation';

it('gives an actionable source identity conflict explanation without requiring HR creation', () => {
  const message = outputError('identity_type_conflict');
  expect(message).toMatch(/人员类型.*外部人员类型/);
  expect(message).toContain('历史身份');
  expect(message).toMatch(/核对.*源表/);
  expect(message).not.toMatch(/补齐人员|创建员工|人员主库/);
});
