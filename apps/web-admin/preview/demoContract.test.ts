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
    const path = resolvePath(r.path, sampleParams(r)),
      response = new DemoStore().dispatch(r.method, new URL(path, 'http://localhost'),
        r.method === 'PUT' && path.endsWith('/member-permissions') ? {version:1,defaults:{PA:[],QA:[]},members:[]} : {});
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
