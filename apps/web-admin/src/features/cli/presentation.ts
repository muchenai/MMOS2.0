import type { components } from '@mmos/api-client';

export type DeviceInfo = components['schemas']['DeviceInfo'];
export type GrantInfo = components['schemas']['GrantInfo'];
export const scopeLabels: Record<string, string> = {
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
