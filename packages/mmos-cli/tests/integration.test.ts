import { afterEach, expect, it } from 'vitest';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import { mkdtemp, rm, readFile, writeFile } from 'node:fs/promises';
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

it('routes real CLI multipart and both upload recovery commands through the dedicated upload protocol', async () => {
  const paths: string[] = [];
  const context = await setup(async (request, response) => {
    paths.push(request.url!);
    let body = '';
    for await (const chunk of request) body += chunk.toString('utf8');
    if (request.url === '/api/v1/assistant/files/upload') {
      expect(body).toContain('filename="中文.pdf"');
      json(response, result({ file_id: 1, project_id: 1, original_name: '中文.pdf', purpose: 'INVOICE', content_type: 'application/pdf', size: 9 }));
    } else {
      expect(JSON.parse(body)).toEqual({ idempotency_key: 'upload-1' });
      json(response, result({ status: 'NOT_OBSERVED' }));
    }
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  const file = join(context.directory, '中文.pdf');
  await writeFile(file, '%PDF-test');
  const uploaded = await invoke(context.directory, ['call', 'file.upload', '--project-id', '1', '--purpose', 'INVOICE', '--file', file, '--idempotency-key', 'upload-1']);
  expect(uploaded.code).toBe(0);
  expect(uploaded.stderr).toBe('');
  expect(JSON.parse(uploaded.stdout)).toMatchObject({ ok: true, data: { file_id: 1 } });
  for (const command of [['file', 'upload-result'], ['operation', 'result', '--command-id', 'file.upload']]) {
    const response = await invoke(context.directory, [...command, '--idempotency-key', 'upload-1']);
    expect(response.code).toBe(0);
    expect(JSON.parse(response.stdout).data.status).toBe('NOT_OBSERVED');
  }
  expect(paths).toEqual(['/api/v1/assistant/files/upload', '/api/v1/assistant/files/uploads/lookup', '/api/v1/assistant/files/uploads/lookup']);
}, 20_000);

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
  const context = await setup((_, response) => { calls++; json(response, result({ instance_id: 'instance' })); });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  await expect(context.session.login()).rejects.toMatchObject({ code: 'LOGOUT_REQUIRED' });
  expect(calls).toBe(1);
  expect((await context.store.load())?.tokens?.grant_id).toBe('grant');
});

it('expired pending pairing permits new login and preserves unresolved request guidance', async () => {
  const paths: string[] = [];
  const context = await setup((request, response) => {
    paths.push(request.url!);
    json(response, result({ id: 'new-device', instance_id: 'instance', device_secret: 'new-secret', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() }));
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', pending: { id: 'expired-device', instance_id: 'instance', device_secret: 'old-secret', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: new Date(0).toISOString(), device_name: 'test', scopes: [], status: 'PENDING', object_scope: 'all' } });
  expect((await context.session.login()).data).toMatchObject({ request_id: 'new-device', previous_request_id: 'expired-device', revoke_uri: `${context.origin}/cli/devices` });
  expect(paths).toEqual(['/api/v1/iam/cli/device-requests']);
  expect((await context.store.load())?.recovery).toMatchObject({ previous_request_id: 'expired-device' });
});

it('expired pending logout retains only management guidance without claiming cancellation', async () => {
  let calls = 0;
  const context = await setup((_, response) => { calls++; json(response, result({})); });
  await context.store.save({ origin: context.origin, instance_id: 'instance', pending: { id: 'expired-device', instance_id: 'instance', device_secret: 'old-secret', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: new Date(0).toISOString(), device_name: 'test', scopes: [], status: 'PENDING', object_scope: 'all' } });
  const response = await context.session.logout();
  expect(response.data).toMatchObject({ authenticated: false, previous_request_id: 'expired-device', revoke_uri: `${context.origin}/cli/devices` });
  expect(response.data).not.toHaveProperty('cancelled');
  expect(calls).toBe(0);
  expect((await context.store.load())?.pending).toBeUndefined();
});

it('login directly verifies a browser-revoked grant before replacing it', async () => {
  const context = await setup((request, response) => {
    if (request.url?.endsWith('/session')) json(response, { ...result(null), ok: false, error: { type: 'authorization', code: 'AUTHENTICATION_REQUIRED', retryable: false, hint: 'Invalid grant' } }, 401);
    else json(response, result({ id: 'new-device', instance_id: 'instance', device_secret: 'new-secret', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() }));
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  expect((await context.session.login()).data).toMatchObject({ request_id: 'new-device' });
});

it('login refreshes expired access and immediately replaces a browser-revoked grant', async () => {
  const paths: string[] = [];
  const context = await setup((request, response) => {
    paths.push(request.url!);
    if (request.url?.endsWith('/tokens/refresh')) json(response, { ...result(null), ok: false, error: { type: 'authorization', code: 'AUTHENTICATION_REQUIRED', retryable: false, hint: 'Invalid grant' } }, 401);
    else if (request.url?.endsWith('/session')) json(response, { ...result(null), ok: false, error: { type: 'authorization', code: 'ACCESS_EXPIRED', retryable: false, hint: 'Expired access' } }, 401);
    else json(response, result({ id: 'new-device', instance_id: 'instance', device_secret: 'new-secret', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() }));
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: { ...tokens(), access_expires_at: new Date(0).toISOString() } });
  expect((await context.session.login()).data).toMatchObject({ request_id: 'new-device' });
  expect(paths).toEqual(['/api/v1/iam/cli/tokens/refresh', '/api/v1/iam/cli/device-requests']);
});

it('login refreshes expired access but still requires logout for an active grant', async () => {
  const paths: string[] = [];
  const context = await setup((request, response) => {
    paths.push(request.url!);
    if (request.url?.endsWith('/tokens/refresh')) json(response, result({ ...tokens(), access_token: 'new-access', refresh_token: 'new-refresh' }));
    else json(response, result({ instance_id: 'instance' }));
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: { ...tokens(), access_expires_at: new Date(0).toISOString() } });
  await expect(context.session.login()).rejects.toMatchObject({ code: 'LOGOUT_REQUIRED' });
  expect(paths).toEqual(['/api/v1/iam/cli/tokens/refresh', '/api/v1/iam/cli/session']);
  expect((await context.store.load())?.tokens?.refresh_token).toBe('new-refresh');
});

it('login preserves refresh uncertainty when expired-access refresh loses its response', async () => {
  let calls = 0;
  const context = await setup(request => { calls++; request.socket.destroy(); });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: { ...tokens(), access_expires_at: new Date(0).toISOString() } });
  await expect(context.session.login()).rejects.toMatchObject({ code: 'REPAIR_REQUIRED' });
  expect(await context.store.load()).toMatchObject({ repair_required: true });
  expect((await context.store.load())?.auth_invalid).not.toBe(true);
  expect(calls).toBe(1);
});

it('confirmed revoked status permits immediate re-pair without uncertainty metadata', async () => {
  const context = await setup((request, response) => {
    if (request.url?.endsWith('/session')) json(response, { ...result(null), ok: false, error: { type: 'authorization', code: 'AUTHENTICATION_REQUIRED', retryable: false, hint: 'Invalid grant' } }, 401);
    else json(response, result({ id: 'new-device', instance_id: 'instance', device_secret: 'new-secret', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() }));
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  await expect(context.session.status()).rejects.toMatchObject({ code: 'AUTHENTICATION_REQUIRED' });
  expect(await context.store.load()).toMatchObject({ auth_invalid: true, repair_required: false });
  const login = await context.session.login();
  expect(login.data).toMatchObject({ request_id: 'new-device' });
  expect(login.data).not.toHaveProperty('previous_grant_id');
});

it('login probes apparently live grant and preserves it on transport failure', async () => {
  const context = await setup(request => request.socket.destroy());
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  await expect(context.session.login()).rejects.toMatchObject({ code: 'TRANSPORT_ERROR' });
  expect((await context.store.load())?.auth_invalid).toBeUndefined();
});

it('business revocation marks auth invalid and enables immediate re-pair', async () => {
  const context = await setup((request, response) => {
    if (request.url?.includes('/assistant/')) json(response, { ...result(null), ok: false, error: { type: 'authorization', code: 'AUTHENTICATION_REQUIRED', retryable: false, hint: 'Invalid grant' } }, 401);
    else json(response, result({ id: 'new-device', instance_id: 'instance', device_secret: 'new-secret', interval: 2, verification_code: 'ABC123', verification_uri: '/cli/authorize', expires_at: future() }));
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  expect((await invoke(context.directory, ['project', 'get', '--id', '1'])).code).toBe(3);
  expect((await context.store.load())?.auth_invalid).toBe(true);
  expect((await invoke(context.directory, ['auth', 'login', '--no-wait'])).code).toBe(0);
});

it('pagination beyond the schema offset boundary preserves read data and exits 12', async () => {
  const context = await setup((_, response) => json(response, result({ count: 100001, items: [{ project_id: 1 }], has_more: true, next_offset: 100001 })));
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  const response = await invoke(context.directory, ['project', 'list', '--page-all']);
  expect(response.code).toBe(12);
  expect(JSON.parse(response.stdout).data).toMatchObject({ items: [{ project_id: 1 }], truncated: true, next_offset: 100001 });
});

it.each([500, 502, 504])('valid HTTP %s envelopes use exit 6 and preserve request ID', async status => {
  const context = await setup((_, response) => json(response, { ...result(null), ok: false, error: { type: 'request_error', code: 'SERVER_FAILURE', retryable: true, hint: 'Unavailable' } }, status));
  await expect(new HttpClient(context.origin).request('/failure')).rejects.toMatchObject({ exitCode: 6, envelope: { error: { code: 'SERVER_FAILURE' }, meta: { contract_version: '1' } } });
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
it('call file.download reads its payload and streams to the explicit output', async () => {
  const paths: string[] = [];
  const context = await setup((request, response) => {
    paths.push(request.url!);
    expect(request.headers.authorization).toBe('Bearer secret-access');
    response.writeHead(200, { 'Content-Type': 'application/octet-stream' });
    response.end('downloaded bytes');
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  const payload = join(context.directory, 'payload.json');
  const output = join(context.directory, 'output.txt');
  await writeFile(payload, JSON.stringify({ id: 23 }));
  const response = await invoke(context.directory, ['call', 'file.download', '--data', '@' + payload, '--output', output]);
  expect(response.code).toBe(0);
  expect(paths).toEqual(['/api/v1/assistant/files/23/download']);
  expect(await readFile(output, 'utf8')).toBe('downloaded bytes');
  expect(JSON.parse(response.stdout).data.bytes).toBe(16);
});

it('transmits write revision and key once, preserves PATCH, and looks up by command/key', async () => {
  const calls: {path:string;body:unknown}[] = [];
  const context = await setup((request, response) => {
    let body = '';
    request.on('data', chunk => {body += chunk;});
    request.on('end', () => {
      calls.push({path:request.url!,body:JSON.parse(body)});
      json(response,result({status:'SUCCEEDED',result:{id:1}}));
    });
  });
  await context.store.save({origin:context.origin,instance_id:'instance',tokens:tokens()});
  const file = join(context.directory,'patch.json');
  await writeFile(file,JSON.stringify({id:1,version:2,source_text:null,accepts_part_time:false}));
  expect((await invoke(context.directory,['requirement','update','--data',`@${file}`,'--idempotency-key','patch-1'])).code).toBe(0);
  expect(calls[0]).toEqual({path:'/api/v1/assistant/commands/requirement.update/invoke',body:{params:{id:1,version:2,source_text:null,accepts_part_time:false},operation_revision:'1',idempotency_key:'patch-1'}});
  expect((await invoke(context.directory,['operation','result','--command-id','requirement.update','--idempotency-key','patch-1'])).code).toBe(0);
  expect(calls[1]).toEqual({path:'/api/v1/assistant/executions/lookup',body:{command_id:'requirement.update',idempotency_key:'patch-1'}});
});
it('stops on conflict without changing version or key and reports server lock uncertainty as exit6', async () => {
  let calls = 0;
  const context = await setup((_,response) => {
    calls++;
    json(response,{...result(null),ok:false,error:{type:'conflict',code:calls===1?'VERSION_CONFLICT':'EXECUTION_OUTCOME_UNKNOWN',retryable:false,hint:'read state'}},409);
  });
  await context.store.save({origin:context.origin,instance_id:'instance',tokens:tokens()});
  const args = ['requirement','submit','--id','1','--version','1','--idempotency-key','submit-1'];
  expect((await invoke(context.directory,args)).code).toBe(5);
  expect(calls).toBe(1);
  const unknown = await invoke(context.directory,args);
  expect(unknown.code).toBe(6);
  expect(JSON.parse(unknown.stdout).error.code).toBe('EXECUTION_OUTCOME_UNKNOWN');
  expect(calls).toBe(2);
});
it('validates writes locally in dry-run with no profile, credentials or HTTP calls', async () => {
  let calls = 0;
  const context = await setup((_, response)=>{calls++;json(response,result({}));});
  const response = await invoke(context.directory,['requirement','update','--id','1','--version','2','--idempotency-key','patch-1','--dry-run']);
  expect(response.code).toBe(0);
  expect(JSON.parse(response.stdout).data).toMatchObject({params:{id:1,version:2},idempotency_key:'patch-1',dry_run:true});
  expect(calls).toBe(0);
});

it.each(['proxy HTML', 'truncated JSON', 'disconnect'] as const)('recovers committed write after %s through lookup without repeating the business request', async failure => {
  const calls: { path: string; body: unknown }[] = [];
  const context = await setup((request, response) => {
    let body = '';
    request.on('data', chunk => { body += chunk; });
    request.on('end', () => {
      calls.push({ path: request.url!, body: JSON.parse(body) });
      if (request.url?.endsWith('/invoke')) {
        if (failure === 'disconnect') { request.socket.destroy(); return; }
        response.writeHead(failure === 'proxy HTML' ? 504 : 200);
        response.end(failure === 'proxy HTML' ? '<html>upstream timeout</html>' : '{"ok":true,"data":');
      } else json(response, result({ status: 'SUCCEEDED', result: { id: 1 } }));
    });
  });
  await context.store.save({ origin: context.origin, instance_id: 'instance', tokens: tokens() });
  const failed = await invoke(context.directory, ['requirement', 'submit', '--id', '1', '--version', '1', '--idempotency-key', 'submit-original']);
  expect(failed.code).toBe(6);
  expect(JSON.parse(failed.stdout).error).toMatchObject({ code: 'EXECUTION_OUTCOME_UNKNOWN', hint: expect.stringContaining('operation result --command-id requirement.submit --idempotency-key submit-original') });
  expect(calls).toHaveLength(1);
  const recovered = await invoke(context.directory, ['operation', 'result', '--command-id', 'requirement.submit', '--idempotency-key', 'submit-original']);
  expect(recovered.code).toBe(0);
  expect(JSON.parse(recovered.stdout).data).toMatchObject({ status: 'SUCCEEDED', result: { id: 1 } });
  expect(calls).toEqual([
    { path: '/api/v1/assistant/commands/requirement.submit/invoke', body: { params: { id: 1, version: 1 }, operation_revision: '1', idempotency_key: 'submit-original' } },
    { path: '/api/v1/assistant/executions/lookup', body: { command_id: 'requirement.submit', idempotency_key: 'submit-original' } },
  ]);
});
