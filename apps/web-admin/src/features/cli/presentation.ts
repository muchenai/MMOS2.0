import type { components } from '@mmos/api-client';

export type DeviceInfo = components['schemas']['DeviceInfo'];
export type GrantInfo = components['schemas']['GrantInfo'];
export const scopeLabels: Record<string, string> = {
  'file:write': '上传项目受控文件',
  'requirement:write': '创建和修改需求、承接需求',
  'requirement:submit': '提交需求',
  'application:write': '修改和撤回立项申请',
  'application:submit': '提交立项申请',
  'quotation:write': '创建和修改报价',
  'quotation:submit': '提交报价',
  'acceptance:write': '创建、修改和撤回验收',
  'acceptance:submit': '提交验收',
  'project:write': '修改项目基础资料和进展',
  'project:read': '读取项目', 'quotation:read': '读取报价',
  'requirement:read': '读取需求',
  'application:read': '读取立项申请',
  'trial:read': '读取试标',
  'acceptance:read': '读取验收',
  'settlement:read': '读取结算',
  'approval:read': '读取审批待办',
  'file:read': '下载受控文件',
};
export function cliFailure(value: unknown): string {
  if (value && typeof value === 'object' && 'error' in value) {
    const error = value.error;
    if (error && typeof error === 'object' && 'code' in error &&
        typeof error.code === 'string' && /^[A-Z_]{1,60}$/.test(error.code)) return error.code;
  }
  return 'REQUEST_FAILED';
}
