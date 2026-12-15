import { afterEach, expect, it, vi } from 'vitest';
import { createServer, type Server } from 'node:http';
import { mkdtemp, open, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { parseCommand, invocationPayload, mergePayload } from '../src/commands.js';
import { Session } from '../src/auth/session.js';
import { HttpClient } from '../src/runtime/http.js';
import type { CredentialStore } from '../src/auth/credentials.js';
import { uploadFile } from '../src/runtime/upload.js';

const args = ['--project-id', '1', '--purpose', 'EVIDENCE', '--file', '中文.pdf', '--idempotency-key', 'upload-1'];
it('supports multipart flags and --data merging while validating required multipart fields', () => {
  for (const path of [['file', 'upload'], ['call', 'file.upload']]) {
    const command = parseCommand([...path, ...args]);
    expect(invocationPayload(command, command.params)).toMatchObject({ operation_revision: '1', idempotency_key: 'upload-1' });
    const withData = parseCommand([...path, '--data', '-', '--file', '中文.pdf', '--idempotency-key', 'upload-1']);
    expect(mergePayload(withData, { project_id: 1, purpose: 'EVIDENCE', file: 'old.pdf' })).toEqual({
      project_id: 1, purpose: 'EVIDENCE', file: '中文.pdf',
    });
    expect(() => mergePayload(parseCommand([...path, '--data', '-']), { project_id: 1, purpose: 'EVIDENCE' })).toThrow(/Required parameter file/);
    expect(() => parseCommand([...path, ...args.filter((_, index) => index !== 4 && index !== 5)])).toThrow();
    expect(() => parseCommand([...path, ...args.map(value => value === 'EVIDENCE' ? 'OUTPUT' : value)])).toThrow();
  }
});

it('supports --data with optional --file and explicit --flag priority on historical contract multipart commands', async () => {
  const createCmd = parseCommand([
    'hr', 'historical-contract', 'create',
    '--data', '@contract.json', '--file', 'scanned.pdf', '--idempotency-key', 'hc-1',
  ]);
  expect(createCmd.id).toBe('hr.historical-contract.create');
  const createMerged = mergePayload(createCmd, {
    person_id: 42,
    request_key: '11111111-1111-4111-8111-111111111111',
    reason: '补录历史合同',
    contract_number: 'HT-2026-001',
    file: 'ignored.pdf',
  });
  expect(createMerged).toMatchObject({
    person_id: 42,
    reason: '补录历史合同',
    contract_number: 'HT-2026-001',
    file: 'scanned.pdf',
  });
  expect(invocationPayload(createCmd, createMerged)).toMatchObject({
    operation_revision: '1', idempotency_key: 'hc-1',
  });

  const createNoFile = parseCommand([
    'call', 'hr.historical-contract.create', '--data', '-', '--idempotency-key', 'hc-2',
  ]);
  expect(mergePayload(createNoFile, {
    person_id: 42,
    request_key: '11111111-1111-4111-8111-111111111112',
    reason: '无原件补录',
  })).toMatchObject({ person_id: 42, reason: '无原件补录' });

  const updateCmd = parseCommand([
    'hr', 'historical-contract', 'update',
    '--contract-id', '99', '--data', '@update.json', '--file', 'new.pdf', '--idempotency-key', 'hc-upd-1',
  ]);
  const updateMerged = mergePayload(updateCmd, {
    contract_id: 1,
    expected_revision: 1,
    contract_type: 'LABOR',
    contract_number: 'HT-2026-001',
    contract_form: 'NEW',
    affiliation: 'COMPANY',
    reason: '更正扫描件',
  });
  expect(updateMerged.contract_id).toBe(99);
  expect(updateMerged.file).toBe('new.pdf');

  let body = '';
  const { session, file } = await setup(async (request, response) => {
    expect(request.url).toBe('/api/v1/assistant/commands/hr.historical-contract.create/upload');
    expect(request.headers['content-type']).toMatch(/^multipart\/form-data; boundary=/);
    for await (const chunk of request) body += chunk.toString('utf8');
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify({ ok: true, command: 'hr.historical-contract.create', data: { id: 88 }, meta }));
  });
  const response = await session.uploadCommand(
    'hr.historical-contract.create',
    { ...createMerged, file },
    'hc-1',
  );
  expect(response.data).toEqual({ id: 88 });
  expect(body).toContain('name="params_json"');
  expect(body).toContain('"contract_number":"HT-2026-001"');
  expect(body).not.toContain('"file":');
  expect(body).toContain('filename="中文.pdf"');
});

it('preserves backend 422 INVALID_PARAMS Chinese validation hint on multipart upload rejection', async () => {
  const hint = '请上传有效的合同 PDF，文件大小上限为 10 MB';
  const { session, file } = await setup((request, response) => {
    request.resume();
    response.writeHead(422, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({
      ok: false,
      error: { type: 'request_error', code: 'INVALID_PARAMS', retryable: false, hint },
      meta,
    }));
  });
  await expect(
    session.uploadCommand(
      'hr.historical-contract.create',
      {
        person_id: 42,
        request_key: '11111111-1111-4111-8111-111111111111',
        reason: '补录合同',
        file,
      },
      'hc-bad-pdf',
    ),
  ).rejects.toMatchObject({
    code: 'INVALID_PARAMS',
    exitCode: 2,
    message: hint,
    envelope: { ok: false, error: { code: 'INVALID_PARAMS', hint } },
  });
});

let server: Server | undefined;
let directory: string | undefined;
afterEach(async () => {
  server?.closeAllConnections();
  server?.close();
  if (directory) await rm(directory, { recursive: true, force: true });
  vi.restoreAllMocks();
});
async function setup(handler: Parameters<typeof createServer>[0]) {
  directory = await mkdtemp(join(tmpdir(), 'mmos-upload-'));
  server = createServer(handler);
  await new Promise<void>(resolve => server!.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  const session = new Session(new HttpClient(origin), {} as CredentialStore);
  vi.spyOn(session, 'token').mockResolvedValue('secret');
  const file = join(directory, '中文.pdf');
  await writeFile(file, '%PDF-test');
  return { session, file };
}
const receipt = { file_id: 1, project_id: 1, original_name: '中文.pdf', purpose: 'EVIDENCE', size: 9, content_type: 'application/pdf' };
const meta = { request_id: 'request', contract_version: '1' };
it('streams real multipart with Chinese filename and manifest revision to the dedicated endpoint', async () => {
  let body = '';
  const { session, file } = await setup(async (request, response) => {
    expect(request.url).toBe('/api/v1/assistant/files/upload');
    expect(request.headers.authorization).toBe('Bearer secret');
    expect(request.headers['content-type']).toMatch(/^multipart\/form-data; boundary=/);
    for await (const chunk of request) body += chunk.toString('utf8');
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify({ ok: true, data: { ...receipt, storage_key: 'must-not-print' }, meta }));
  });
  const response = await session.upload({ project_id: 1, purpose: 'EVIDENCE', file }, 'upload-1');
  expect(response.data).toEqual(receipt);
  for (const field of ['project_id', 'purpose', 'operation_revision', 'idempotency_key']) expect(body).toContain(`name="${field}"`);
  expect(body).toContain('filename="中文.pdf"');
  expect(body).toContain('%PDF-test');
});
it('preflights missing files and the global 20MiB limit before network IO', async () => {
  let requests = 0;
  const { session, file } = await setup((_request, response) => { requests++; response.end(); });
  await expect(session.upload({ project_id: 1, purpose: 'EVIDENCE', file: `${file}.missing` }, 'upload-1')).rejects.toMatchObject({ code: 'UPLOAD_FILE_UNREADABLE' });
  const handle = await open(file, 'w');
  await handle.truncate(20 * 1024 * 1024 + 1);
  await handle.close();
  await expect(session.upload({ project_id: 1, purpose: 'EVIDENCE', file }, 'upload-1')).rejects.toMatchObject({ code: 'FILE_TOO_LARGE' });
  expect(requests).toBe(0);
});
it.each(['html', 'truncated', '500', 'redirect', 'bad-receipt', 'disconnect'])('preserves original command/key on uncertain %s without retransmission', async mode => {
  let requests = 0;
  const { session, file } = await setup((request, response) => {
    requests++;
    request.resume();
    if (mode === 'disconnect') { request.socket.destroy(); return; }
    if (mode === 'redirect') { response.writeHead(302, { Location: 'https://example.com' }); response.end(); return; }
    if (mode === 'truncated') { response.writeHead(200, { 'Content-Length': '900' }); response.end('{}'); request.socket.destroySoon(); return; }
    response.writeHead(mode === '500' ? 500 : 200, { 'Content-Type': mode === 'html' ? 'text/html' : 'application/json' });
    response.end(mode === 'html' ? '<html>proxy error</html>' : JSON.stringify({ ok: true, data: {}, meta }));
  });
  await expect(session.upload({ project_id: 1, purpose: 'EVIDENCE', file }, 'upload-1')).rejects.toMatchObject({ code: 'EXECUTION_OUTCOME_UNKNOWN', message: expect.stringMatching(/file.upload.*upload-1/) });
  expect(requests).toBe(1);
});
it.each([[409, 'IDEMPOTENCY_CONFLICT', 5], [403, 'SCOPE_DENIED', 4]])('retains trusted %i rejection without replacing key', async (status, code, exitCode) => {
  const { session, file } = await setup((request, response) => {
    request.resume();
    response.writeHead(status, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({ ok: false, error: { type: 'conflict', code, retryable: false, hint: 'Rejected' }, meta }));
  });
  await expect(session.upload({ project_id: 1, purpose: 'EVIDENCE', file }, 'upload-1')).rejects.toMatchObject({ code, exitCode });
});
it.each(['idle', 'total'])('bounds %s timeout and preserves upload recovery identity', async mode => {
  const { session, file } = await setup((request, response) => {
    request.resume();
    response.writeHead(200, { 'Content-Type': 'application/json' });
    if (mode === 'total') {
      const interval = setInterval(() => response.write(' '), 5);
      response.on('close', () => clearInterval(interval));
    } else response.write(' ');
  });
  await expect(uploadFile(session.http.origin, 'secret', { project_id: 1, purpose: 'EVIDENCE', file }, 'upload-timeout', '1',
    { connect: 100, idle: mode === 'idle' ? 20 : 100, total: mode === 'total' ? 40 : 200 })).rejects.toMatchObject({
    code: 'EXECUTION_OUTCOME_UNKNOWN', message: expect.stringContaining('file upload-result --idempotency-key upload-timeout'),
  });
});
it('marks revoked upload credentials invalid through the existing Session authentication path', async () => {
  const { session, file } = await setup((request, response) => {
    request.resume();
    response.writeHead(401, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({ ok: false, error: { type: 'authentication', code: 'AUTHENTICATION_REQUIRED', retryable: false, hint: 'Revoked' }, meta }));
  });
  const state = { tokens: { access_token: 'secret' }, auth_invalid: false };
  const save = vi.fn();
  session.store = { lock: async (action: () => Promise<unknown>) => action(), load: async () => state, save } as unknown as CredentialStore;
  await expect(session.upload({ project_id: 1, purpose: 'EVIDENCE', file }, 'upload-1')).rejects.toMatchObject({ code: 'AUTHENTICATION_REQUIRED', exitCode: 3 });
  expect(state.auth_invalid).toBe(true);
  expect(save).toHaveBeenCalledOnce();
});
