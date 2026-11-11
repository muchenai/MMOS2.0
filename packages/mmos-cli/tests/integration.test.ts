import { afterEach, expect, it } from 'vitest';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import { mkdtemp, rm, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { CredentialStore, withLock } from '../src/auth/credentials.js';
import { Session } from '../src/auth/session.js';
import { HttpClient } from '../src/runtime/http.js';
import { result } from '../src/runtime/output.js';
import { ProfileStore } from '../src/runtime/profile.js';

const execute = promisify(execFile);
const entry = fileURLToPath(new URL('../dist/main.js', import.meta.url));
const directories: string[] = [];
const servers: ReturnType<typeof createServer>[] = [];
afterEach(async () => {
  for (const server of servers.splice(0)) server.close();
  await Promise.all(directories.splice(0).map(directory => rm(directory, { recursive: true, force: true })));
});
async function setup(handler: (request: IncomingMessage, response: ServerResponse) => void) {
  const server = createServer(handler); servers.push(server);
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  const directory = await mkdtemp(join(tmpdir(), 'mmos-integration-')); directories.push(directory);
  const store = new CredentialStore(directory, 'test', origin);
  const session = new Session(new HttpClient(origin), store);
  await new ProfileStore(directory).add('test', origin);
  return { origin, directory, store, session };
}
const future = () => new Date(Date.now() + 100_000).toISOString();
function tokens() { return { grant_id: 'grant', instance_id: 'instance', access_token: 'secret-access', refresh_token: 'secret-refresh', access_expires_at: future(), refresh_expires_at: future(), grant_expires_at: future() }; }
function json(response: ServerResponse, value: unknown, status = 200) { response.writeHead(status, { 'Content-Type': 'application/json' }); response.end(JSON.stringify(value)); }
async function invoke(directory: string, argv: string[]) {
  try { return { ...(await execute(process.execPath, [entry, ...argv], { env: { ...process.env, MMOS_CLI_HOME: directory } })), code: 0 }; }
  catch (error) { return error as { stdout: string; stderr: string; code: number }; }
}

it('no-wait stores private device state securely and prints only safe verification fields', async () => {
  const context = await setup((_, response) => json(response, result({ id: 'device', instance_id: 'instance', device_secret: 'private-device', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() })));
  const response = await invoke(context.directory, ['auth', 'login', '--no-wait']);
  expect(response.code).toBe(0);
  expect(JSON.parse(response.stdout).data).toMatchObject({ request_id: 'device', verification_code: 'ABC123' });
  expect(response.stdout + response.stderr + await readFile(context.store.path, 'utf8')).not.toContain('private-device');
  expect((await context.store.load())?.pending?.device_secret).toBe('private-device');
});

it('requires logout before replacing usable credentials', async () => {
  let calls = 0;
  const context = await setup((_, response) => { calls++; json(response, result({})); });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  await expect(context.session.login()).rejects.toMatchObject({ code: 'LOGOUT_REQUIRED' });
  expect(calls).toBe(0);
  expect((await context.store.load())?.tokens?.grant_id).toBe('grant');
});

it('permits fresh pairing after the absolute grant expiry', async () => {
  const context = await setup((_, response) => json(response, result({ id: 'device', instance_id: 'instance', device_secret: 'private-device', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() })));
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: { ...tokens(), grant_expires_at: new Date(0).toISOString() } });
  expect((await context.session.login()).ok).toBe(true);
});

it('logout without local credentials makes no remote revocation claim', async () => {
  const context = await setup(() => { throw new Error('Unexpected network request'); });
  expect((await context.session.logout()).data).toEqual({ authenticated: false });
});

it('cancels a lost pairing once and retains pending state on cancellation failure', async () => {
  let calls = 0;
  const context = await setup((_, response) => { calls++; json(response, { ...result(null), ok: false, error: { type: 'request_error', code: 'TEMPORARY_FAILURE', retryable: true, hint: 'Unavailable' } }, 503); });
  await context.store.save({ origin: context.origin, instance_id: 'instance', repair_required: true, pending: { id: 'device', instance_id: 'instance', device_secret: 'private-device', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future(), device_name: 'test', scopes: [], status: 'PENDING', object_scope: 'all' } });
  await expect(context.session.login()).rejects.toMatchObject({ code: 'PAIRING_CANCEL_FAILED' });
  expect(calls).toBe(1);
  expect((await context.store.load())?.pending?.id).toBe('device');
});

it('preserves unresolved grant metadata during refresh-loss re-pairing', async () => {
  const context = await setup((_, response) => json(response, result({ id: 'device', instance_id: 'instance', device_secret: 'private-device', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() })));
  await context.store.save({ origin: context.origin, instance_id: 'instance', repair_required: true, tokens: tokens() });
  const response = await context.session.login();
  expect(response.data).toMatchObject({ previous_grant_id: 'grant', revoke_uri: `${context.origin}/cli/devices` });
  expect(await context.store.load()).toMatchObject({ recovery: { previous_grant_id: 'grant' } });
  expect(response).not.toHaveProperty('data.revoked');
});

it('rejects malformed token fields before persisting or exposing them', async () => {
  const context = await setup((_, response) => json(response, result({ ...tokens(), access_token: 123, grant_expires_at: 'invalid' })));
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: { ...tokens(), access_expires_at: new Date(0).toISOString() } });
  await expect(context.session.token()).rejects.toMatchObject({ code: 'REPAIR_REQUIRED' });
  expect((await context.store.load())?.tokens?.access_token).toBe('secret-access');
});

it('token exchange response loss requires fresh pairing without a second exchange', async () => {
  let calls = 0;
  const context = await setup(request => { calls++; request.socket.destroy(); });
  await context.store.save({ origin: context.origin, instance_id: 'instance', pending: { id: 'device', instance_id: 'instance', device_secret: 'private-device', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future(), device_name: 'test', scopes: [], status: 'PENDING', object_scope: 'all' } });
  await expect(context.session.wait('device')).rejects.toMatchObject({ code: 'REPAIR_REQUIRED' });
  await expect(context.session.wait('device')).rejects.toMatchObject({ code: 'REPAIR_REQUIRED' });
  expect(calls).toBe(1);
});

it('bounded paging keeps the next offset and exits 12 when truncated', async () => {
  let calls = 0;
  const context = await setup((request, response) => {
    expect(request.headers.authorization).toBe('Bearer secret-access');
    calls++;
    json(response, result({ count: 10, items: [{ project_id: calls }], has_more: true, next_offset: calls, pages_read: 1, truncated: false }));
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  const response = await invoke(context.directory, ['project', 'list', '--page-all', '--max-pages', '2', '--limit', '1']);
  expect(response.code).toBe(12);
  expect(JSON.parse(response.stdout).data).toMatchObject({ items: [{ project_id: 1 }, { project_id: 2 }], pages_read: 2, truncated: true, next_offset: 2 });
  expect(calls).toBe(2);
});

it('failed logout retains credentials and returns the remote failure', async () => {
  const context = await setup((_, response) => json(response, { ...result(null), ok: false, error: { type: 'request_error', code: 'TEMPORARY_FAILURE', retryable: true, hint: 'Unavailable' } }, 503));
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  const response = await invoke(context.directory, ['auth', 'logout']);
  expect(response.code).toBe(6);
  expect(JSON.parse(response.stdout).ok).toBe(false);
  expect((await context.store.load())?.tokens?.grant_id).toBe('grant');
});

it('malformed logout confirmation preserves the local credentials', async () => {
  const context = await setup((_, response) => json(response, result({ revoked: false })));
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  await expect(context.session.logout()).rejects.toMatchObject({ code: 'PROTOCOL_MISMATCH' });
  expect((await context.store.load())?.tokens?.grant_id).toBe('grant');
});

it('current-grant logout preserves unresolved recovery metadata', async () => {
  const context = await setup((_, response) => json(response, result({ revoked: true })));
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens(), recovery: { previous_grant_id: 'older-grant' } });
  expect((await context.session.logout()).data).toMatchObject({ revoked: true, previous_grant_id: 'older-grant' });
  expect(await context.store.load()).toMatchObject({ recovery: { previous_grant_id: 'older-grant' } });
  expect((await context.store.load())?.tokens).toBeUndefined();
});

it('refresh re-reads credentials under a cross-process exclusive lock', async () => {
  let calls = 0;
  const context = await setup((_, response) => { calls++; json(response, result(tokens())); });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: { ...tokens(), access_expires_at: new Date(0).toISOString() } });
  const program = `import { CredentialStore } from ${JSON.stringify(new URL('../dist/auth/credentials.js', import.meta.url).href)}; import { Session } from ${JSON.stringify(new URL('../dist/auth/session.js', import.meta.url).href)}; import { HttpClient } from ${JSON.stringify(new URL('../dist/runtime/http.js', import.meta.url).href)}; const [directory, origin] = process.argv.slice(1); await new Session(new HttpClient(origin), new CredentialStore(directory, 'test', origin)).token();`;
  await Promise.all([1, 2].map(() => execute(process.execPath, ['--input-type=module', '-e', program, context.directory, context.origin])));
  expect(calls).toBe(1);
}, 20_000);

it('an existing foreign lock times out without deleting its file', async () => {
  const context = await setup(() => {});
  let release!: () => void;
  const held = withLock(context.directory, 'foreign', () => new Promise<void>(resolve => { release = resolve; }));
  while (!release) await new Promise(resolve => setTimeout(resolve, 5));
  await expect(withLock(context.directory, 'foreign', async () => {}, 1)).rejects.toMatchObject({ code: 'CREDENTIAL_LOCKED' });
  release(); await held;
});

it('stdin JSON input is validated in a child process', async () => {
  const directory = await mkdtemp(join(tmpdir(), 'mmos-stdin-')); directories.push(directory);
  const response = await new Promise<{ output: string; code: number | null }>(resolve => {
    const child = spawn(process.execPath, [entry, 'call', 'project.get', '--data', '-', '--dry-run'], { env: { ...process.env, MMOS_CLI_HOME: directory }, stdio: ['pipe', 'pipe', 'pipe'] });
    let output = ''; child.stdout.on('data', chunk => { output += chunk; }); child.stderr.resume();
    child.on('close', code => resolve({ output, code })); child.stdin.end('{"id":8}');
  });
  expect(response.code).toBe(0);
  expect(JSON.parse(response.output).data.params).toEqual({ id: 8 });
});
