// @vitest-environment node
import { afterEach, expect, it, vi } from 'vitest';

vi.mock('../../shared/api/client', async () => {
  const { createErpApiClient } = await import('@mmos/api-client');
  return { erpApi: createErpApiClient({ baseUrl: 'http://127.0.0.1', getCsrfToken: () => 'synthetic-csrf' }) };
});
afterEach(() => vi.unstubAllGlobals());

it('生成客户端按二进制下载模板，POST 不把文件内容或敏感列写进 URL', async () => {
  const expected = { batch_id: 2, month: '2026-12', row_count: 1, source_sha256: 'f'.repeat(64) };
  const key = 'c07e594a-6bfe-4b41-9246-6ee55c1a07ab';
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    expect(request.credentials).toBe('include');
    if (request.method === 'GET') {
      expect(url.pathname).toBe('/api/v1/payroll/arrears/template');
      return new Response(new Uint8Array([80, 75, 3, 4]));
    }
    expect(url.pathname).toBe('/api/v1/payroll/arrears/import');
    expect(Object.fromEntries(url.searchParams)).toEqual({ month: '2026-12', idempotency_key: key });
    expect(request.headers.get('X-CSRFToken')).toBe('synthetic-csrf');
    expect(request.headers.get('content-type')).toMatch(/^multipart\/form-data; boundary=/);
    const form = await request.formData();
    expect([...form.keys()]).toEqual(['file']);
    const uploaded = form.get('file') as File;
    expect(uploaded.name).toBe('payroll-arrears.xlsx');
    expect(await uploaded.text()).toBe('synthetic workbook bytes');
    return Response.json(expected);
  }));
  const { arrearsApi } = await import('./arrearsApi');
  const blob = await arrearsApi.template();
  expect(Array.from(new Uint8Array(await blob.arrayBuffer()))).toEqual([80, 75, 3, 4]);
  expect(await arrearsApi.importFile('2026-12', key, new File(['synthetic workbook bytes'], 'standard.xlsx'))).toEqual(expected);
});
