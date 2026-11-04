import { expect, it } from 'vitest';
import { outputError, outputSourceError } from './presentation';

it('gives an actionable source identity conflict explanation without requiring HR creation', () => {
  const message = outputError('identity_type_conflict');
  expect(message).toMatch(/人员类型.*外部人员类型/);
  expect(message).toContain('历史身份');
  expect(message).toMatch(/核对.*源表/);
  expect(message).not.toMatch(/补齐人员|创建员工|人员主库/);
});
it.each([
  ['feishu_app_not_configured', '应用未配置'],
  ['feishu_credentials_invalid', '凭据无效'],
  ['source_permission_denied', '飞书来源授权'],
  ['feishu_rate_limited', '频率受限'],
])('explains source failure %s', (code, explanation) => {
  expect(outputError(code)).toContain(explanation);
  expect(outputError(code)).not.toContain(code);
});
it('retains unknown error codes as a diagnostic fallback', () => {
  expect(outputError('new_source_failure')).toContain('new_source_failure');
});

it('does not misdiagnose ERP access revocation as a Feishu-only permission failure', () => {
  for (const format of [outputError, outputSourceError]) {
    expect(format('permission_denied')).toContain('系统权限');
    expect(format('permission_denied')).not.toContain('飞书');
    expect(format('source_permission_denied')).toContain('飞书来源授权');
  }
});
