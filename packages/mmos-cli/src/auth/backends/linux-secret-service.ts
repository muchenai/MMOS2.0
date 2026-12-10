import { CliError } from '../../runtime/output.js';
import { assertAccountKey, decodeKeyMaterial, encodeKeyMaterial } from './envelope.js';
import { defaultCommandRunner, type CommandResult, type CommandRunner, type KeyringProvider } from './types.js';

const SERVICE = 'mmos-cli';
const LABEL = 'MMOS CLI credential key';
const DEFAULT_BINARY = 'secret-tool';

function classifyLinuxError(result: CommandResult): CliError {
  if (result.errorCode === 'ENOENT') {
    return new CliError(
      'SECURE_STORE_UNSUPPORTED',
      6,
      'Linux Secret Service requires secret-tool (install libsecret-tools or libsecret) and an active D-Bus Secret Service daemon. Plaintext fallback is disabled',
    );
  }
  if (result.errorCode === 'ETIMEDOUT') {
    return new CliError(
      'SECURE_STORE_UNAVAILABLE',
      6,
      'Linux Secret Service timed out. Ensure your D-Bus keyring daemon (e.g. gnome-keyring or KWallet) is unlocked and retry',
    );
  }
  if (
    /autolaunch|dbus|org\.freedesktop\.secrets|cannot connect|could not connect|connection is closed|not activatable|not provided by any \.service|keyring.*locked|prompt.*dismissed|unlock/i.test(
      result.stderr,
    )
  ) {
    return new CliError(
      'SECURE_STORE_UNAVAILABLE',
      6,
      'Linux Secret Service is unavailable or locked. Start a D-Bus session with an unlocked Secret Service daemon (e.g. gnome-keyring or KWallet). Plaintext fallback is disabled',
    );
  }
  return new CliError('SECURE_STORE_FAILED', 6, 'Linux Secret Service credential operation failed');
}

export class LinuxSecretServiceProvider implements KeyringProvider {
  readonly id = 'linux-secret-service' as const;
  readonly name = 'Linux Secret Service';

  constructor(
    private readonly runner: CommandRunner = defaultCommandRunner,
    private readonly binary: string = DEFAULT_BINARY,
  ) {}

  async getKey(account: string): Promise<Buffer | null> {
    assertAccountKey(account);
    const result = await this.runner(
      this.binary,
      ['lookup', 'service', SERVICE, 'account', account],
      { timeoutMs: 10_000 },
    );
    if (result.errorCode) throw classifyLinuxError(result);
    // secret-tool lookup exits 1 with empty stderr & stdout when the entry does not exist.
    if (result.code === 1 && !result.stderr.trim() && !result.stdout.trim()) return null;
    if (result.code !== 0) throw classifyLinuxError(result);
    return decodeKeyMaterial(result.stdout);
  }

  async setKey(account: string, key: Buffer): Promise<void> {
    assertAccountKey(account);
    const encoded = encodeKeyMaterial(key);
    // secret-tool store reads stdin verbatim until EOF, keeping secrets out of argv.
    const result = await this.runner(
      this.binary,
      ['store', `--label=${LABEL}`, 'service', SERVICE, 'account', account],
      { stdin: encoded, timeoutMs: 10_000 },
    );
    if (result.errorCode || result.code !== 0) throw classifyLinuxError(result);
  }

  async deleteKey(account: string): Promise<void> {
    assertAccountKey(account);
    const result = await this.runner(
      this.binary,
      ['clear', 'service', SERVICE, 'account', account],
      { timeoutMs: 10_000 },
    );
    if (result.errorCode || result.code !== 0) throw classifyLinuxError(result);
  }
}
