// @vitest-environment node
import { afterEach, expect, it, vi } from 'vitest';

vi.mock('../../shared/api/client', async () => {
  const { createErpApiClient } = await import('@mmos/api-client');
  return { erpApi: createErpApiClient({ baseUrl: 'http://127.0.0.1', getCsrfToken: () => 'test-csrf' }) };
});
afterEach(() => vi.unstubAllGlobals());

it('生成客户端实际序列化带 CSRF 的 multipart，多份同名 files 保留顺序和文件内容', async () => {
  const transport = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    expect(url.pathname).toBe('/api/v1/payroll/statutory-batches/stage');
    expect(Object.fromEntries(url.searchParams)).toEqual({ salary_month: '2026-12', fee_month: '2026-11', entity_id: '8', idempotency_key: 'c296f068-1345-47b9-986d-ad8b4ec8327f' });
    expect(request.method).toBe('POST');
    expect(request.credentials).toBe('include');
    expect(request.headers.get('X-CSRFToken')).toBe('test-csrf');
    expect(request.headers.get('content-type')).toMatch(/^multipart\/form-data; boundary=/);
    const form = await request.formData();
    expect([...form.keys()]).toEqual(['files', 'files']);
    const contents = await Promise.all(form.getAll('files').map(async file => typeof file === 'string' ? file : [file.name, await file.text()]));
    expect(contents).toEqual([['fixture-a.xls', 'first'], ['fixture-b.xlsx', 'second']]);
    return Response.json({ id: 37 });
  });
  vi.stubGlobal('fetch', transport);
  const { monthlyTrialApi } = await import('./monthlyTrialApi');
  const result = await monthlyTrialApi.stage({ salary_month: '2026-12', fee_month: '2026-11', entity_id: 8, idempotency_key: 'c296f068-1345-47b9-986d-ad8b4ec8327f' },
    [new File(['first'], 'fixture-a.xls'), new File(['second'], 'fixture-b.xlsx')]);
  expect(result.id).toBe(37);
  expect(transport).toHaveBeenCalledTimes(1);
});
