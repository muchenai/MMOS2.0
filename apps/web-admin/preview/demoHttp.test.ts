// @vitest-environment node
import { afterAll, beforeAll, expect, it } from 'vitest';
import { createServer, type ViteDevServer } from 'vite';
import { interactiveDemo } from '../vite.demo.config';

let server: ViteDevServer;
let origin: string;
beforeAll(async () => {
  server = await createServer({
    configFile: false,
    envDir: false,
    plugins: [interactiveDemo()],
    optimizeDeps: { noDiscovery: true, entries: [] },
    server: { host: '127.0.0.1', port: 0, cors: false },
  });
  await server.listen();
  const address = server.httpServer!.address();
  if (!address || typeof address === 'string') throw Error('No preview listener');
  origin = 'http://127.0.0.1:' + address.port;
});
afterAll(async () => {
  await server?.close();
});

it('accepts a local form and makes it visible through the normal HTTP endpoints', async () => {
  const collection = origin + '/api/v1/annotation-projects/requirements';
  const created = await fetch(collection, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: '离线验收样本', customer_id: 1, idempotency_key: 'sample-http' }),
  });
  expect(created.ok).toBe(true);
  const row = await created.json();
  expect(await fetch(collection + '/' + row.id).then((r) => r.json())).toMatchObject({ name: '离线验收样本' });
  const result = await fetch(collection + '?search=' + encodeURIComponent('离线验收样本')).then((r) =>
    r.json(),
  );
  expect(result.items).toHaveLength(1);
  const denied = await fetch(collection, {
    method: 'POST',
    headers: { Origin: 'http://other.invalid', 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: '跨站测试' }),
  });
  expect(denied.status).toBe(403);
  const after = await fetch(collection + '?search=' + encodeURIComponent('跨站测试')).then((r) => r.json());
  expect(after.items).toHaveLength(0);
});
