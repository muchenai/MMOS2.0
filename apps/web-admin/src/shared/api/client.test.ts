import { describe, expect, it } from 'vitest';

import { erpApi } from './client';

describe('generated ERP API client', () => {
  it('is available to the web application', () => {
    expect(erpApi.GET).toBeTypeOf('function');
  });
});
