import { createHash } from 'node:crypto';
import { mkdir, open, unlink } from 'node:fs/promises';
import { join } from 'node:path';
import type { components } from '@mmos/api-client';
import { CliError } from '../runtime/output.js';
import { KeyringEnvelopeBackend } from './backends/envelope.js';
import { LinuxSecretServiceProvider } from './backends/linux-secret-service.js';
import { MacOsKeychainProvider } from './backends/macos-keychain.js';
import type { CommandRunner, CredentialBackend } from './backends/types.js';
import { WindowsDpapiBackend } from './backends/windows-dpapi.js';

export type Tokens = components['schemas']['TokenPair'];
export type Device = components['schemas']['DeviceCreated'];
export interface Credentials {
  origin: string; instance_id: string; tokens?: Tokens;
  pending?: Device & { next_poll_at?: number }; repair_required?: boolean; auth_invalid?: boolean;
  recovery?: { previous_grant_id?: string; previous_request_id?: string };
}
export interface CredentialStoreOptions {
  platform?: NodeJS.Platform;
  backend?: CredentialBackend;
  runner?: CommandRunner;
}

const digest = (value: string) => createHash('sha256').update(value).digest('hex');

export function createCredentialBackend(
  directory: string,
  profile: string,
  origin: string,
  key: string,
  options?: CredentialStoreOptions,
): CredentialBackend {
  if (options?.backend) return options.backend;
  const platform = options?.platform ?? process.platform;
  switch (platform) {
    case 'win32':
      return new WindowsDpapiBackend(directory, key, options?.runner);
    case 'darwin':
      return new KeyringEnvelopeBackend(directory, profile, origin, key, new MacOsKeychainProvider(options?.runner));
    case 'linux':
      return new KeyringEnvelopeBackend(directory, profile, origin, key, new LinuxSecretServiceProvider(options?.runner));
    default:
      throw new CliError(
        'SECURE_STORE_UNSUPPORTED',
        6,
        `Unsupported platform "${platform}" for authentication. Supported secure stores: Windows CurrentUser DPAPI, macOS Keychain, Linux Secret Service`,
      );
  }
}

export class CredentialStore {
  path: string;
  key: string;
  backendName: string;
  private readonly backend: CredentialBackend;

  constructor(public directory: string, profile: string, public origin: string, options?: CredentialStoreOptions) {
    this.key = digest(`${profile}\n${origin}`);
    this.backend = createCredentialBackend(directory, profile, origin, this.key, options);
    this.path = this.backend.location;
    this.backendName = this.backend.name;
  }

  async save(value: Credentials): Promise<void> {
    if (value.origin !== this.origin || !value.instance_id) throw new CliError('INSTANCE_MISMATCH', 3);
    await this.backend.save(JSON.stringify(value));
  }

  async load(): Promise<Credentials | null> {
    const raw = await this.backend.load();
    if (raw === null) return null;
    let value: Credentials;
    try { value = JSON.parse(raw) as Credentials; }
    catch { throw new CliError('SECURE_STORE_FAILED', 6); }
    if (!value || typeof value !== 'object' || value.origin !== this.origin || !value.instance_id) {
      throw new CliError('INSTANCE_MISMATCH', 3);
    }
    return value;
  }

  async clear(): Promise<void> { await this.backend.clear(); }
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

export type { CommandOptions, CommandResult, CommandRunner, CredentialBackend, KeyringProvider } from './backends/types.js';
export { KeyringEnvelopeBackend, decodeKeyMaterial, encodeKeyMaterial } from './backends/envelope.js';
export { WindowsDpapiBackend } from './backends/windows-dpapi.js';
export { MacOsKeychainProvider } from './backends/macos-keychain.js';
export { LinuxSecretServiceProvider } from './backends/linux-secret-service.js';
