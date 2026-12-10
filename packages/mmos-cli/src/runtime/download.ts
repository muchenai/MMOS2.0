import { randomUUID } from 'node:crypto';
import { link, lstat, open, rename, unlink } from 'node:fs/promises';
import { basename, dirname, join, resolve } from 'node:path';
import { CliError, type Envelope } from './output.js';

interface Timeouts {
  connect: number;
  idle: number;
  total: number;
}

export async function downloadFile(
  origin: string,
  path: string,
  token: string,
  output: string,
  overwrite = false,
  timeouts: Timeouts = { connect: 15_000, idle: 15_000, total: 120_000 },
  body?: unknown,
): Promise<{ output: string; bytes: number }> {
  const url = new URL(path, origin);
  if (url.origin !== origin || !path.startsWith('/')) throw new CliError('ORIGIN_MISMATCH', 6);
  if (!output || output.split(/[\\/]/).includes('..')) throw new CliError('INVALID_OUTPUT_PATH');
  const destination = resolve(output);
  if (!overwrite) {
    try {
      await lstat(destination);
      throw new CliError('OUTPUT_EXISTS');
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
    }
  }
  const temporary = join(dirname(destination), `.${basename(destination)}.${randomUUID()}.tmp`);
  const controller = new AbortController();
  const total = setTimeout(() => controller.abort(), timeouts.total);
  const connect = setTimeout(() => controller.abort(), timeouts.connect);
  let file: Awaited<ReturnType<typeof open>> | undefined;
  try {
    const response = await fetch(url, {
      method: body === undefined ? 'GET' : 'POST',
      redirect: 'manual',
      signal: controller.signal,
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/octet-stream',
        'Accept-Encoding': 'identity',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    clearTimeout(connect);
    if (response.status >= 300 && response.status < 400) throw new CliError('REDIRECT_REJECTED', 6);
    if (!response.body) throw new CliError('PROTOCOL_MISMATCH', 6);
    const length = response.headers.get('Content-Length');
    if (length !== null && !/^\d+$/.test(length)) throw new CliError('PROTOCOL_MISMATCH', 6);
    const expected = length === null ? null : Number(length);
    if (expected !== null && expected > 100_000_000) throw new CliError('FILE_TOO_LARGE', 6);
    if (response.headers.get('Content-Encoding') && response.headers.get('Content-Encoding') !== 'identity') throw new CliError('PROTOCOL_MISMATCH', 6);
    const reader = response.body.getReader();
    let bytes = 0;
    const errors: Uint8Array[] = [];
    try {
      if (response.ok) file = await open(temporary, 'wx', 0o600);
      while (true) {
        const idle = setTimeout(() => controller.abort(), timeouts.idle);
        let part: ReadableStreamReadResult<Uint8Array>;
        try {
          part = await reader.read();
        } finally {
          clearTimeout(idle);
        }
        if (part.done) break;
        bytes += part.value.byteLength;
        if (bytes > (response.ok ? 100_000_000 : 64_000)) throw new CliError('FILE_TOO_LARGE', 6);
        if (file) await file.writeFile(part.value);
        else errors.push(part.value);
      }
      if (expected !== null && bytes !== expected) throw new CliError('DOWNLOAD_INCOMPLETE', 6);
      if (!response.ok) {
        let envelope: Envelope;
        try {
          envelope = JSON.parse(Buffer.concat(errors).toString('utf8')) as Envelope;
        } catch {
          throw new CliError('PROTOCOL_MISMATCH', 6);
        }
        if (envelope.ok !== false || !envelope.error || !/^[A-Z][A-Z0-9_]*$/.test(envelope.error.code) || typeof envelope.meta?.request_id !== 'string' || envelope.meta.contract_version !== '1') throw new CliError('PROTOCOL_MISMATCH', 6);
        const exitCode = response.status >= 500 ? 6 : (({ 401: 3, 403: 4, 409: 5, 429: 6 } as Record<number, number>)[response.status] ?? 2);
        throw new CliError(envelope.error.code, exitCode, envelope.error.hint, envelope);
      }
    } finally {
      // Cancellation need not delay local cleanup, including an unresponsive peer.
      void reader.cancel().catch(() => {});
      reader.releaseLock();
    }
    await file!.sync();
    await file!.close();
    file = undefined;
    if (overwrite) {
      await rename(temporary, destination);
    } else {
      try {
        await link(temporary, destination);
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code === 'EEXIST') throw new CliError('OUTPUT_EXISTS');
        throw error;
      }
      await unlink(temporary);
    }
    return { output: destination, bytes };
  } catch (error) {
    controller.abort();
    if (error instanceof CliError) throw error;
    if ((error as Error).name === 'AbortError') throw new CliError('DOWNLOAD_TIMEOUT', 6);
    throw new CliError('DOWNLOAD_FAILED', 6);
  } finally {
    clearTimeout(total);
    clearTimeout(connect);
    await file?.close().catch(() => {});
    await unlink(temporary).catch(() => {});
  }
}
