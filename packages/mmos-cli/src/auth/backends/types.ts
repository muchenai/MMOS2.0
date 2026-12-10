import { spawn } from 'node:child_process';

export interface CommandResult {
  code: number | null;
  stdout: string;
  stderr: string;
  errorCode?: string;
}

export interface CommandOptions {
  stdin?: string;
  timeoutMs?: number;
  windowsHide?: boolean;
}

export type CommandRunner = (
  command: string,
  args: string[],
  options?: CommandOptions,
) => Promise<CommandResult>;

export interface CredentialBackend {
  readonly id: string;
  readonly name: string;
  readonly location: string;
  save(plaintext: string): Promise<void>;
  load(): Promise<string | null>;
  clear(): Promise<void>;
}

export interface KeyringProvider {
  readonly id: 'macos-keychain' | 'linux-secret-service';
  readonly name: string;
  getKey(account: string): Promise<Buffer | null>;
  setKey(account: string, key: Buffer): Promise<void>;
  deleteKey(account: string): Promise<void>;
}

export const defaultCommandRunner: CommandRunner = (command, args, options = {}) => {
  const timeoutMs = options.timeoutMs ?? 10_000;
  return new Promise(resolve => {
    const child = spawn(command, args, {
      windowsHide: options.windowsHide ?? true,
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    let stdout = '';
    let stderr = '';
    let settled = false;
    let timedOut = false;
    let killTimer: ReturnType<typeof setTimeout> | undefined;

    const finish = (result: CommandResult) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (killTimer) clearTimeout(killTimer);
      resolve(result);
    };

    const timer = setTimeout(() => {
      timedOut = true;
      try { child.kill('SIGTERM'); } catch { /* ignore */ }
      killTimer = setTimeout(() => {
        try { child.kill('SIGKILL'); } catch { /* ignore */ }
        child.stdout.destroy();
        child.stderr.destroy();
        child.stdin.destroy();
        finish({ code: null, stdout, stderr, errorCode: 'ETIMEDOUT' });
      }, 500);
    }, timeoutMs);

    child.stdout.setEncoding('utf8').on('data', chunk => { stdout += chunk; });
    child.stderr.setEncoding('utf8').on('data', chunk => { stderr += chunk; });
    child.on('error', error => {
      finish({
        code: null,
        stdout,
        stderr: stderr || error.message,
        errorCode: (error as NodeJS.ErrnoException).code ?? 'SPAWN_ERROR',
      });
    });
    child.on('close', code => {
      finish({
        code,
        stdout,
        stderr,
        ...(timedOut ? { errorCode: 'ETIMEDOUT' } : {}),
      });
    });
    child.stdin.on('error', () => {});
    if (options.stdin !== undefined) child.stdin.end(options.stdin, 'utf8');
    else child.stdin.end();
  });
};
