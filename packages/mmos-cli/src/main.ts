#!/usr/bin/env node
import { readFile } from 'node:fs/promises';
import { parseCommand, manifest, commandSpec, disabledHint, filterManifest, isDownloadSpec, listScopes, mergePayload, replacementGuide, validateParams, invocationPayload, type Parsed } from './commands.js';
import { CliError, result, failure, render, type Envelope } from './runtime/output.js';
import { ProfileStore } from './runtime/profile.js';
import { HttpClient } from './runtime/http.js';
import { CredentialStore } from './auth/credentials.js';
import { shortcut } from './shortcuts.js';
import { Session } from './auth/session.js';

import { operation, requireConfirmation, requireEnabled, reviewCommand } from './operations.js';

const skills = [
  'mmos-shared',
  'mmos-project',
  'mmos-quotation',
  'mmos-acceptance',
  'mmos-settlement',
  'mmos-approval',
  'mmos-output',
  'mmos-attendance',
  'mmos-operating',
  'mmos-scheduling',
  'mmos-finance',
  'mmos-customer',
  'mmos-organization',
  'mmos-payroll',
  'mmos-hr',
  'mmos-hr-onboarding',
  'mmos-hr-contracts',
  'mmos-integration',
  'mmos-iam-audit',
];
const help = `mmos-cli — employee-delegated MMOS client

profile add NAME --url URL | profile list | profile use NAME
auth login [--no-wait] [--scopes SCOPE_OR_PRESET,...] | auth wait [--request-id ID] | auth status | auth logout
默认申请全部已开放的 CLI 操作（含写入和敏感读取），实际访问受账号实时权限和网页授权限制。
仅申请普通只读权限可用 auth login --scopes all:read，限定项目查询可用 auth login --scopes project:read。
whoami | doctor | capabilities [--domain DOMAIN] | scopes list [--domain DOMAIN]
schema [ID] [--domain DOMAIN] [--search TEXT] [--list] [--replacements] | skills list | skills read NAME
--replacements 离线列出旧命令的正式入口和新参数，不转换或执行旧请求。
project list [--search TEXT] [--limit 1..100] [--offset N] [--page-all] [--max-pages 1..100]
project get --id ID | quotation context --project-id ID
project +brief --id ID | work +today | output +summary --project-id ID | attendance +month --month YYYY-MM | operating +dashboard | finance +overview | customer +brief --id ID | hr +person-brief --id ID | hr +onboarding-today
file download --id ID --output PATH [--overwrite]
file upload --project-id ID --purpose PURPOSE --file PATH --idempotency-key KEY
file upload-result --idempotency-key KEY
Operations and their flags are listed by schema. Boolean filters accept true/false.
call ID --data @file.json|- [--idempotency-key KEY] [--dry-run]
operation plan --command-id ID --data @payload.json
operation get --id UUID
operation execute --id UUID --idempotency-key KEY
operation result --command-id ID --idempotency-key KEY
approval review --task-id ID --version N --decision approve|return [--reason TEXT]

Global options --profile NAME, --json (default), --format table, --help, --version.
Business commands support --data @file.json|- and local-only --dry-run.
Exit codes 0 success, 2 arguments, 3 login, 4 permission, 5 conflict,
6 transport/local failure or unknown execution outcome, 10 Session confirmation required, 11 async job accepted, 12 partial or truncated result.
Authentication requires OS secure storage (Windows CurrentUser DPAPI, macOS Keychain, or Linux Secret Service). MMOS_CLI_HOME selects the config directory.
`;

async function payload(command: Parsed): Promise<Record<string, unknown>> {
  const source = command.flags.data;
  if (!source) return command.params;
  if (typeof source !== 'string' || !(source === '-' || source.startsWith('@'))) throw new CliError('INVALID_DATA_SOURCE', 2, 'Use --data @file.json or --data -');
  try {
    let text = '';
    if (source === '-') {
      process.stdin.setEncoding('utf8');
      for await (const chunk of process.stdin) {
        text += chunk;
        if (text.length > 1_000_000) throw new CliError('PAYLOAD_TOO_LARGE');
      }
    } else text = await readFile(source.slice(1), 'utf8');
    if (text.length > 1_000_000) throw new CliError('PAYLOAD_TOO_LARGE');
    return mergePayload(command, JSON.parse(text));
  } catch (error) {
    if (error instanceof CliError) throw error;
    throw new CliError('INVALID_JSON_INPUT');
  }
}

interface Page { count: number; items: unknown[]; has_more: boolean; next_offset: number | null; pages_read: number; truncated: boolean }
async function invoke(command: Parsed, params: Record<string, unknown>, session: Session): Promise<Envelope> {
  const spec = commandSpec(command.id!);
  const send = async (value: Record<string, unknown>) => {
    const body = invocationPayload(command, value);
    const options = 'idempotency_key' in body ? { executionContext: { commandId: spec.command_id, idempotencyKey: String(body.idempotency_key) } } : undefined;
    return session.request<Page>(`/api/v1/assistant/commands/${spec.command_id}/invoke`, body, options);
  };
  const response = await send(params);
  if (spec.async_mode === 'job') process.exitCode = 11;
  if (spec.pagination_mode !== 'offset' || !command.flags['page-all']) return response;
  const page = response.data;
  if (!page || !Array.isArray(page.items) || typeof page.has_more !== 'boolean') throw new CliError('PROTOCOL_MISMATCH', 6);
  const merged: Page = { ...page, items: [...page.items], pages_read: 1, truncated: false };
  const maximum = Number(command.flags['max-pages'] ?? 10);
  let offset = Number(params.offset ?? 0);
  while (merged.has_more && merged.pages_read < maximum) {
    try {
      if (!Number.isSafeInteger(merged.next_offset) || merged.next_offset! <= offset || merged.next_offset! > 100000) throw new CliError('INVALID_PAGINATION', 6);
      offset = merged.next_offset!;
      const next = await send({ ...params, offset });
      if (!next.data || !Array.isArray(next.data.items) || typeof next.data.has_more !== 'boolean') throw new CliError('PROTOCOL_MISMATCH', 6);
      merged.items.push(...next.data.items);
      merged.has_more = next.data.has_more;
      merged.next_offset = next.data.next_offset;
      merged.count = next.data.count;
      merged.pages_read++;
      response.meta = next.meta;
    } catch (error) {
      merged.truncated = true;
      const partial = { ...response, ok: false, data: merged, error: { type: 'partial_result', code: 'PARTIAL_RESULT', retryable: false, hint: 'A later page failed. Available data and the next offset are preserved' } };
      throw new CliError(error instanceof CliError ? error.code : 'PARTIAL_RESULT', 12, 'Partial result', partial);
    }
  }
  merged.truncated = merged.has_more;
  response.data = merged;
  if (merged.truncated) process.exitCode = 12;
  return response;
}

async function run(command: Parsed): Promise<Envelope> {
  if (command.path[0] === 'schema') {
    const replacements = command.flags.replacements === true;
    if (command.path[1]) {
      const spec = commandSpec(command.path[1]);
      return result(replacements ? replacementGuide([spec]) : spec);
    }
    const domain = typeof command.flags.domain === 'string' ? command.flags.domain : undefined;
    const search = typeof command.flags.search === 'string' ? command.flags.search : undefined;
    const list = command.flags.list === true;
    return result(domain || search || list || replacements ? filterManifest({ domain, search, list, replacements }) : manifest);
  }
  if (command.path.join(' ') === 'scopes list') {
    return result(listScopes(typeof command.flags.domain === 'string' ? command.flags.domain : undefined));
  }
  if (command.path[0] === 'skills') {
    if (command.path[1] === 'list') return result({ items: skills });
    const name = command.path[2];
    if (!skills.includes(name)) throw new CliError('SKILL_NOT_FOUND');
    return result({ name, content: await readFile(new URL(`../skills/${name}/SKILL.md`, import.meta.url), 'utf8') });
  }
  if (command.id) {
    const params = await payload(command);
    validateParams(command.id, params);
    requireEnabled(command.id);
    const active = commandSpec(command.id);
    const isPlan = command.path.join(' ') === 'operation plan';
    const sensitiveDryRun = command.flags['dry-run'] && active.confirmation_mode === 'session';
    if (!isPlan && !sensitiveDryRun) requireConfirmation(command.id);
    const invocation = isPlan || sensitiveDryRun ? { params, operation_revision: active.operation_revision } : invocationPayload(command, params);
    if (command.flags['dry-run']) return result({ command_id: command.id, ...invocation, dry_run: true });
    if (isDownloadSpec(active) && typeof command.flags.output !== 'string') throw new CliError('OUTPUT_REQUIRED');
    command.params = params;
  }
  const profiles = new ProfileStore();
  if (command.path[0] === 'profile') {
    const [, action, name] = command.path;
    if (action === 'list') return result(await profiles.load());
    if (action === 'add') {
      if (!command.flags.url) throw new CliError('URL_REQUIRED');
      await profiles.add(name, String(command.flags.url));
    } else await profiles.use(name);
    return result(await profiles.load());
  }
  const selected = await profiles.select(typeof command.flags.profile === 'string' ? command.flags.profile : undefined);
  const session = new Session(new HttpClient(selected.origin), new CredentialStore(profiles.directory, selected.name, selected.origin));
  if (command.path[0] === 'auth') {
    switch (command.path[1]) {
      case 'login': {
        const login = await session.login(typeof command.flags.scopes === 'string' ? command.flags.scopes.split(',').map(scope => scope.trim()) : undefined);
        if (command.flags['no-wait']) return login;
        process.stderr.write(JSON.stringify(login.data) + '\n');
        return session.wait();
      }
      case 'wait': return session.wait(typeof command.flags['request-id'] === 'string' ? command.flags['request-id'] : undefined);
      case 'status': return session.status();
      case 'logout': return session.logout();
    }
  }
  if (command.path.join(' ') === 'approval review') {
    const id = await reviewCommand(command, session);
    validateParams(id, command.params);
    requireConfirmation(id);
  }
  if (command.path.join(' ') === 'file upload-result') return session.request('/api/v1/assistant/files/uploads/lookup', { idempotency_key: command.flags['idempotency-key'] });
  if (command.path[0] === 'operation') return operation(command, session);
  if (command.path[0] === 'whoami') return session.status();
  if (command.path[0] === 'doctor') {
    const status = await session.status();
    return { ...status, data: { profile: selected.name, origin: selected.origin, node: process.versions.node, secure_store: session.store.backendName, session: status.data } };
  }
  if (command.path[0] === 'capabilities') {
    const query = typeof command.flags.domain === 'string' ? `?domain=${encodeURIComponent(command.flags.domain)}` : '';
    return session.request(`/api/v1/assistant/commands${query}`);
  }
  if (['+brief', '+today', '+summary', '+month', '+dashboard', '+overview', '+person-brief', '+onboarding-today'].includes(command.path[1] ?? '')) {
    const shortcutKind = command.path[0] === 'hr' ? command.path[1] : command.path[0];
    const data = await shortcut(shortcutKind, command.params, async (id, params) => {
      const spec = commandSpec(id);
      const response = await session.request(`/api/v1/assistant/commands/${id}/invoke`, {params, operation_revision:spec.operation_revision});
      return response.data;
    });
    if (data.partial) process.exitCode = 12;
    return result(data);
  }
  if (command.id) {
    const active = commandSpec(command.id);
    if (isDownloadSpec(active)) {
      if (typeof command.flags.output !== 'string') throw new CliError('OUTPUT_REQUIRED');
      if (command.id === 'file.download') {
        return result(await session.download(Number(command.params.id), command.flags.output, command.flags.overwrite === true));
      }
      return result(await session.downloadCommand(command.id, command.params, active.operation_revision, command.flags.output, command.flags.overwrite === true));
    }
    if (active.transport === 'multipart') {
      const idempotencyKey = String(invocationPayload(command, command.params).idempotency_key);
      if (command.id === 'file.upload') return session.upload(command.params, idempotencyKey);
      return session.uploadCommand(command.id, command.params, idempotencyKey);
    }
    return invoke(command, command.params, session);
  }
  throw new CliError('UNKNOWN_COMMAND');
}

try {
  const command = parseCommand(process.argv.length === 2 ? ['--help'] : process.argv.slice(2));
  if (command.flags.help) process.stdout.write(help + '\n停用命令\n' + manifest.commands.filter(spec => spec.availability === 'not_enabled').map(spec => `${spec.command_id} — ${disabledHint(spec)}`).join('\n') + '\n');
  else if (command.flags.version === true) {
    const { version } = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
    process.stdout.write(`${version}\n`);
  } else process.stdout.write(render(await run(command), command.format) + '\n');
} catch (error) {
  const failed = failure(error);
  process.exitCode = failed.exitCode;
  process.stdout.write(JSON.stringify(failed.envelope) + '\n');
}
