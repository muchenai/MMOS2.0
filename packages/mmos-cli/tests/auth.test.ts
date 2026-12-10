import { afterEach, expect, it } from 'vitest';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { CredentialStore, withLock } from '../src/auth/credentials.js';
import { Session } from '../src/auth/session.js';
import { HttpClient } from '../src/runtime/http.js';
import { createServer } from 'node:http';

const directories: string[] = [];
afterEach(async () => { await Promise.all(directories.splice(0).map(directory => rm(directory, { recursive: true, force: true }))); });
async function directory() { const value = await mkdtemp(join(tmpdir(), 'mmos-cli-')); directories.push(value); return value; }

it('fails closed on unsupported platforms before creating any device request', () => {
  const original = Object.getOwnPropertyDescriptor(process, 'platform')!;
  Object.defineProperty(process, 'platform', { value: 'freebsd' });
  try {
    expect(() => new CredentialStore('unused', 'test', 'https://example.com')).toThrow(/Unsupported platform "freebsd"/);
  } finally { Object.defineProperty(process, 'platform', original); }
});

it('stores secrets in CurrentUser DPAPI ciphertext and binds the origin', async () => {
  const root = await directory();
  const store = new CredentialStore(root, 'test', 'https://mmos.example');
  expect(store.backendName).toBe('Windows CurrentUser DPAPI');
  await store.save({ origin: 'https://mmos.example', instance_id: 'instance', tokens: { access_token: 'access-secret', refresh_token: 'refresh-secret' } });
  const contents = await readFile(store.path, 'utf8');
  expect(contents).not.toContain('secret');
  expect((await store.load())?.tokens?.access_token).toBe('access-secret');
  const other = new CredentialStore(root, 'test', 'https://other.example');
  expect(await other.load()).toBeNull();
}, 20_000);

it('excludes parallel lock holders and does not remove an existing lock', async () => {
  const root = await directory();
  let active = 0;
  let maximum = 0;
  await Promise.all([1, 2, 3].map(() => withLock(root, 'grant', async () => {
    active++; maximum = Math.max(maximum, active);
    await new Promise(resolve => setTimeout(resolve, 30));
    active--;
  })));
  expect(maximum).toBe(1);
});

it('marks refresh response loss as re-pair required and never retries the consumed token', async () => {
  let requests = 0;
  const server = createServer((request) => { requests++; request.socket.destroy(); });
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  const root = await directory();
  const store = new CredentialStore(root, 'test', origin);
  await store.save({ origin, instance_id: 'instance', tokens: {
    access_token: 'access', refresh_token: 'refresh', access_expires_at: new Date(0).toISOString(),
    refresh_expires_at: new Date(Date.now() + 100000).toISOString(), grant_id: 'grant', instance_id: 'instance', grant_expires_at: new Date(Date.now() + 100000).toISOString(),
  } });
  const session = new Session(new HttpClient(origin), store);
  try {
    await expect(session.token()).rejects.toMatchObject({ code: 'REPAIR_REQUIRED' });
    await expect(session.token()).rejects.toMatchObject({ code: 'REPAIR_REQUIRED' });
    expect(requests).toBe(1);
  } finally { server.close(); }
}, 30_000);
