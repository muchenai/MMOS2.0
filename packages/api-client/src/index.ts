import createClient from 'openapi-fetch';

import type { paths } from './generated/schema';

export type { components, operations, paths } from './generated/schema';

export interface ErpApiClientOptions {
  baseUrl?: string;
}

export function createErpApiClient(options: ErpApiClientOptions = {}) {
  return createClient<paths>({
    baseUrl: options.baseUrl ?? '',
    credentials: 'include',
  });
}
