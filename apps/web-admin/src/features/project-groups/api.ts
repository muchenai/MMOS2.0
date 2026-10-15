import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';
export type GroupConfiguration = Schema['GroupConfigurationOut'];
export const groupApi = {
  configurations: (signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/project-groups/configurations', { signal })),
  options: (sync_config_id: number, search: string, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/project-groups/configurations/{sync_config_id}/options', { params: { path: { sync_config_id }, query: { search } }, signal })),
  save: (sync_config_id: number, body: Schema['GroupConfigurationInput']) => result(erpApi.PUT('/api/v1/integrations/project-groups/configurations/{sync_config_id}', { params: { path: { sync_config_id } }, body })),
  project: (project_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/project-groups/projects/{project_id}', { params: { path: { project_id } }, signal })),
};
