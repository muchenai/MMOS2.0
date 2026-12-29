import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';

const workspace = resolve(import.meta.dirname, '..');
const backend = join(workspace, 'apps', 'erp-server');
const snapshot = join(workspace, 'contracts', 'openapi', 'schema.json');
const generatedClient = join(
  workspace,
  'packages',
  'api-client',
  'src',
  'generated',
  'schema.d.ts',
);

function run(command, args, cwd) {
  const result = spawnSync(command, args, {
    cwd,
    encoding: 'utf8',
    stdio: 'pipe',
  });
  if (result.status !== 0) {
    process.stderr.write(result.stdout ?? '');
    process.stderr.write(result.stderr ?? '');
    throw new Error(`${command} exited with status ${result.status}`);
  }
}

const tempDirectory = await mkdtemp(join(tmpdir(), 'mmos-contracts-'));
const tempSchema = join(tempDirectory, 'schema.json');
const tempClient = join(tempDirectory, 'schema.d.ts');
const tempManifest = join(tempDirectory, 'manifest.json');

try {
  run(
    process.platform === 'win32' ? 'uv.exe' : 'uv',
    [
      'run',
      'python',
      'scripts/export_openapi.py',
      '--output',
      tempSchema,
      '--cli-output',
      tempManifest,
      '--check-cli-coverage',
    ],
    backend,
  );
  const openapiArgs = [
    '--filter',
    '@mmos/api-client',
    'exec',
    'openapi-typescript',
    tempSchema,
    '-o',
    tempClient,
  ];
  if (process.env.npm_execpath) {
    run(process.execPath, [process.env.npm_execpath, ...openapiArgs], workspace);
  } else {
    run(process.platform === 'win32' ? 'pnpm.cmd' : 'pnpm', openapiArgs, workspace);
  }

  const [expectedSchema, actualSchema, expectedClient, actualClient] = await Promise.all([
    readFile(snapshot),
    readFile(tempSchema),
    readFile(generatedClient),
    readFile(tempClient),
  ]);
  if (!expectedSchema.equals(actualSchema) || !expectedClient.equals(actualClient)) {
    throw new Error('OpenAPI snapshot or TypeScript client is stale; run pnpm api-client:generate');
  }
  const expectedManifest = await readFile(join(workspace, 'contracts', 'cli', 'manifest.json'));
  const actualManifest = await readFile(tempManifest);
  if (!expectedManifest.equals(actualManifest)) {
    throw new Error('CLI manifest is stale; run pnpm api-client:generate');
  }
  const parsedManifest = JSON.parse(actualManifest.toString('utf8'));
  const seenIds = new Set();
  const seenPaths = new Set();
  const scopeSet = new Set((parsedManifest.scopes ?? []).map(item => item.scope));
  if (!Array.isArray(parsedManifest.domains) || parsedManifest.domains.length === 0) {
    throw new Error('CLI manifest missing domains catalog');
  }
  if (!Array.isArray(parsedManifest.scopes) || parsedManifest.scopes.length === 0) {
    throw new Error('CLI manifest missing scopes catalog');
  }
  if (!Array.isArray(parsedManifest.scope_presets) || parsedManifest.scope_presets.length === 0) {
    throw new Error('CLI manifest missing scope_presets catalog');
  }
  const restrictedReadScopes = new Set([
    'project:personnel:education-attachment:read',
    'hr:bank-account:read',
    'hr:candidate:attachment:read',
    'hr:person:attachment:read',
    'hr:onboarding-material:sensitive:read',
    'hr:contract:original:read',
    'hr:renewal:original:read',
    'part-time-settlement:identity:read',
    'bank-import:source:read',
    'integration:finance-approval:attachment:read',
    'integration:project-incentive:attachment:read',
    'iam:authorization:preview',
    'payroll:entity:read',
    'payroll:profile:read',
    'payroll:bank-card:read',
    'payroll:audit:read',
    'payroll:closing:read',
    'payroll:profit-commissions:read',
    'payroll:profit-commissions:export',
    'payroll:funding:read',
    'payroll:coverage:read',
    'payroll:payslips:read',
    'payroll:payslips:summary',
    'payroll:payslips:reconcile-read',
    'payroll:payslips:export-read',
    'payroll:settlement:export-read',
    'payroll:tax-filings:read',
    'payroll:tax-filings:download',
    'payroll:arrears:template',
    'payroll:monthly-trial:read',
    'payroll:statutory:read',
    'payroll:attendance-fusion:read',
    'payroll:subsidies:read',
    'payroll:commissions:read',
    'payroll:social-security:read',
    'payroll:cost-grade-center:sensitive:read',
  ]);
  for (const preset of parsedManifest.scope_presets) {
    for (const scope of preset.scopes ?? []) {
      if (!scopeSet.has(scope)) {
        throw new Error(`CLI scope preset ${preset.name} references undeclared scope ${scope}`);
      }
      if (
        (preset.name === 'all:read' || preset.name.endsWith(':read-all')) &&
        restrictedReadScopes.has(scope)
      ) {
        throw new Error(`CLI read preset ${preset.name} must not include restricted scope ${scope}`);
      }
    }
  }
  for (const spec of parsedManifest.commands ?? []) {
    if (seenIds.has(spec.command_id)) {
      throw new Error(`Duplicate command_id in CLI manifest: ${spec.command_id}`);
    }
    seenIds.add(spec.command_id);
    const cliPath = (spec.cli_path ?? []).join(' ');
    if (seenPaths.has(cliPath)) {
      throw new Error(`Duplicate cli_path in CLI manifest: ${cliPath}`);
    }
    seenPaths.add(cliPath);
    if (!scopeSet.has(spec.scope)) {
      throw new Error(`CLI command ${spec.command_id} references undeclared scope ${spec.scope}`);
    }
    if (!spec.domain || !spec.group || !spec.title_zh) {
      throw new Error(`CLI command ${spec.command_id} missing domain/group/title_zh metadata`);
    }
  }
  console.log('OpenAPI snapshot, TypeScript client, and CLI manifest are up to date.');
} finally {
  await rm(tempDirectory, { recursive: true, force: true });
}
