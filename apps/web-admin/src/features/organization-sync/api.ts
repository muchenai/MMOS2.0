import type { components } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { api as domain, result } from '../projects/api';

export type SyncSchema = components['schemas'];
export type MappingKind = 'persons' | 'departments' | 'positions' | 'work-locations';
const batchParams = (batch_id: number) => ({ path: { batch_id } });
export const syncApi = {
  configs: (signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/configs', { signal })),
  batches: (
    signal: AbortSignal,
    offset = 0,
    q = '',
    filters: { status?: string; created_from?: string; created_to?: string } = {},
  ) => result(erpApi.GET('/api/v1/integrations/feishu/directory/batches', {
    signal,
    params: { query: { limit: 20, offset, q, ...(filters as Record<string, string | undefined>) } },
  })),
  batch: (batch_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/directory/batches/{batch_id}', { params: batchParams(batch_id), signal })),
  items: (batch_id: number, signal: AbortSignal, offset = 0, q = '', filters: Pick<SyncSchema['SyncQuery'], 'status' | 'entity_kind'> = {}) => result(erpApi.GET('/api/v1/integrations/feishu/directory/batches/{batch_id}/items', { params: { ...batchParams(batch_id), query: { limit: 20, offset, q, ...filters } }, signal })),
  preview: (body: SyncSchema['DirectoryPreviewInput']) => result(erpApi.POST('/api/v1/integrations/feishu/directory/batches', { body })),
  decide: (batch_id: number, item_id: number, body: SyncSchema['DirectoryItemDecisionInput']) => result(erpApi.PATCH('/api/v1/integrations/feishu/directory/batches/{batch_id}/items/{item_id}/decision', { params: { path: { batch_id, item_id } }, body })),
  preflight: (batch_id: number, body: SyncSchema['DirectoryEvidenceInput']) => result(erpApi.POST('/api/v1/integrations/feishu/directory/batches/{batch_id}/preflight', { params: batchParams(batch_id), body })),
  confirm: (batch_id: number, body: SyncSchema['DirectoryConfirmInput']) => result(erpApi.POST('/api/v1/integrations/feishu/directory/batches/{batch_id}/confirm', { params: batchParams(batch_id), body })),
  cancel: (batch_id: number, body: SyncSchema['DirectoryCancelInput']) => result(erpApi.POST('/api/v1/integrations/feishu/directory/batches/{batch_id}/cancel', { params: batchParams(batch_id), body })),
  accountsPreview: (batch_id: number, body: SyncSchema['DirectoryAccountSelection']) => result(erpApi.POST('/api/v1/integrations/feishu/directory/batches/{batch_id}/accounts/preview', { params: batchParams(batch_id), body })),
  accountsConfirm: (batch_id: number, body: SyncSchema['DirectoryAccountConfirmInput']) => result(erpApi.POST('/api/v1/integrations/feishu/directory/batches/{batch_id}/accounts', { params: batchParams(batch_id), body })),
  mappings: (config_id: number, kind: MappingKind, signal: AbortSignal, offset = 0, q = '') => result(erpApi.GET('/api/v1/integrations/feishu/configs/{config_id}/mappings/{kind}', { params: { path: { config_id, kind }, query: { limit: 20, offset, q } }, signal })),
  approvalMappings: (config_id: number, kind: MappingKind, signal: AbortSignal, offset = 0, q = '') => result(erpApi.GET('/api/v1/integrations/feishu/configs/{config_id}/approval-mappings/{kind}', { params: { path: { config_id, kind }, query: { limit: 20, offset, q } }, signal })),
  saveApprovalMapping: (config_id: number, kind: MappingKind, body: SyncSchema['ApprovalTargetMappingInput']) => result(erpApi.PUT('/api/v1/integrations/feishu/configs/{config_id}/approval-mappings/{kind}', { params: { path: { config_id, kind } }, body })),
  savePersonMapping: (config_id: number, person_id: number, body: SyncSchema['PersonMappingInput']) => result(erpApi.PUT('/api/v1/integrations/feishu/configs/{config_id}/mappings/persons/{person_id}', { params: { path: { config_id, person_id } }, body })),
  saveDepartmentMapping: (config_id: number, department_id: number, body: SyncSchema['DepartmentMappingInput']) => result(erpApi.PUT('/api/v1/integrations/feishu/configs/{config_id}/mappings/departments/{department_id}', { params: { path: { config_id, department_id } }, body })),
  savePositionMapping: (config_id: number, position_id: number, body: SyncSchema['PositionMappingInput']) => result(erpApi.PUT('/api/v1/integrations/feishu/configs/{config_id}/mappings/positions/{position_id}', { params: { path: { config_id, position_id } }, body })),
  targets: async (kind: MappingKind, q: string, signal: AbortSignal) => {
    if (kind === 'persons') {
      const rows = await domain.people({ search: q, limit: 100, offset: 0 }, signal);
      return rows.items.filter(row => row.status === 'ACTIVE').map(row => ({ id: row.person_id, label: `${row.name} · ${row.employee_no ?? '无工号'}`, version: row.assignment_version, employeeNo: row.employee_no }));
    }
    if (kind === 'departments') return (await domain.departments(signal)).filter(row => row.status === 'ACTIVE' && row.organization_name.includes(q)).map(row => ({ id: row.organization_id, label: row.organization_name, version: row.version, employeeNo: null }));
    if (kind === 'work-locations') {
      const rows = await result(erpApi.GET('/api/v1/organization/work-locations', { signal }));
      return rows.items.filter(row => row.status === 'IN_USE' && row.name.includes(q)).map(row => ({ id: row.id, label: row.name, version: row.version, employeeNo: null }));
    }
    return (await domain.positions(signal)).filter(row => row.status === 'ACTIVE' && row.position_name.includes(q)).map(row => ({ id: row.position_id, label: row.position_name, version: row.version, employeeNo: null }));
  },
};
