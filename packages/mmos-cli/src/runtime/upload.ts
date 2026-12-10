import { randomUUID } from 'node:crypto';
import { open } from 'node:fs/promises';
import { request as httpRequest } from 'node:http';
import { request as httpsRequest } from 'node:https';
import { basename } from 'node:path';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { CliError, type Envelope } from './output.js';
import { normalizeOrigin } from './profile.js';

interface Timeouts { connect: number; idle: number; total: number }
export interface Receipt { file_id: number; project_id: number; original_name: string; content_type: string; size: number; purpose: string }

export async function uploadFile(
  origin: string, token: string, params: Record<string, unknown>, key: string, revision: string,
  timeouts: Timeouts = { connect: 15_000, idle: 15_000, total: 120_000 },
): Promise<Envelope<Receipt>> {
  const url = new URL('/api/v1/assistant/files/upload', normalizeOrigin(origin));
  let file;
  try { file = await open(String(params.file), 'r'); }
  catch { throw new CliError('UPLOAD_FILE_UNREADABLE', 2, 'Cannot read the upload file'); }
  let sent = false;
  let trustedRejection = false;
  try {
    const stat = await file.stat();
    if (!stat.isFile()) throw new CliError('UPLOAD_FILE_UNREADABLE');
    if (stat.size > 20 * 1024 * 1024) throw new CliError('FILE_TOO_LARGE', 2, 'Upload limit is 20 MiB');
    const name = basename(String(params.file));
    if (/[\r\n"\\]/.test(name)) throw new CliError('INVALID_FILE_NAME');
    const boundary = `mmos-${randomUUID()}`;
    const fields = { project_id: params.project_id, purpose: params.purpose, idempotency_key: key, operation_revision: revision };
    const prefix = Buffer.from(Object.entries(fields).map(([field, value]) =>
      `--${boundary}\r\nContent-Disposition: form-data; name="${field}"\r\n\r\n${value}\r\n`).join('') +
      `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${name}"\r\nContent-Type: application/octet-stream\r\n\r\n`);
    const suffix = Buffer.from(`\r\n--${boundary}--\r\n`);
    const controller = new AbortController();
    const total = setTimeout(() => controller.abort(), timeouts.total);
    const connect = setTimeout(() => controller.abort(), timeouts.connect);
    try {
      return await new Promise<Envelope<Receipt>>((resolve, reject) => {
        const request = (url.protocol === 'https:' ? httpsRequest : httpRequest)(url, {
          method: 'POST', signal: controller.signal,
          headers: { Authorization: `Bearer ${token}`, Accept: 'application/json',
            'Content-Type': `multipart/form-data; boundary=${boundary}`, 'Content-Length': prefix.length + stat.size + suffix.length },
        }, response => {
          void (async () => {
            const chunks: Buffer[] = [];
            let size = 0;
            for await (const chunk of response) {
              size += chunk.length;
              if (size > 64_000) throw new CliError('PROTOCOL_MISMATCH', 6);
              chunks.push(chunk);
            }
            if (!response.complete || !/^application\/json(?:;|$)/i.test(response.headers['content-type'] ?? '')) throw new CliError('PROTOCOL_MISMATCH', 6);
            const envelope = JSON.parse(Buffer.concat(chunks).toString('utf8')) as Envelope<Receipt>;
            if (!envelope || typeof envelope.ok !== 'boolean' || typeof envelope.meta?.request_id !== 'string' || envelope.meta.contract_version !== '1') throw new CliError('PROTOCOL_MISMATCH', 6);
            const status = response.statusCode ?? 0;
            if (status < 200 || status >= 300 || !envelope.ok) {
              const error = envelope.error;
              trustedRejection = status >= 400 && status < 500 && envelope.ok === false && !!error &&
                /^[A-Z][A-Z0-9_]*$/.test(error.code) && typeof error.type === 'string' && typeof error.retryable === 'boolean' && typeof error.hint === 'string';
              if (!trustedRejection) throw new CliError('PROTOCOL_MISMATCH', 6);
              if (error!.code === 'EXECUTION_OUTCOME_UNKNOWN') trustedRejection = false;
              const exitCode = error!.code === 'EXECUTION_OUTCOME_UNKNOWN' ? 6 : ({ 401: 3, 403: 4, 409: 5, 429: 6 } as Record<number, number>)[status] ?? 2;
              throw new CliError(error!.code, exitCode, error!.hint, envelope);
            }
            const data = envelope.data;
            if (!data || !Number.isSafeInteger(data.file_id) || data.file_id < 1 || data.project_id !== params.project_id || data.purpose !== params.purpose ||
              data.original_name !== name || data.size !== stat.size || typeof data.content_type !== 'string') throw new CliError('PROTOCOL_MISMATCH', 6);
            // Emit only the server-owned minimal receipt fields.
            resolve({ ok: true, data: { file_id: data.file_id, project_id: data.project_id, original_name: data.original_name,
              content_type: data.content_type, size: data.size, purpose: data.purpose }, meta: envelope.meta, command: 'file.upload' });
          })().catch(error => { request.destroy(); reject(error); });
        });
        request.on('socket', socket => {
          if (!socket.connecting) clearTimeout(connect);
          else socket.once(url.protocol === 'https:' ? 'secureConnect' : 'connect', () => clearTimeout(connect));
        });
        request.setTimeout(timeouts.idle, () => controller.abort());
        request.on('error', reject);
        const source = file!.createReadStream({ autoClose: false });
        async function* parts() {
          yield prefix;
          let size = 0;
          for await (const chunk of source) {
            size += chunk.length;
            if (size > stat.size) throw new CliError('UPLOAD_FILE_CHANGED', 6);
            yield chunk;
          }
          if (size !== stat.size) throw new CliError('UPLOAD_FILE_CHANGED', 6);
          yield suffix;
        }
        sent = true;
        void pipeline(Readable.from(parts()), request).catch(reject);
      });
    } finally {
      controller.abort();
      clearTimeout(total);
      clearTimeout(connect);
    }
  } catch (error) {
    if (sent && !trustedRejection) throw new CliError('EXECUTION_OUTCOME_UNKNOWN', 6,
      `Recover file.upload with original key ${key}. Run file upload-result --idempotency-key ${key}. NOT_OBSERVED does not prove the upload never ran. Resend identical file and parameters with the same key only after checking the result`);
    if (error instanceof CliError) throw error;
    throw new CliError('UPLOAD_FILE_UNREADABLE', 2);
  } finally { await file.close(); }
}

export async function uploadCommand(
  origin: string,
  commandId: string,
  token: string,
  params: Record<string, unknown>,
  key: string,
  revision: string,
  fileField = 'file',
  maxBytes = 20 * 1024 * 1024,
  timeouts: Timeouts = { connect: 15_000, idle: 15_000, total: 120_000 },
): Promise<Envelope<unknown>> {
  const url = new URL(`/api/v1/assistant/commands/${encodeURIComponent(commandId)}/upload`, normalizeOrigin(origin));
  const rawFile = params[fileField];
  const hasFile = typeof rawFile === 'string' && rawFile.length > 0;
  const filePath = hasFile ? rawFile : '';
  let file: Awaited<ReturnType<typeof open>> | null = null;
  if (hasFile) {
    try { file = await open(filePath, 'r'); }
    catch { throw new CliError('UPLOAD_FILE_UNREADABLE', 2, 'Cannot read the upload file'); }
  }
  let sent = false;
  let trustedRejection = false;
  try {
    let fileSize = 0;
    let fileHeader = '';
    if (file) {
      const stat = await file.stat();
      if (!stat.isFile()) throw new CliError('UPLOAD_FILE_UNREADABLE');
      if (stat.size > maxBytes) throw new CliError('FILE_TOO_LARGE', 2, `Upload limit is ${Math.floor(maxBytes / (1024 * 1024))} MiB`);
      const name = basename(filePath);
      if (/[\r\n"\\]/.test(name)) throw new CliError('INVALID_FILE_NAME');
      fileSize = stat.size;
      fileHeader = `Content-Disposition: form-data; name="file"; filename="${name}"\r\nContent-Type: application/octet-stream\r\n\r\n`;
    }
    const boundary = `mmos-${randomUUID()}`;
    const restParams = Object.fromEntries(Object.entries(params).filter(([field]) => field !== fileField));
    const fields = {
      params_json: JSON.stringify(restParams),
      idempotency_key: key,
      operation_revision: revision,
    };
    const fieldsPart = Object.entries(fields).map(([field, value]) =>
      `--${boundary}\r\nContent-Disposition: form-data; name="${field}"\r\n\r\n${value}\r\n`).join('');
    const prefix = Buffer.from(file ? `${fieldsPart}--${boundary}\r\n${fileHeader}` : fieldsPart);
    const suffix = Buffer.from(file ? `\r\n--${boundary}--\r\n` : `--${boundary}--\r\n`);
    const controller = new AbortController();
    const total = setTimeout(() => controller.abort(), timeouts.total);
    const connect = setTimeout(() => controller.abort(), timeouts.connect);
    try {
      return await new Promise<Envelope<unknown>>((resolve, reject) => {
        const request = (url.protocol === 'https:' ? httpsRequest : httpRequest)(url, {
          method: 'POST', signal: controller.signal,
          headers: {
            Authorization: `Bearer ${token}`,
            Accept: 'application/json',
            'Content-Type': `multipart/form-data; boundary=${boundary}`,
            'Content-Length': prefix.length + fileSize + suffix.length,
          },
        }, response => {
          void (async () => {
            const chunks: Buffer[] = [];
            let size = 0;
            for await (const chunk of response) {
              size += chunk.length;
              if (size > 1_000_000) throw new CliError('PROTOCOL_MISMATCH', 6);
              chunks.push(chunk);
            }
            if (!response.complete || !/^application\/json(?:;|$)/i.test(response.headers['content-type'] ?? '')) throw new CliError('PROTOCOL_MISMATCH', 6);
            const envelope = JSON.parse(Buffer.concat(chunks).toString('utf8')) as Envelope<unknown>;
            if (!envelope || typeof envelope.ok !== 'boolean' || typeof envelope.meta?.request_id !== 'string' || envelope.meta.contract_version !== '1') throw new CliError('PROTOCOL_MISMATCH', 6);
            const status = response.statusCode ?? 0;
            if (status < 200 || status >= 300 || !envelope.ok) {
              const error = envelope.error;
              trustedRejection = status >= 400 && status < 500 && envelope.ok === false && !!error &&
                /^[A-Z][A-Z0-9_]*$/.test(error.code) && typeof error.type === 'string' && typeof error.retryable === 'boolean' && typeof error.hint === 'string';
              if (!trustedRejection) throw new CliError('PROTOCOL_MISMATCH', 6);
              if (error!.code === 'EXECUTION_OUTCOME_UNKNOWN') trustedRejection = false;
              const exitCode = error!.code === 'EXECUTION_OUTCOME_UNKNOWN' ? 6 : ({ 401: 3, 403: 4, 409: 5, 429: 6 } as Record<number, number>)[status] ?? 2;
              throw new CliError(error!.code, exitCode, error!.hint, envelope);
            }
            if (!envelope.data || typeof envelope.data !== 'object') throw new CliError('PROTOCOL_MISMATCH', 6);
            if (envelope.command !== undefined && envelope.command !== commandId) throw new CliError('PROTOCOL_MISMATCH', 6);
            resolve(envelope);
          })().catch(error => { request.destroy(); reject(error); });
        });
        request.on('socket', socket => {
          if (!socket.connecting) clearTimeout(connect);
          else socket.once(url.protocol === 'https:' ? 'secureConnect' : 'connect', () => clearTimeout(connect));
        });
        request.setTimeout(timeouts.idle, () => controller.abort());
        request.on('error', reject);
        async function* parts() {
          yield prefix;
          if (file) {
            const source = file.createReadStream({ autoClose: false });
            let size = 0;
            for await (const chunk of source) {
              size += chunk.length;
              if (size > fileSize) throw new CliError('UPLOAD_FILE_CHANGED', 6);
              yield chunk;
            }
            if (size !== fileSize) throw new CliError('UPLOAD_FILE_CHANGED', 6);
          }
          yield suffix;
        }
        sent = true;
        void pipeline(Readable.from(parts()), request).catch(reject);
      });
    } finally {
      controller.abort();
      clearTimeout(total);
      clearTimeout(connect);
    }
  } catch (error) {
    if (sent && !trustedRejection) throw new CliError('EXECUTION_OUTCOME_UNKNOWN', 6,
      `Query operation result --command-id ${commandId} --idempotency-key ${key}. NOT_OBSERVED does not prove the upload never ran. Resend identical file and parameters with the same key only after checking the result`);
    if (error instanceof CliError) throw error;
    throw new CliError('UPLOAD_FILE_UNREADABLE', 2);
  } finally { if (file) await file.close(); }
}
