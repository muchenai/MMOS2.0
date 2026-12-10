import { createServer } from 'node:http';
import { mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import {
  CredentialStore,
  LinuxSecretServiceProvider,
  MacOsKeychainProvider,
  decodeKeyMaterial,
  encodeKeyMaterial,
  type CommandOptions,
  type CommandResult,
  type CommandRunner,
  type Credentials,
} from '../src/auth/credentials.js';
import { Session } from '../src/auth/session.js';
import { HttpClient } from '../src/runtime/http.js';
import { result } from '../src/runtime/output.js';

interface RecordedCall {
  command: string;
  args: string[];
  stdin?: string;
}

const directories: string[] = [];
const servers: ReturnType<typeof createServer>[] = [];

afterEach(async () => {
  for (const server of servers.splice(0)) server.close();
  await Promise.all(directories.splice(0).map(dir => rm(dir, { recursive: true, force: true })));
});

async function tempDir(prefix = 'mmos-xplat-'): Promise<string> {
  const value = await mkdtemp(join(tmpdir(), prefix));
  directories.push(value);
  return value;
}

function sampleCredentials(origin: string, extra?: Partial<Credentials>): Credentials {
  const future = new Date(Date.now() + 120_000).toISOString();
  return {
    origin,
    instance_id: 'instance-1',
    tokens: {
      grant_id: 'grant-1',
      instance_id: 'instance-1',
      access_token: 'access-secret-token',
      refresh_token: 'refresh-secret-token',
      access_expires_at: future,
      refresh_expires_at: future,
      grant_expires_at: future,
    },
    ...extra,
  };
}

function createFakeMacOsRunner(options?: {
  hexOutput?: 'none' | '0x' | 'raw';
  interactivePromptOnStderr?: boolean;
}) {
  const entries = new Map<string, string>();
  const calls: RecordedCall[] = [];
  const runner: CommandRunner = async (command, args, cmdOptions?: CommandOptions): Promise<CommandResult> => {
    calls.push({ command, args: [...args], stdin: cmdOptions?.stdin });
    expect(command).toBe('/usr/bin/security');
    if (args[0] === '-i') {
      const line = (cmdOptions?.stdin ?? '').trim();
      const match = /^add-generic-password -U -s (\S+) -a (\S+) -l (\S+) -w (\S+)$/.exec(line);
      if (!match) {
        return { code: 0, stdout: '', stderr: 'security: invalid interactive command\n' };
      }
      const [, service, account, , secret] = match;
      entries.set(`${service}:${account}`, secret);
      return {
        code: 0,
        stdout: '',
        stderr: options?.interactivePromptOnStderr ? 'security> security>\n' : '',
      };
    }
    if (args[0] === 'find-generic-password') {
      const service = args[args.indexOf('-s') + 1];
      const account = args[args.indexOf('-a') + 1];
      const stored = entries.get(`${service}:${account}`);
      if (!stored) {
        return {
          code: 44,
          stdout: '',
          stderr: 'security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain.\n',
        };
      }
      if (options?.hexOutput === '0x') {
        return { code: 0, stdout: `0x${Buffer.from(stored, 'utf8').toString('hex')}\n`, stderr: '' };
      }
      if (options?.hexOutput === 'raw') {
        return { code: 0, stdout: `${Buffer.from(stored, 'utf8').toString('hex')}\n`, stderr: '' };
      }
      return { code: 0, stdout: `${stored}\n`, stderr: '' };
    }
    if (args[0] === 'delete-generic-password') {
      const service = args[args.indexOf('-s') + 1];
      const account = args[args.indexOf('-a') + 1];
      const existed = entries.delete(`${service}:${account}`);
      if (!existed) {
        return {
          code: 44,
          stdout: '',
          stderr: 'security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain.\n',
        };
      }
      return { code: 0, stdout: '', stderr: '' };
    }
    return { code: 2, stdout: '', stderr: 'security: unknown subcommand\n' };
  };
  return { entries, calls, runner };
}

function createFakeLinuxRunner(options?: { appendLookupNewline?: boolean }) {
  const entries = new Map<string, string>();
  const calls: RecordedCall[] = [];
  const runner: CommandRunner = async (command, args, cmdOptions?: CommandOptions): Promise<CommandResult> => {
    calls.push({ command, args: [...args], stdin: cmdOptions?.stdin });
    expect(command).toBe('secret-tool');
    const subcommand = args[0];
    const service = args[args.indexOf('service') + 1];
    const account = args[args.indexOf('account') + 1];
    if (subcommand === 'store') {
      entries.set(`${service}:${account}`, cmdOptions?.stdin ?? '');
      return { code: 0, stdout: '', stderr: '' };
    }
    if (subcommand === 'lookup') {
      const stored = entries.get(`${service}:${account}`);
      if (stored === undefined) {
        return { code: 1, stdout: '', stderr: '' };
      }
      return { code: 0, stdout: options?.appendLookupNewline ? `${stored}\n` : stored, stderr: '' };
    }
    if (subcommand === 'clear') {
      entries.delete(`${service}:${account}`);
      return { code: 0, stdout: '', stderr: '' };
    }
    return { code: 2, stdout: '', stderr: 'secret-tool: invalid command\n' };
  };
  return { entries, calls, runner };
}

describe('Cross-platform CredentialStore platform selection', () => {
  it('selects platform-specific secure backends and fails closed on unsupported OS', () => {
    const win = new CredentialStore('unused', 'work', 'https://mmos.example', { platform: 'win32' });
    const mac = new CredentialStore('unused', 'work', 'https://mmos.example', { platform: 'darwin' });
    const lin = new CredentialStore('unused', 'work', 'https://mmos.example', { platform: 'linux' });
    expect(win.backendName).toBe('Windows CurrentUser DPAPI');
    expect(mac.backendName).toBe('macOS Keychain');
    expect(lin.backendName).toBe('Linux Secret Service');

    for (const unsupported of ['freebsd', 'aix', 'sunos'] as NodeJS.Platform[]) {
      expect(() => new CredentialStore('unused', 'work', 'https://mmos.example', { platform: unsupported }))
        .toThrowError(/Unsupported platform/);
    }
  });
});

describe('macOS Keychain backend', () => {
  it('stores encrypted ciphertext on disk, passes key only via security -i stdin, and handles large payloads', async () => {
    const root = await tempDir('mmos-mac-');
    const fake = createFakeMacOsRunner({ interactivePromptOnStderr: true });
    const origin = 'https://mmos.example';
    const store = new CredentialStore(root, 'work', origin, { platform: 'darwin', runner: fake.runner });

    expect(await store.load()).toBeNull();

    const largeScopes = Array.from({ length: 215 }, (_, index) => `domain-${index}:resource:read`);
    const payload = sampleCredentials(origin, {
      pending: {
        id: 'req-1',
        instance_id: 'instance-1',
        device_secret: 'pending-device-secret',
        device_name: 'mmos-cli darwin 中文设备',
        scopes: largeScopes,
        status: 'PENDING',
        object_scope: 'all',
        interval: 5,
        verification_code: 'CODE123',
        verification_uri: `${origin}/cli/authorize`,
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      },
    });
    await store.save(payload);

    // Secrets must NEVER appear in command-line argv.
    for (const call of fake.calls) {
      const joinedArgs = call.args.join(' ');
      expect(joinedArgs).not.toContain('mmos-key-v1:');
      expect(joinedArgs).not.toContain('access-secret-token');
      expect(joinedArgs).not.toContain('refresh-secret-token');
      expect(joinedArgs).not.toContain('pending-device-secret');
    }
    const writeCall = fake.calls.find(call => call.args[0] === '-i');
    expect(writeCall).toBeDefined();
    expect(writeCall?.args).toEqual(['-i']);
    expect(writeCall?.stdin).toMatch(/^add-generic-password -U -s mmos-cli -a [0-9a-f]{64} -l mmos-cli -w mmos-key-v1:[A-Za-z0-9+/=]+\n$/);

    // On-disk file must contain only AES-256-GCM envelope ciphertext, never plaintext secrets.
    const rawFile = await readFile(store.path, 'utf8');
    expect(rawFile).not.toContain('access-secret-token');
    expect(rawFile).not.toContain('refresh-secret-token');
    expect(rawFile).not.toContain('pending-device-secret');
    const envelope = JSON.parse(rawFile);
    expect(envelope).toMatchObject({ version: 2, alg: 'aes-256-gcm', backend: 'macos-keychain' });

    const loaded = await store.load();
    expect(loaded).toEqual(payload);
    expect(loaded?.pending?.scopes).toHaveLength(215);

    // Clear removes both Keychain entry and ciphertext file, and is idempotent.
    await store.clear();
    expect(fake.entries.size).toBe(0);
    await expect(store.clear()).resolves.toBeUndefined();
    expect(await store.load()).toBeNull();
  });

  it.each(['0x', 'raw'] as const)('decodes %s hex-encoded output from security find-generic-password -w', async hexOutput => {
    const root = await tempDir('mmos-mac-hex-');
    const fake = createFakeMacOsRunner({ hexOutput });
    const origin = 'https://mmos.example';
    const store = new CredentialStore(root, 'work', origin, { platform: 'darwin', runner: fake.runner });
    const payload = sampleCredentials(origin);

    await store.save(payload);
    expect(await store.load()).toEqual(payload);
  });

  it('detects stderr failure even when security -i exits with code 0 and never writes plaintext', async () => {
    const root = await tempDir('mmos-mac-silent-err-');
    const runner: CommandRunner = async (_cmd, args) => {
      if (args[0] === 'find-generic-password') {
        return { code: 44, stdout: '', stderr: 'The specified item could not be found in the keychain.\n' };
      }
      return {
        code: 0,
        stdout: '',
        stderr: 'security: SecKeychainItemCreateFromContent (<default>): User interaction is not allowed.\n',
      };
    };
    const store = new CredentialStore(root, 'work', 'https://mmos.example', { platform: 'darwin', runner });
    await expect(store.save(sampleCredentials('https://mmos.example'))).rejects.toMatchObject({
      code: 'SECURE_STORE_UNAVAILABLE',
      exitCode: 6,
    });
    expect(await readdir(root)).toEqual([]);
  });

  it.each([
    ['missing binary', { code: null, stdout: '', stderr: 'spawn ENOENT', errorCode: 'ENOENT' }, 'SECURE_STORE_UNSUPPORTED'],
    ['locked keychain (exit 36)', { code: 36, stdout: '', stderr: 'User interaction is not allowed.' }, 'SECURE_STORE_UNAVAILABLE'],
    ['user cancelled (exit 128)', { code: 128, stdout: '', stderr: 'User canceled the operation.' }, 'SECURE_STORE_UNAVAILABLE'],
    ['timeout', { code: null, stdout: '', stderr: '', errorCode: 'ETIMEDOUT' }, 'SECURE_STORE_UNAVAILABLE'],
  ] as const)('fails closed on macOS %s before creating any remote device request', async (_label, failureResult, expectedCode) => {
    const root = await tempDir('mmos-mac-fail-');
    let httpCalls = 0;
    const server = createServer((_req, res) => { httpCalls++; res.writeHead(200); res.end('{}'); });
    servers.push(server);
    await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
    const origin = `http://127.0.0.1:${(server.address() as { port: number }).port}`;

    const runner: CommandRunner = async () => ({ ...failureResult });
    const store = new CredentialStore(root, 'work', origin, { platform: 'darwin', runner });
    const session = new Session(new HttpClient(origin), store);

    await expect(session.login()).rejects.toMatchObject({ code: expectedCode, exitCode: 6 });
    expect(httpCalls).toBe(0);
    // Only the lock directory may be created; zero credential files must exist.
    expect((await readdir(root)).filter(name => name.endsWith('.credentials.json'))).toEqual([]);
  });

  it('isolates Keychain account keys by directory, profile, and origin and rejects tampered or swapped ciphertext', async () => {
    const rootA = await tempDir('mmos-mac-iso-a-');
    const rootB = await tempDir('mmos-mac-iso-b-');
    const fake = createFakeMacOsRunner();
    const origin = 'https://mmos.example';

    const storeA = new CredentialStore(rootA, 'work', origin, { platform: 'darwin', runner: fake.runner });
    const storeB = new CredentialStore(rootB, 'work', origin, { platform: 'darwin', runner: fake.runner });
    const storeOtherProfile = new CredentialStore(rootA, 'staging', origin, { platform: 'darwin', runner: fake.runner });
    const storeOtherOrigin = new CredentialStore(rootA, 'work', 'https://other.example', { platform: 'darwin', runner: fake.runner });

    await storeA.save(sampleCredentials(origin, { instance_id: 'inst-a' }));
    await storeB.save(sampleCredentials(origin, { instance_id: 'inst-b' }));
    await storeOtherProfile.save(sampleCredentials(origin, { instance_id: 'inst-staging' }));
    await storeOtherOrigin.save(sampleCredentials('https://other.example', { instance_id: 'inst-other' }));

    // Four distinct Keychain entries: zero collisions across MMOS_CLI_HOME, profile, or origin.
    expect(fake.entries.size).toBe(4);
    expect((await storeA.load())?.instance_id).toBe('inst-a');
    expect((await storeB.load())?.instance_id).toBe('inst-b');
    expect((await storeOtherProfile.load())?.instance_id).toBe('inst-staging');
    expect((await storeOtherOrigin.load())?.instance_id).toBe('inst-other');

    // Copying ciphertext from profile "work" over profile "staging" fails GCM AAD / key verification.
    const rawA = await readFile(storeA.path, 'utf8');
    await writeFile(storeOtherProfile.path, rawA, 'utf8');
    await expect(storeOtherProfile.load()).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });

    // Tampering with ciphertext fails authentication tag verification.
    const parsed = JSON.parse(rawA);
    const bytes = Buffer.from(parsed.ciphertext, 'base64');
    bytes[0] ^= 0xff;
    parsed.ciphertext = bytes.toString('base64');
    await writeFile(storeA.path, JSON.stringify(parsed), 'utf8');
    await expect(storeA.load()).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });

    // Downgrading on-disk file to plaintext JSON is rejected.
    await writeFile(storeA.path, JSON.stringify(sampleCredentials(origin)), 'utf8');
    await expect(storeA.load()).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });

    // Deleting the Keychain item renders remaining ciphertext unreadable.
    await storeB.save(sampleCredentials(origin, { instance_id: 'inst-b' }));
    fake.entries.clear();
    await expect(storeB.load()).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });
  });
});

describe('Linux Secret Service backend', () => {
  it('stores encrypted ciphertext on disk and pipes key material verbatim via secret-tool stdin', async () => {
    const root = await tempDir('mmos-linux-');
    const fake = createFakeLinuxRunner({ appendLookupNewline: false });
    const origin = 'https://mmos.example';
    const store = new CredentialStore(root, 'work', origin, { platform: 'linux', runner: fake.runner });

    expect(await store.load()).toBeNull();

    const payload = sampleCredentials(origin);
    await store.save(payload);

    // Secrets must NEVER appear in argv.
    for (const call of fake.calls) {
      const joinedArgs = call.args.join(' ');
      expect(joinedArgs).not.toContain('mmos-key-v1:');
      expect(joinedArgs).not.toContain('access-secret-token');
      expect(joinedArgs).not.toContain('refresh-secret-token');
    }

    const storeCall = fake.calls.find(call => call.args[0] === 'store');
    expect(storeCall).toBeDefined();
    expect(storeCall?.args.slice(0, 4)).toEqual(['store', '--label=MMOS CLI credential key', 'service', 'mmos-cli']);
    expect(storeCall?.args[4]).toBe('account');
    expect(storeCall?.args[5]).toMatch(/^[0-9a-f]{64}$/);
    // secret-tool store keeps trailing newlines verbatim, so stdin must NOT end with \n.
    expect(storeCall?.stdin).toMatch(/^mmos-key-v1:[A-Za-z0-9+/=]+$/);
    expect(storeCall?.stdin?.endsWith('\n')).toBe(false);

    const rawFile = await readFile(store.path, 'utf8');
    expect(rawFile).not.toContain('access-secret-token');
    expect(JSON.parse(rawFile)).toMatchObject({ version: 2, alg: 'aes-256-gcm', backend: 'linux-secret-service' });

    expect(await store.load()).toEqual(payload);

    await store.clear();
    expect(fake.entries.size).toBe(0);
    expect(await store.load()).toBeNull();
  });

  it('handles secret-tool lookup trailing newline when present', async () => {
    const root = await tempDir('mmos-linux-nl-');
    const fake = createFakeLinuxRunner({ appendLookupNewline: true });
    const origin = 'https://mmos.example';
    const store = new CredentialStore(root, 'work', origin, { platform: 'linux', runner: fake.runner });
    const payload = sampleCredentials(origin);
    await store.save(payload);
    expect(await store.load()).toEqual(payload);
  });

  it.each([
    [
      'missing secret-tool binary',
      { code: null, stdout: '', stderr: 'spawn secret-tool ENOENT', errorCode: 'ENOENT' },
      'SECURE_STORE_UNSUPPORTED',
      /libsecret-tools/,
    ],
    [
      'headless D-Bus without X11 DISPLAY',
      { code: 1, stdout: '', stderr: 'secret-tool: Cannot autolaunch D-Bus without X11 $DISPLAY\n' },
      'SECURE_STORE_UNAVAILABLE',
      /Plaintext fallback is disabled/,
    ],
    [
      'no org.freedesktop.secrets provider',
      { code: 1, stdout: '', stderr: 'secret-tool: The name org.freedesktop.secrets was not provided by any .service files\n' },
      'SECURE_STORE_UNAVAILABLE',
      /D-Bus/,
    ],
    [
      'locked keyring timeout',
      { code: null, stdout: '', stderr: '', errorCode: 'ETIMEDOUT' },
      'SECURE_STORE_UNAVAILABLE',
      /timed out/,
    ],
  ] as const)('fails closed on Linux %s without plaintext downgrade or remote request', async (_label, failureResult, expectedCode, hintPattern) => {
    const root = await tempDir('mmos-linux-fail-');
    let httpCalls = 0;
    const server = createServer((_req, res) => { httpCalls++; res.writeHead(200); res.end('{}'); });
    servers.push(server);
    await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
    const origin = `http://127.0.0.1:${(server.address() as { port: number }).port}`;

    const runner: CommandRunner = async () => ({ ...failureResult });
    const store = new CredentialStore(root, 'work', origin, { platform: 'linux', runner });
    const session = new Session(new HttpClient(origin), store);

    await expect(session.login()).rejects.toMatchObject({
      code: expectedCode,
      exitCode: 6,
      message: expect.stringMatching(hintPattern),
    });
    expect(httpCalls).toBe(0);
    expect((await readdir(root)).filter(name => name.endsWith('.credentials.json'))).toEqual([]);
  });

  it('supports full Session token refresh with stable wrapping key and fresh IV per save on Linux and macOS', async () => {
    for (const platform of ['darwin', 'linux'] as const) {
      const root = await tempDir(`mmos-refresh-${platform}-`);
      const fake = platform === 'darwin' ? createFakeMacOsRunner() : createFakeLinuxRunner();
      const server = createServer((_req, res) => {
        const future = new Date(Date.now() + 120_000).toISOString();
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify(result({
          grant_id: 'grant-1',
          instance_id: 'instance-1',
          access_token: 'refreshed-access-token',
          refresh_token: 'refreshed-refresh-token',
          access_expires_at: future,
          refresh_expires_at: future,
          grant_expires_at: future,
        })));
      });
      servers.push(server);
      await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
      const origin = `http://127.0.0.1:${(server.address() as { port: number }).port}`;

      const store = new CredentialStore(root, 'work', origin, { platform, runner: fake.runner });
      const expired = sampleCredentials(origin);
      expired.tokens!.access_expires_at = new Date(0).toISOString();
      await store.save(expired);
      const ivBefore = JSON.parse(await readFile(store.path, 'utf8')).iv;

      const session = new Session(new HttpClient(origin), store);
      const token = await session.token();
      expect(token).toBe('refreshed-access-token');

      const ivAfter = JSON.parse(await readFile(store.path, 'utf8')).iv;
      expect(ivAfter).not.toBe(ivBefore);

      // Wrapping key was created once and reused safely across atomic ciphertext updates.
      const setCalls = fake.calls.filter(c => c.args[0] === '-i' || c.args[0] === 'store');
      expect(setCalls).toHaveLength(1);
    }
  });
});

describe('Windows DPAPI backend (mocked runner portable verification)', () => {
  it('preserves version 1 DPAPI ciphertext format and fails closed on non-zero PowerShell exit', async () => {
    const root = await tempDir('mmos-win-mock-');
    const calls: RecordedCall[] = [];
    const runner: CommandRunner = async (command, args, options) => {
      calls.push({ command, args: [...args], stdin: options?.stdin });
      if (args.join(' ').includes('::Protect(')) {
        return { code: 0, stdout: Buffer.from(`ENC:${options?.stdin}`, 'utf8').toString('base64'), stderr: '' };
      }
      const decoded = Buffer.from(options?.stdin ?? '', 'base64').toString('utf8');
      if (!decoded.startsWith('ENC:')) return { code: 1, stdout: '', stderr: 'bad ciphertext' };
      return { code: 0, stdout: decoded.slice(4), stderr: '' };
    };
    const origin = 'https://mmos.example';
    const store = new CredentialStore(root, 'work', origin, { platform: 'win32', runner });
    const payload = sampleCredentials(origin);

    await store.save(payload);
    for (const call of calls) {
      expect(call.args.join(' ')).not.toContain('access-secret-token');
    }
    const disk = JSON.parse(await readFile(store.path, 'utf8'));
    expect(disk.version).toBe(1);
    expect(typeof disk.ciphertext).toBe('string');
    expect(await store.load()).toEqual(payload);

    // Corrupted ciphertext fails closed with SECURE_STORE_FAILED.
    await writeFile(store.path, JSON.stringify({ version: 1, ciphertext: Buffer.from('corrupt').toString('base64') }));
    await expect(store.load()).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });
  });
});

describe('Key material encoding and account validation', () => {
  it('round-trips 32-byte keys and rejects malformed key material or account IDs', async () => {
    const key = Buffer.alloc(32, 0xab);
    const encoded = encodeKeyMaterial(key);
    expect(decodeKeyMaterial(encoded).equals(key)).toBe(true);
    expect(decodeKeyMaterial(`0x${Buffer.from(encoded, 'utf8').toString('hex')}`).equals(key)).toBe(true);

    expect(() => encodeKeyMaterial(Buffer.alloc(16))).toThrow();
    expect(() => decodeKeyMaterial('')).toThrow();
    expect(() => decodeKeyMaterial('wrong-prefix:AAAA')).toThrow();
    expect(() => decodeKeyMaterial('mmos-key-v1:not-valid-length')).toThrow();
    expect(() => decodeKeyMaterial('mmos-key-v1:!!!invalid!!!')).toThrow();

    const mac = new MacOsKeychainProvider(async () => ({ code: 0, stdout: '', stderr: '' }));
    const lin = new LinuxSecretServiceProvider(async () => ({ code: 0, stdout: '', stderr: '' }));
    await expect(mac.getKey('../bad-account')).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });
    await expect(lin.getKey('bad account with spaces')).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });
  });
});
