import { expect, it, vi } from 'vitest';
import { HttpClient } from '../src/runtime/http.js';
import { result } from '../src/runtime/output.js';

const path = '/api/v1/assistant/commands/requirement.create/invoke';
const body = { params: {}, operation_revision: '1', idempotency_key: 'original-key' };

it.each([
  ['proxy 502', () => new Response('<html>bad gateway</html>', { status: 502 })],
  ['proxy 504', () => new Response('<html>timeout</html>', { status: 504 })],
  ['truncated JSON', () => new Response('{"ok":true,"data":')],
  ['empty text', () => new Response('')],
  ['empty', () => new Response(null, { status: 504 })],
  ['invalid envelope', () => Response.json({ message: 'timeout' })],
  ['oversized', () => new Response('x'.repeat(10_000_001))],
  ['broken stream', () => new Response(new ReadableStream({ start(controller) { controller.error(new Error('connection lost')); } }))],
  ['server envelope', () => Response.json({ ...result(null), ok: false, error: { type: 'server', code: 'SERVER_FAILURE', retryable: false, hint: 'failed after commit' } }, { status: 500 })],
] as const)('write %s reports unknown outcome with original recovery identity', async (_, response) => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => response());
  try {
    await expect(new HttpClient('http://localhost').request(path, body)).rejects.toMatchObject({
      code: 'EXECUTION_OUTCOME_UNKNOWN', exitCode: 6,
      message: expect.stringContaining('operation result --command-id requirement.create --idempotency-key original-key'),
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
  } finally { fetcher.mockRestore(); }
});

it('reports write timeout without retrying', async () => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new DOMException('timeout', 'TimeoutError'));
  try {
    await expect(new HttpClient('http://localhost').request(path, body)).rejects.toMatchObject({ code: 'EXECUTION_OUTCOME_UNKNOWN', exitCode: 6 });
    expect(fetcher).toHaveBeenCalledTimes(1);
  } finally { fetcher.mockRestore(); }
});

it('fails local serialization before sending a write', async () => {
  const circular: Record<string, unknown> = { ...body };
  circular.self = circular;
  const fetcher = vi.spyOn(globalThis, 'fetch');
  try {
    await expect(new HttpClient('http://localhost').request(path, circular)).rejects.toBeInstanceOf(TypeError);
    expect(fetcher).not.toHaveBeenCalled();
  } finally { fetcher.mockRestore(); }
});

it.each([
  [401, 'AUTHENTICATION_REQUIRED', 3], [403, 'SCOPE_DENIED', 4],
  [409, 'VERSION_CONFLICT', 5], [422, 'INVALID_PARAMS', 2], [429, 'RATE_LIMITED', 6],
] as const)('preserves trusted business rejection %s', async (status, code, exitCode) => {
  const hint = status === 422 ? '客户层仅维护统一名称和签单策略，停用请在公司主体中办理' : 'business rejection';
  const envelope = { ...result(null), ok: false, error: { type: 'request_error', code, retryable: false, hint } };
  const fetcher = vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json(envelope, { status }));
  try {
    await expect(new HttpClient('http://localhost').request(path, body)).rejects.toMatchObject({ code, exitCode, message: hint, envelope });
  } finally { fetcher.mockRestore(); }
});

it.each([
  ['/api/v1/iam/cli/tokens/refresh', { refresh_token: 'test' }],
  ['/api/v1/assistant/commands/project.get/invoke', { params: { id: 1 } }],
  ['/api/v1/assistant/executions/lookup', { command_id: 'requirement.create', idempotency_key: 'original-key' }],
] as const)('preserves protocol failure outside write invoke %s', async (requestPath, requestBody) => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('<html>timeout</html>', { status: 504 }));
  try {
    await expect(new HttpClient('http://localhost').request(requestPath, requestBody)).rejects.toMatchObject({ code: 'PROTOCOL_MISMATCH', exitCode: 6 });
  } finally { fetcher.mockRestore(); }
});

it('rejects foreign origin before sending a write', async () => {
  const fetcher = vi.spyOn(globalThis, 'fetch');
  try {
    await expect(new HttpClient('http://localhost').request('http://other.test' + path, body)).rejects.toMatchObject({ code: 'ORIGIN_MISMATCH' });
    expect(fetcher).not.toHaveBeenCalled();
  } finally { fetcher.mockRestore(); }
});
