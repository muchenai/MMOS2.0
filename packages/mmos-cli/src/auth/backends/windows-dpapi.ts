import { mkdir, unlink } from 'node:fs/promises';
import { join } from 'node:path';
import { CliError } from '../../runtime/output.js';
import { atomicJson, MISSING, readJson } from '../../runtime/profile.js';
import { defaultCommandRunner, type CommandRunner, type CredentialBackend } from './types.js';

export class WindowsDpapiBackend implements CredentialBackend {
  readonly id = 'windows-dpapi';
  readonly name = 'Windows CurrentUser DPAPI';
  readonly location: string;

  constructor(
    private readonly directory: string,
    key: string,
    private readonly runner: CommandRunner = defaultCommandRunner,
  ) {
    this.location = join(directory, `${key}.credentials.json`);
  }

  private async dpapi(mode: 'Protect' | 'Unprotect', value: string): Promise<string> {
    // Only the static program appears in argv. Sensitive data uses private stdin/stdout pipes.
    const program = `Add-Type -AssemblyName System.Security; $ErrorActionPreference='Stop'; $v=[Console]::In.ReadToEnd(); $b=[Convert]::FromBase64String($v); $r=[Security.Cryptography.ProtectedData]::${mode}($b,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser); [Console]::Out.Write([Convert]::ToBase64String($r))`;
    const result = await this.runner(
      'powershell.exe',
      ['-NoProfile', '-NonInteractive', '-Command', program],
      { stdin: value, timeoutMs: 10_000, windowsHide: true },
    );
    if (result.errorCode || result.code !== 0 || !result.stdout) {
      throw new CliError('SECURE_STORE_FAILED', 6);
    }
    return result.stdout;
  }

  async save(plaintext: string): Promise<void> {
    await mkdir(this.directory, { recursive: true, mode: 0o700 });
    const ciphertext = await this.dpapi('Protect', Buffer.from(plaintext, 'utf8').toString('base64'));
    await atomicJson(this.location, { version: 1, ciphertext });
  }

  async load(): Promise<string | null> {
    const raw = await readJson<unknown>(this.location, MISSING);
    if (raw === MISSING) return null;
    const stored = raw as { version?: unknown; ciphertext?: unknown } | null;
    if (!stored || typeof stored !== 'object' || Array.isArray(stored) || stored.version !== 1 || typeof stored.ciphertext !== 'string') {
      throw new CliError('SECURE_STORE_FAILED', 6);
    }
    try {
      return Buffer.from(await this.dpapi('Unprotect', stored.ciphertext), 'base64').toString('utf8');
    } catch {
      throw new CliError('SECURE_STORE_FAILED', 6);
    }
  }

  async clear(): Promise<void> {
    await unlink(this.location).catch(error => {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
    });
  }
}
