import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdir, open, unlink } from 'node:fs/promises';
import { join } from 'node:path';
import type { components } from '@mmos/api-client';
import { atomicJson, readJson } from '../runtime/profile.js';
import { CliError } from '../runtime/output.js';

export type Tokens = components['schemas']['TokenPair'];
export type Device = components['schemas']['DeviceCreated'];
export interface Credentials {
  origin: string; instance_id: string; tokens?: Tokens;
  pending?: Device & { next_poll_at?: number }; repair_required?: boolean; auth_invalid?: boolean;
  recovery?: { previous_grant_id?: string; previous_request_id?: string };
}
const digest = (value: string) => createHash('sha256').update(value).digest('hex');

async function dpapi(mode: 'Protect' | 'Unprotect', value: string): Promise<string> {
  if (process.platform !== 'win32') throw new CliError('SECURE_STORE_UNSUPPORTED', 6, 'Windows CurrentUser DPAPI is required for authentication');
  // Only the static program appears in argv. Sensitive data uses private stdin/stdout pipes.
  const program = `Add-Type -AssemblyName System.Security; $ErrorActionPreference='Stop'; $v=[Console]::In.ReadToEnd(); $b=[Convert]::FromBase64String($v); $r=[Security.Cryptography.ProtectedData]::${mode}($b,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser); [Console]::Out.Write([Convert]::ToBase64String($r))`;
  return new Promise((resolve, reject) => {
    const child = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', program], { windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
    let output = '';
    const timer = setTimeout(() => child.kill(), 10_000);
    child.stdout.setEncoding('utf8').on('data', chunk => { output += chunk; });
    child.stderr.resume();
    child.on('error', () => { clearTimeout(timer); reject(new CliError('SECURE_STORE_FAILED', 6)); });
    child.on('close', code => { clearTimeout(timer); if (code === 0 && output) resolve(output); else reject(new CliError('SECURE_STORE_FAILED', 6)); });
    child.stdin.on('error', () => {});
    child.stdin.end(value);
  });
}

export class CredentialStore {
  path: string;
  key: string;
  constructor(public directory: string, profile: string, public origin: string) {
    if (process.platform !== 'win32') throw new CliError('SECURE_STORE_UNSUPPORTED', 6, 'Windows CurrentUser DPAPI is required for authentication');
    this.key = digest(`${profile}\n${origin}`);
    this.path = join(directory, `${this.key}.credentials.json`);
  }
  async save(value: Credentials): Promise<void> {
    if (value.origin !== this.origin || !value.instance_id) throw new CliError('INSTANCE_MISMATCH', 3);
    await mkdir(this.directory, { recursive: true, mode: 0o700 });
    const ciphertext = await dpapi('Protect', Buffer.from(JSON.stringify(value), 'utf8').toString('base64'));
    await atomicJson(this.path, { version: 1, ciphertext });
  }
  async load(): Promise<Credentials | null> {
    const stored = await readJson<{ version: number; ciphertext: string } | null>(this.path, null);
    if (!stored) return null;
    if (stored.version !== 1 || typeof stored.ciphertext !== 'string') throw new CliError('SECURE_STORE_FAILED', 6);
    let value: Credentials;
    try { value = JSON.parse(Buffer.from(await dpapi('Unprotect', stored.ciphertext), 'base64').toString('utf8')) as Credentials; }
    catch { throw new CliError('SECURE_STORE_FAILED', 6); }
    if (value.origin !== this.origin || !value.instance_id) throw new CliError('INSTANCE_MISMATCH', 3);
    return value;
  }
  async clear(): Promise<void> { await unlink(this.path).catch(error => { if (error.code !== 'ENOENT') throw error; }); }
  lock<T>(action: () => Promise<T>): Promise<T> { return withLock(this.directory, this.key, action); }
}

export async function withLock<T>(directory: string, key: string, action: () => Promise<T>, timeout = 15_000): Promise<T> {
  await mkdir(directory, { recursive: true, mode: 0o700 });
  const path = join(directory, `${digest(key)}.lock`);
  const deadline = Date.now() + timeout;
  let handle;
  while (!handle) {
    try { handle = await open(path, 'wx', 0o600); }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error;
      if (Date.now() >= deadline) throw new CliError('CREDENTIAL_LOCKED', 6, 'Another process holds the credential lock. If it stopped unexpectedly, verify the process has exited before removing its lock file');
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  }
  try { await handle.writeFile(JSON.stringify({ pid: process.pid })); return await action(); }
  finally { await handle.close(); await unlink(path); }
}
