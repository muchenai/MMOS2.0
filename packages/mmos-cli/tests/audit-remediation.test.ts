import { mkdtemp, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { KeyringEnvelopeBackend } from '../src/auth/backends/envelope.js';
import { MacOsKeychainProvider } from '../src/auth/backends/macos-keychain.js';
import { defaultCommandRunner, type KeyringProvider } from '../src/auth/backends/types.js';
import { WindowsDpapiBackend } from '../src/auth/backends/windows-dpapi.js';
import { CredentialStore } from '../src/auth/credentials.js';
import { Session } from '../src/auth/session.js';
import { mergePayload, parseCommand, validateParams } from '../src/commands.js';
import { operation, reviewCommand } from '../src/operations.js';
import type { HttpClient } from '../src/runtime/http.js';
import { CliError } from '../src/runtime/output.js';
import { ProfileStore } from '../src/runtime/profile.js';
import { shortcut } from '../src/shortcuts.js';

const tempDirs: string[] = [];

async function makeTempDir(prefix: string): Promise<string> {
  const dir = await mkdtemp(join(tmpdir(), prefix));
  tempDirs.push(dir);
  return dir;
}

afterEach(async () => {
  process.exitCode = undefined;
  while (tempDirs.length) {
    const dir = tempDirs.pop()!;
    await rm(dir, { recursive: true, force: true });
  }
});

describe('Audit remediation: cross-platform credentials & local state', () => {
  it('deletes local ciphertext before deleting OS key in KeyringEnvelopeBackend.clear()', async () => {
    const dir = await makeTempDir('mmos-clear-order-');
    const events: string[] = [];
    let storedKey: Buffer | null = null;
    const provider: KeyringProvider = {
      id: 'macos-keychain',
      name: 'macOS Keychain',
      async getKey() {
        return storedKey ? Buffer.from(storedKey) : null;
      },
      async setKey(_account, key) {
        storedKey = Buffer.from(key);
      },
      async deleteKey() {
        // Verify local file is already gone before OS key is deleted!
        const { access } = await import('node:fs/promises');
        const exists = await access(backend.location).then(() => true, () => false);
        events.push(`deleteKey:fileExists=${exists}`);
        storedKey = null;
      },
    };
    const backend = new KeyringEnvelopeBackend(dir, 'default', 'https://erp.example.com', 'k1', provider);
    await backend.save(JSON.stringify({ secret: 'top-secret' }));
    await backend.clear();
    expect(events).toEqual(['deleteKey:fileExists=false']);
  });

  it.each(['null', 'false', '0', '""'])(
    'rejects falsy JSON %s in KeyringEnvelopeBackend, WindowsDpapiBackend, and ProfileStore',
    async literal => {
      const dir = await makeTempDir('mmos-falsy-json-');
      const provider: KeyringProvider = {
        id: 'linux-secret-service',
        name: 'Linux Secret Service',
        async getKey() { return null; },
        async setKey() {},
        async deleteKey() {},
      };
      const envBackend = new KeyringEnvelopeBackend(dir, 'default', 'https://erp.example.com', 'env', provider);
      await writeFile(envBackend.location, literal, 'utf8');
      await expect(envBackend.load()).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });

      const dpapiBackend = new WindowsDpapiBackend(dir, 'win');
      await writeFile(dpapiBackend.location, literal, 'utf8');
      await expect(dpapiBackend.load()).rejects.toMatchObject({ code: 'SECURE_STORE_FAILED', exitCode: 6 });

      const profileStore = new ProfileStore(dir);
      await writeFile(join(dir, 'profiles.json'), literal, 'utf8');
      await expect(profileStore.load()).rejects.toMatchObject({ code: 'LOCAL_STATE_INVALID', exitCode: 6 });
    },
  );

  it('canonicalizes symlinked directories so account keys match across paths', async () => {
    const base = await makeTempDir('mmos-symlink-');
    const realDir = join(base, 'real-home');
    const linkDir = join(base, 'link-home');
    const { mkdir } = await import('node:fs/promises');
    await mkdir(realDir, { recursive: true });
    let linked = false;
    try {
      await symlink(realDir, linkDir, process.platform === 'win32' ? 'junction' : 'dir');
      linked = true;
    } catch {
      linked = false;
    }
    if (!linked) return;

    const provider: KeyringProvider = {
      id: 'macos-keychain',
      name: 'macOS Keychain',
      async getKey() { return null; },
      async setKey() {},
      async deleteKey() {},
    };
    const fromReal = new KeyringEnvelopeBackend(join(realDir, 'nested'), 'dev', 'https://erp.example.com', 'k', provider);
    const fromLink = new KeyringEnvelopeBackend(join(linkDir, 'nested'), 'dev', 'https://erp.example.com', 'k', provider);
    expect(fromLink.account).toBe(fromReal.account);
  });

  it('preserves stdout security: diagnostics when macOS security -i stderr only has prompt', async () => {
    const provider = new MacOsKeychainProvider(async () => ({
      code: 0,
      stdout: 'security: SecKeychainItemCreateFromContent: User interaction is not allowed.\n',
      stderr: 'security> ',
    }));
    await expect(provider.setKey('a'.repeat(64), Buffer.alloc(32, 7))).rejects.toMatchObject({
      code: 'SECURE_STORE_UNAVAILABLE',
      exitCode: 6,
    });
  });

  it('kills unresponsive subprocesses and resolves with ETIMEDOUT in defaultCommandRunner', async () => {
    const result = await defaultCommandRunner(
      process.execPath,
      ['-e', 'setInterval(() => {}, 1000)'],
      { timeoutMs: 100 },
    );
    expect(result.errorCode).toBe('ETIMEDOUT');
  });

  it('cancels server device request if initial local credential save fails during login', async () => {
    const dir = await makeTempDir('mmos-login-cancel-');
    const calls: string[] = [];
    const http = {
      origin: 'https://erp.example.com',
      async request(path: string) {
        calls.push(path);
        if (path.endsWith('/device-requests')) {
          return {
            ok: true,
            data: {
              id: 'req-123',
              device_secret: 'sec-123',
              instance_id: 'inst-1',
              verification_code: 'ABCD-1234',
              verification_uri: 'https://erp.example.com/cli/authorize/req-123',
              expires_at: new Date(Date.now() + 60_000).toISOString(),
              interval: 2,
            },
            meta: { request_id: 'r1', contract_version: '1' },
          };
        }
        return { ok: true, data: { cancelled: true }, meta: { request_id: 'r2', contract_version: '1' } };
      },
    } as unknown as HttpClient;
    const store = new CredentialStore(dir, 'default', 'https://erp.example.com', {
      backend: {
        id: 'failing-backend',
        name: 'Failing Backend',
        location: join(dir, 'fail.credentials.json'),
        async load() { return null; },
        async save() { throw new CliError('SECURE_STORE_UNAVAILABLE', 6, 'Keyring locked'); },
        async clear() {},
      },
    });
    const session = new Session(http, store);
    await expect(session.login(['project:read'])).rejects.toMatchObject({
      code: 'SECURE_STORE_UNAVAILABLE',
      exitCode: 6,
    });
    expect(calls).toEqual([
      '/api/v1/iam/cli/device-requests',
      '/api/v1/iam/cli/device-requests/req-123/cancel',
    ]);
  });
});

describe('Audit remediation: parser, schema validator, shortcuts & operations', () => {
  it('does not inject derived domain_idempotency_key into params on session commands', () => {
    const parsed = parseCommand([
      'trial',
      'correction',
      '--trial-id',
      '1',
      '--version',
      '2',
      '--result',
      'SUCCESS',
      '--reason',
      'fix',
      '--idempotency-key',
      'key-123456',
    ]);
    expect(parsed.id).toBe('trial.correction');
    expect(Object.hasOwn(parsed.params, 'idempotency_key')).toBe(false);
    expect(parsed.flags['idempotency-key']).toBe('key-123456');
  });

  it('accepts empty-string flag values instead of raising INVALID_FLAG', () => {
    const parsed = parseCommand(['project', 'list', '--search', '']);
    expect(parsed.id).toBe('project.list');
    expect(parsed.params.search).toBe('');
  });

  it('rejects prototype keys in validateParams and --version on subcommands', () => {
    expect(() => validateParams('project.list', { toString: 'boom' })).toThrowError(
      expect.objectContaining({ code: 'UNKNOWN_PARAMETER', exitCode: 2 }),
    );
    expect(() => validateParams('project.list', { constructor: 'boom' })).toThrowError(
      expect.objectContaining({ code: 'UNKNOWN_PARAMETER', exitCode: 2 }),
    );
    expect(() => parseCommand(['project', 'list', '--version'])).toThrowError(
      expect.objectContaining({ code: 'UNSUPPORTED_FLAG', exitCode: 2 }),
    );
    expect(parseCommand(['--version']).flags.version).toBe(true);
  });

  it('validates ISO date formats locally in validateParams', () => {
    expect(() =>
      validateParams('hr.person.attendance.days', {
        person_id: 1,
        date_from: '2026-02-30',
        date_to: '2026-03-01',
      }),
    ).toThrowError(expect.objectContaining({ code: 'INVALID_PARAMETER', exitCode: 2 }));
    expect(() =>
      validateParams('hr.person.attendance.days', {
        person_id: 1,
        date_from: '2026-02-28',
        date_to: '2026-03-01',
      }),
    ).not.toThrow();
  });

  it('rethrows fatal auth and secure-store errors from shortcuts instead of returning partial ok', async () => {
    await expect(
      shortcut('finance', {}, async () => {
        throw new CliError('LOGIN_REQUIRED', 3, 'Run auth login');
      }),
    ).rejects.toMatchObject({ code: 'LOGIN_REQUIRED', exitCode: 3 });

    await expect(
      shortcut('finance', {}, async () => {
        throw new CliError('SECURE_STORE_UNAVAILABLE', 6, 'Keychain locked');
      }),
    ).rejects.toMatchObject({ code: 'SECURE_STORE_UNAVAILABLE', exitCode: 6 });
  });

  it('maps COMMAND_NOT_ENABLED to unavailable and detects page-based truncation in shortcuts', async () => {
    const res = await shortcut('+onboarding-today', {}, async cmd => {
      if (cmd === 'hr.onboarding.page') return { total: 50, items: [{ id: 1 }] };
      if (cmd === 'hr.candidate.arrivals') throw new CliError('COMMAND_NOT_ENABLED', 5);
      return { total: 0, items: [] };
    });
    expect(res.partial).toBe(true);
    expect(res.parts.arrivals.status).toBe('unavailable');
    expect(res.parts.onboarding_page.status).toBe('ok');
  });

  it('sets exitCode 11 on operation execute for async_mode=job commands and maps RECRUITMENT_REQUEST', async () => {
    const requestMock = vi.fn(async (path: string) => {
      if (path.endsWith('/plans/plan-1')) {
        return { ok: true, data: { command_id: 'hr.renewal.signing' }, meta: { request_id: 'r1', contract_version: '1' } };
      }
      if (path.endsWith('/execute')) {
        return { ok: true, data: { queued: true }, meta: { request_id: 'r2', contract_version: '1' } };
      }
      return {
        ok: true,
        data: { id: 9, type: 'RECRUITMENT_REQUEST' },
        meta: { request_id: 'r3', contract_version: '1' },
      };
    });
    const fakeSession = { request: requestMock } as unknown as Session;
    await operation(
      {
        path: ['operation', 'execute'],
        params: {},
        flags: { id: 'plan-1', 'idempotency-key': 'idem-key-123' },
        format: 'json',
      },
      fakeSession,
    );
    expect(process.exitCode).toBe(11);

    const mapped = await reviewCommand(
      {
        path: ['approval', 'review'],
        params: { task_id: 9 },
        flags: { decision: 'approve' },
        format: 'json',
      },
      fakeSession,
    );
    expect(mapped).toBe('approval.recruitment-request.approve');
  });

  it('rejects NUL bytes in flags, validateParams, and merged JSON payloads with exit code 2', () => {
    expect(() => parseCommand(['project', 'list', '--search', 'abc\0def'])).toThrowError(
      expect.objectContaining({ code: 'INVALID_PARAMETER', exitCode: 2 }),
    );
    expect(() => validateParams('project.list', { search: 'abc\0def', limit: 2 })).toThrowError(
      expect.objectContaining({ code: 'INVALID_PARAMETER', exitCode: 2 }),
    );
    expect(() =>
      validateParams('settlement.income.create', {
        business_date: '2026-12-14',
        summary: 'ok',
        income: '10.00',
        allocations: [{ receivable_id: 1, amount: '10.00', note: 'nested\0nul' }],
      }),
    ).toThrowError(expect.objectContaining({ code: 'INVALID_PARAMETER', exitCode: 2 }));
    const parsed = parseCommand(['call', 'project.list', '--data', '@payload.json']);
    expect(() =>
      mergePayload(parsed, JSON.parse('{"search":"abc\\u0000def","limit":2}')),
    ).toThrowError(expect.objectContaining({ code: 'INVALID_PARAMETER', exitCode: 2 }));
  });

  it('normalizes operation plan and get confirmation_url to full HTTPS origin and rejects cross-origin', async () => {
    const planId = '11111111-1111-1111-1111-111111111111';
    const makeSession = (confirmationUrl: string, origin = 'https://mmostest.muchenai.com') =>
      ({
        http: { origin },
        request: vi.fn(async () => ({
          ok: true,
          data: {
            id: planId,
            command_id: 'requirement.unpublish',
            status: 'PENDING',
            confirmation_url: confirmationUrl,
          },
          meta: { request_id: 'r1', contract_version: '1' },
        })),
      }) as unknown as Session;

    const planCmd = {
      path: ['operation', 'plan'],
      id: 'requirement.unpublish',
      params: { id: 1, version: 1, reason: 'test' },
      flags: { 'command-id': 'requirement.unpublish' },
      format: 'json',
    };
    const fromRelative = await operation(planCmd, makeSession(`/cli/plans/${planId}`));
    expect(fromRelative.data).toMatchObject({
      confirmation_url: `https://mmostest.muchenai.com/cli/plans/${planId}`,
    });
    expect(process.exitCode).toBe(10);

    const fromHttpSameHost = await operation(
      { path: ['operation', 'get'], params: {}, flags: { id: planId }, format: 'json' },
      makeSession(`http://mmostest.muchenai.com/cli/plans/${planId}`),
    );
    expect(fromHttpSameHost.data).toMatchObject({
      confirmation_url: `https://mmostest.muchenai.com/cli/plans/${planId}`,
    });

    process.exitCode = undefined;
    await expect(
      operation(planCmd, makeSession(`https://evil.example/cli/plans/${planId}`)),
    ).rejects.toMatchObject({ code: 'ORIGIN_MISMATCH', exitCode: 6 });
    expect(process.exitCode).toBeUndefined();
  });
});
