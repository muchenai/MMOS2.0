import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

const templatePath = '/api/v1/payroll/arrears/template';
const importPath = '/api/v1/payroll/arrears/import';
export type ArrearsReceipt = paths[typeof importPath]['post']['responses'][200]['content']['application/json'];

export const arrearsApi = {
  template: () => result(erpApi.GET(templatePath, { parseAs: 'blob', cache: 'no-store' })),
  importFile: (month: string, idempotency_key: string, file: File) =>
    result(erpApi.POST(importPath, {
      params: { query: { month, idempotency_key } }, body: { file: 'payroll-arrears.xlsx' },
      bodySerializer: () => { const form = new FormData(); form.append('file', file, 'payroll-arrears.xlsx'); return form; },
    })),
};
