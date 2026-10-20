import type { components } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';
import { linkError } from './presentation';

export type LinkSchema = components['schemas'];
export type LinkPerson = LinkSchema['PersonLinkPersonOut'];
export type LinkBatch = LinkSchema['PersonLinkBatchOut'];
export type LinkItem = LinkSchema['PersonLinkItemOut'];
export type Profile = 'login' | 'hr';
export const LINK_ACCESS_LOST = 'erp:person-link-access-lost';
const read = <T>(request: Parameters<typeof result<T>>[0]): Promise<T> => result(request.then(response => {
  if (response.response.ok) return response;
  const error = response.error;
  const code = error && typeof error === 'object' && 'detail' in error && typeof error.detail === 'string' ? error.detail : '';
  return { ...response, error: { detail: linkError(code) } };
}), false);
export const personLinksApi = {
  people: (query: LinkSchema['PersonLinkPeopleQuery'], signal: AbortSignal) => read(erpApi.GET('/api/v1/integrations/feishu/person-links/people', { params: { query }, signal })),
  person: (person_id: number, signal: AbortSignal) => read(erpApi.GET('/api/v1/integrations/feishu/person-links/people/{person_id}', { params: { path: { person_id } }, signal })),
  preview: (body: LinkSchema['PersonLinkPreviewInput']) => read(erpApi.POST('/api/v1/integrations/feishu/person-links/previews', { body })),
  batch: (batch_id: number, signal: AbortSignal) => read(erpApi.GET('/api/v1/integrations/feishu/person-links/previews/{batch_id}', { params: { path: { batch_id } }, signal })),
  items: (batch_id: number, offset: number, signal: AbortSignal) => read(erpApi.GET('/api/v1/integrations/feishu/person-links/previews/{batch_id}/items', { params: { path: { batch_id }, query: { offset, limit: 20 } }, signal })),
  confirm: (batch_id: number, body: LinkSchema['PersonLinkConfirmInput']) => read(erpApi.POST('/api/v1/integrations/feishu/person-links/previews/{batch_id}/confirm', { params: { path: { batch_id } }, body })),
  history: (person_id: number, offset: number, signal: AbortSignal) => read(erpApi.GET('/api/v1/integrations/feishu/person-links/people/{person_id}/history', { params: { path: { person_id }, query: { offset, limit: 20 } }, signal })),
};
