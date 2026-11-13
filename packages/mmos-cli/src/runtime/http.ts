import { CliError, type Envelope } from './output.js';
import { normalizeOrigin } from './profile.js';

export interface RequestOptions { executionContext?: { commandId: string; idempotencyKey: string } }

export class HttpClient {
  public origin: string;
  constructor(origin: string, private timeout = 15_000) { this.origin = normalizeOrigin(origin); }
  async request<T>(path: string, body?: unknown, token?: string, options?: RequestOptions): Promise<Envelope<T>> {
    const url = new URL(path, this.origin);
    if (url.origin !== this.origin || !path.startsWith('/')) throw new CliError('ORIGIN_MISMATCH', 6);
    const serializedBody = body === undefined ? undefined : JSON.stringify(body);
    const command = /^\/api\/v1\/assistant\/commands\/([^/]+)\/invoke$/.exec(path)?.[1];
    const key = body && typeof body === 'object' && 'idempotency_key' in body ? body.idempotency_key : undefined;
    const execution = options?.executionContext;
    const write = execution || command && typeof key === 'string' && key.length > 0;
    const recoveryHint = `Query operation result --command-id ${execution?.commandId ?? command} --idempotency-key ${execution?.idempotencyKey ?? key}. NOT_OBSERVED does not prove no execution. Explicitly resend only the original plan/request and key. Never automatically retry or replace the key`;
    let trustedRejection = false;
    try {
      const response = await fetch(url, {
        method: body === undefined ? 'GET' : 'POST', redirect: 'manual',
        signal: AbortSignal.timeout(this.timeout),
        headers: { Accept: 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: serializedBody,
      });
      if (response.status >= 300 && response.status < 400) throw new CliError('REDIRECT_REJECTED', 6);
      if (!response.body) throw new CliError('PROTOCOL_MISMATCH', 6);
      const chunks: Uint8Array[] = [];
      let size = 0;
      const reader = response.body.getReader();
      try {
        while (true) {
          const part = await reader.read();
          if (part.done) break;
          size += part.value.byteLength;
          if (size > 10_000_000) {
            await reader.cancel();
            throw new CliError('RESPONSE_TOO_LARGE', 6);
          }
          chunks.push(part.value);
        }
      } finally { reader.releaseLock(); }
      let envelope: Envelope<T>;
      try { envelope = JSON.parse(Buffer.concat(chunks).toString('utf8')) as Envelope<T>; }
      catch { throw new CliError('PROTOCOL_MISMATCH', 6); }
      if (typeof envelope.ok !== 'boolean' || typeof envelope.meta?.request_id !== 'string' || envelope.meta.contract_version !== '1') throw new CliError('PROTOCOL_MISMATCH', 6);
      if (!response.ok || !envelope.ok) {
        if (!envelope.error || !/^[A-Z][A-Z0-9_]*$/.test(envelope.error.code)) throw new CliError('PROTOCOL_MISMATCH', 6);
        trustedRejection = response.status >= 400 && response.status < 500 && envelope.ok === false &&
          typeof envelope.error.type === 'string' && typeof envelope.error.retryable === 'boolean' && typeof envelope.error.hint === 'string';
        const exitCode = envelope.error.code === 'CONFIRMATION_REQUIRED' ? 10 : envelope.error.code === 'EXECUTION_OUTCOME_UNKNOWN' ? 6 : response.status >= 500 ? 6 : (({ 401: 3, 403: 4, 409: 5, 429: 6 } as Record<number, number>)[response.status] ?? 2);
        if (write && trustedRejection && envelope.error.code === 'EXECUTION_OUTCOME_UNKNOWN') envelope.error.hint += ` ${recoveryHint}`;
        throw new CliError(envelope.error.code, exitCode, envelope.error.hint, envelope);
      }
      if (execution && (envelope.command !== execution.commandId || !envelope.data || typeof envelope.data !== 'object')) throw new CliError('PROTOCOL_MISMATCH', 6);
      return envelope;
    } catch (error) {
      if (write && !trustedRejection) throw new CliError('EXECUTION_OUTCOME_UNKNOWN', 6,
        recoveryHint);
      if (error instanceof CliError) throw error;
      throw new CliError('TRANSPORT_ERROR', 6, 'Request failed or response was lost');
    }
  }
}
