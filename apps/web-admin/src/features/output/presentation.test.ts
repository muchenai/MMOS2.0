import { expect, it } from 'vitest';
import { outputError } from './presentation';

it('gives an actionable source identity conflict explanation without requiring HR creation', () => {
  const message = outputError('identity_type_conflict');
  expect(message).toMatch(/人员类型.*外部人员类型/);
  expect(message).toContain('历史身份');
  expect(message).toMatch(/核对.*源表/);
  expect(message).not.toMatch(/补齐人员|创建员工|人员主库/);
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
