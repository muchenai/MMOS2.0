import { CliError } from '../../runtime/output.js';
import { assertAccountKey, decodeKeyMaterial, encodeKeyMaterial } from './envelope.js';
import { defaultCommandRunner, type CommandResult, type CommandRunner, type KeyringProvider } from './types.js';

const SERVICE = 'mmos-cli';
const DEFAULT_BINARY = '/usr/bin/security';

function isItemNotFound(result: CommandResult): boolean {
  return result.code === 44 || (result.code !== 0 && /could not be found/i.test(result.stderr));
}

function interactiveStderrError(stderr: string): string {
  // Strip any benign interactive prompts while preserving real security: diagnostics.
  return stderr
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter(line => line.length > 0 && !/^(?:security>\s*)+$/.test(line))
    .join('\n');
}

function classifyMacOsError(result: CommandResult): CliError {
  if (result.errorCode === 'ENOENT') {
    return new CliError(
      'SECURE_STORE_UNSUPPORTED',
      6,
      'macOS Keychain (/usr/bin/security) is unavailable on this host. Plaintext fallback is disabled',
    );
  }
  if (result.errorCode === 'ETIMEDOUT') {
    return new CliError(
      'SECURE_STORE_UNAVAILABLE',
      6,
      'macOS Keychain timed out waiting for access or unlock. Unlock the login keychain and retry',
    );
  }
  if (result.code === 36 || /interaction is not allowed|keychain.*locked|passphrase/i.test(result.stderr)) {
    return new CliError(
      'SECURE_STORE_UNAVAILABLE',
      6,
      'macOS Keychain is locked or non-interactive. Unlock your login keychain and retry',
    );
  }
  if (result.code === 128 || /user cance(?:l|ll)ed|authorization.*denied/i.test(result.stderr)) {
    return new CliError(
      'SECURE_STORE_UNAVAILABLE',
      6,
      'macOS Keychain access was cancelled or denied',
    );
  }
  return new CliError('SECURE_STORE_FAILED', 6, 'macOS Keychain credential operation failed');
}

export class MacOsKeychainProvider implements KeyringProvider {
  readonly id = 'macos-keychain' as const;
  readonly name = 'macOS Keychain';

  constructor(
    private readonly runner: CommandRunner = defaultCommandRunner,
    private readonly binary: string = DEFAULT_BINARY,
  ) {}

  async getKey(account: string): Promise<Buffer | null> {
    assertAccountKey(account);
    const result = await this.runner(
      this.binary,
      ['find-generic-password', '-s', SERVICE, '-a', account, '-w'],
      { timeoutMs: 10_000 },
    );
    if (result.errorCode) throw classifyMacOsError(result);
    if (isItemNotFound(result)) return null;
    if (result.code !== 0) throw classifyMacOsError(result);
    return decodeKeyMaterial(result.stdout);
  }

  async setKey(account: string, key: Buffer): Promise<void> {
    assertAccountKey(account);
    const encoded = encodeKeyMaterial(key);
    // Use interactive stdin mode (-i) so the secret never appears in argv / process lists.
    const commandLine = `add-generic-password -U -s ${SERVICE} -a ${account} -l ${SERVICE} -w ${encoded}\n`;
    const result = await this.runner(this.binary, ['-i'], {
      stdin: commandLine,
      timeoutMs: 10_000,
    });
    if (result.errorCode || result.code !== 0) throw classifyMacOsError(result);
    // security -i can exit 0 even when a subcommand reports an error to stderr/stdout.
    const errText = interactiveStderrError(result.stderr);
    if (errText || /\bsecurity:/i.test(result.stdout)) {
      throw classifyMacOsError({
        ...result,
        stderr: errText || result.stdout,
      });
    }
  }

  async deleteKey(account: string): Promise<void> {
    assertAccountKey(account);
    const result = await this.runner(
      this.binary,
      ['delete-generic-password', '-s', SERVICE, '-a', account],
      { timeoutMs: 10_000 },
    );
    if (result.errorCode) throw classifyMacOsError(result);
    if (result.code === 0 || isItemNotFound(result)) return;
    throw classifyMacOsError(result);
  }
}
