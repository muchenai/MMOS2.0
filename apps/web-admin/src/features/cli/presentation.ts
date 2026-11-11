import type { components } from '@mmos/api-client';

export type DeviceInfo = components['schemas']['DeviceInfo'];
export type GrantInfo = components['schemas']['GrantInfo'];
export const scopeLabels: Record<string, string> = {
  'project:read': '读取项目', 'quotation:read': '读取报价上下文',
};
export function cliFailure(value: unknown): string {
  if (value && typeof value === 'object' && 'error' in value) {
    const error = value.error;
    if (error && typeof error === 'object' && 'code' in error &&
        typeof error.code === 'string' && /^[A-Z_]{1,60}$/.test(error.code)) return error.code;
  }
  return 'REQUEST_FAILED';
}
