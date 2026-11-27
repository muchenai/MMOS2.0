// @vitest-environment node
import { expect, it } from 'vitest';
import { DemoStore } from './demoStore';
import { routes, resolvePath, sampleParams } from './demoRoutes';
import { isRow, refName, reference, type Shape } from './contractSamples';

function violations(value: unknown, shape: Shape, at: string): string[] {
  if (shape.$ref) return violations(value, reference(refName(shape)), at);
  const alternatives = shape.anyOf ?? shape.oneOf;
  if (alternatives) {
    const options = alternatives.map((s) => violations(value, s, at));
    return options.sort((a, b) => a.length - b.length)[0] ?? [];
  }
  if (shape.enum && !shape.enum.includes(value)) return [at + ' enum ' + JSON.stringify(value)];
  if (shape.const !== undefined && value !== shape.const) return [at + ' const'];
  if (shape.type === 'array')
    return Array.isArray(value)
      ? value.flatMap((v, i) => violations(v, shape.items ?? {}, at + '[' + i + ']'))
      : [at + ' must be array'];
  if (shape.type === 'object') {
    if (!isRow(value)) return [at + ' must be object'];
    const missing = (shape.required ?? [])
      .filter((key) => !(key in value))
      .map((key) => at + '.' + key + ' is required');
    return [
      ...missing,
      ...Object.entries(value).flatMap(([k, v]) =>
        shape.properties?.[k] ? violations(v, shape.properties[k], at + '.' + k) : [],
      ),
    ];
  }
  if (
    (shape.type === 'null' && value !== null) ||
    (shape.type === 'integer' && !Number.isInteger(value)) ||
    (['string', 'number', 'boolean'].includes(shape.type ?? '') && typeof value !== shape.type)
  )
    return [at + ' must be ' + shape.type];
  return [];
}
it('returns contract-shaped JSON for declared read and write operations', () => {
  const failures: string[] = [];
  for (const r of routes.filter((r) => r.shape && r.shape.format !== 'binary')) {
    const isOutputConfig = r.path.includes('/{project_id}/output-config');
    const params = sampleParams(r);
    if (isOutputConfig) params.project_id = '13';
    const path = resolvePath(r.path, params);
    const url = 'https://demo.feishu.cn/base/DemoOutput?table=tblDaily&view=vewAll';
    let input = {};
    if (r.method === 'POST' && r.path.endsWith('/projects/{project_id}/reassign')) input = { version: 1, pm_id: 12, reason: '项目交接' };
    if (isOutputConfig && path.endsWith('/source-options')) input = { url };
    else if (isOutputConfig && (r.method === 'PUT' || path.endsWith('/preview')))
      input = { version: 1, kind: 'FEISHU', table_url: url };
    else if (r.method === 'PUT' && path.endsWith('/member-permissions'))
      input = {version:1,defaults:{PA:[],QA:[]},members:[]};
    const response = new DemoStore().dispatch(r.method, new URL(path, 'http://localhost'), input);
    if (response.type || response.status === 302) continue;
    // These commands validate versions, required fields and the current workflow state.
    // Their success responses are covered by the acceptance and receipt workflow tests.
    if (r.method !== 'GET' && (/\/acceptances(?:\/|$)/.test(path) || /\/settlement\/invoices\/\d+\/receipts$/.test(path)) && response.status >= 400) {
      expect([409, 422]).toContain(response.status);
      expect(response.body).toMatchObject({ detail: expect.any(String) });
      continue;
    }
    for (const msg of violations(response.body, r.shape!, path).slice(0, 4)) failures.push(msg);
  }
  expect(failures).toEqual([]);
});
