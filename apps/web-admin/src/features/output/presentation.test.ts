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

it.each([
  ['person_type_unknown', '未登记'],
  ['person_type_disabled', '已停用'],
])('explains type validation %s using safe actionable text', (code, explanation) => {
  expect(outputError(code)).toContain(explanation);
  expect(outputError(code)).not.toContain(code);
});

it('does not misdiagnose ERP access revocation as a Feishu-only permission failure', () => {
  for (const format of [outputError, outputSourceError]) {
    expect(format('permission_denied')).toContain('系统权限');
    expect(format('permission_denied')).not.toContain('飞书');
    expect(format('source_permission_denied')).toContain('飞书来源授权');
  }
});

it.each([
  ['empty_output_file', /文件为空.*表头/],
  ['output_headers_not_found', /前100行.*表头.*历史数据已保留/],
  ['ambiguous_output_headers', /表头位置不明确.*唯一表头.*历史数据已保留/],
  ['invalid_headers', /未读到有效表头或列名重复.*历史数据已保留/],
  ['invalid_field_mapping', /字段映射无效.*来源列和标准字段映射.*原有数据已保留/],
  ['source_validation_failed', /无法完成校验.*访问权限和表格结构/],
] as const)('explains source validation error %s without an obsolete first-row instruction', (code, message) => {
  expect(outputError(code)).toMatch(message);
  expect(outputError(code)).not.toContain('第一行');
});

it.each([
  ["invalid_text", "字段值无法识别为文本"],
  ["text_too_long", "字段文本超过允许长度"],
  ["project_mismatch", "项目标识与当前项目不一致"],
  ["subproject_mismatch", "子项目标识不属于当前项目"],
  ["unknown_hierarchy", "无法识别记录层级"],
  ["missing_record_key", "来源记录缺少多维表格记录 ID"],
])("explains diagnostic issue %s", (code, message) => {
  expect(outputError(code)).toBe(message);
});
