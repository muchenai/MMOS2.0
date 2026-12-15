import { afterEach, expect, it } from 'vitest';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { manifest, mergePayload, parseCommand } from '../src/commands.js';

const execute = promisify(execFile);
const entry = fileURLToPath(new URL('../dist/main.js', import.meta.url));
const directories: string[] = [];
afterEach(async () => { await Promise.all(directories.splice(0).map(directory => rm(directory, { recursive: true, force: true }))); });
async function child(argv: string[], root?: string) {
  root ??= await mkdtemp(join(tmpdir(), 'mmos-process-'));
  directories.push(root);
  try { const value = await execute(process.execPath, [entry, ...argv], { env: { ...process.env, MMOS_CLI_HOME: root } }); return { ...value, code: 0 }; }
  catch (error) { return error as { stdout: string; stderr: string; code: number }; }
}

it('prints a single JSON envelope in a real process and performs dry run locally', async () => {
  const response = await child(['project', 'get', '--id', '7', '--dry-run']);
  expect(response.code).toBe(0);
  expect(response.stderr).toBe('');
  expect(JSON.parse(response.stdout)).toMatchObject({ ok: true, data: { command_id: 'project.get', params: { id: 7 }, dry_run: true }, meta: { contract_version: '1' } });
});
it('reads the bundled schema and skills without a repository or profile', async () => {
  expect(JSON.parse((await child(['schema', 'project.get'])).stdout).data.command_id).toBe('project.get');
  expect(JSON.parse((await child(['skills', 'read', 'mmos-shared'])).stdout).data.content).toContain('mmos-cli');
});
it('从随包契约离线区分回款的两种办理方式和确认要求', async () => {
  const guide = await child(['schema', 'settlement.receipt.create', '--replacements']);
  expect(guide.code).toBe(0);
  expect(JSON.parse(guide.stdout).data).toMatchObject({ count: 1, items: [{
    command_id: 'settlement.receipt.create',
    reason: expect.stringContaining('累计'),
    replacements: [
      { command_id: 'settlement.income.create', scope: 'settlement:income:create', confirmation_mode: 'session' },
      { command_id: 'settlement.invoice.register-receipt', required: expect.arrayContaining(['invoice_id', 'cumulative_amount']) },
    ],
  }] });
  const filtered = await child(['schema', '--domain', 'settlement', '--replacements']);
  expect(JSON.parse(filtered.stdout).data.count).toBe(11);
  const excluded = await child(['schema', 'settlement.receipt.reverse', '--replacements']);
  expect(JSON.parse(excluded.stdout).data).toEqual({ count: 0, items: [] });
});

it('零额办结要求开票申请 ID，并用新命令创建确认计划', async () => {
  const id = 'finance.billing-application.complete-zero';
  const oldParams = await child(['call', id, '--group-id', '7', '--version', '2', '--reason', '零额办结']);
  expect(oldParams.code).toBe(2);
  const args = ['--application-id', '9', '--version', '2', '--reason', '零额办结'];
  const target = await child(['call', id, ...args]);
  expect(target.code).toBe(10);
  expect(JSON.parse(target.stdout).error).toMatchObject({ code: 'CONFIRMATION_REQUIRED', hint: expect.stringContaining(id) });
  const dry = await child(['operation', 'plan', '--command-id', id, ...args, '--dry-run']);
  expect(dry.code).toBe(0);
  expect(JSON.parse(dry.stdout).data).toMatchObject({ command_id: id, params: { application_id: 9, version: 2 }, dry_run: true });
});

it.each([
  ['call', 'unknown', '--dry-run'], ['project', 'get', '--id', 'NaN'], ['project', 'get', '--data', '{bad'],
  ['project', 'get', '--id', '1', '--data', '-bad'], ['skills', 'read', '../../secret'],
])('rejects malformed argv with stable nonzero JSON %j', async (...argv) => {
  const response = await child(argv);
  expect(response.code).toBe(2);
  expect(JSON.parse(response.stdout)).toMatchObject({ ok: false, error: { retryable: false } });
});
it('strictly merges flag and JSON parameters preserving required fields', () => {
  const command = parseCommand(['project', 'get', '--id', '7', '--data', '-']);
  expect(mergePayload(command, {})).toEqual({ id: 7 });
  expect(() => mergePayload(command, { id: 8 })).toThrow();
});
it('lists and reads every bundled skill in real processes', async () => {
  const listed = JSON.parse((await child(['skills', 'list'])).stdout).data.items;
  expect(listed).toEqual(expect.arrayContaining([
    'mmos-shared', 'mmos-project', 'mmos-quotation', 'mmos-acceptance', 'mmos-settlement', 'mmos-approval',
    'mmos-output', 'mmos-attendance', 'mmos-operating', 'mmos-scheduling', 'mmos-finance', 'mmos-customer',
    'mmos-organization', 'mmos-payroll', 'mmos-hr', 'mmos-hr-onboarding', 'mmos-hr-contracts',
    'mmos-integration', 'mmos-iam-audit',
  ]));
  for (const name of listed) {
    const response = await child(['skills', 'read', name]);
    expect(response.code).toBe(0);
    const content = JSON.parse(response.stdout).data.content as string;
    expect(content).toContain('schema');
    expect(content).toMatch(new RegExp(`^---\\r?\\nname: ${name}\\r?\\ndescription: .+\\r?\\n---\\r?\\n`));
  }
  const iamSkill = JSON.parse((await child(['skills', 'read', 'mmos-iam-audit'])).stdout).data.content as string;
  expect(iamSkill).toContain('iam:authorization:preview');
  expect(iamSkill).not.toMatch(/只读查询与预览（`iam:authorization:read`）/);
  const integrationSkill = JSON.parse((await child(['skills', 'read', 'mmos-integration'])).stdout).data.content as string;
  const integrationDomain = manifest.domains?.find(item => item.domain === 'integration');
  expect(integrationDomain).toMatchObject({ command_count: 95, available_count: 92, not_enabled_count: 3 });
  expect(integrationSkill).toContain('95 条命令（92 可用 + 3 明确停用）');
});

it('executes multipart historical-contract commands with --data @file.json and optional --file in real processes', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'mmos-multipart-proc-'));
  directories.push(dir);
  const contractFile = join(dir, 'contract.json');
  await writeFile(contractFile, JSON.stringify({
    person_id: 7,
    request_key: '11111111-1111-4111-8111-111111111111',
    reason: '补录历史纸质合同',
    contract_number: 'HT-PROC-001',
    contract_type: 'LABOR',
    contract_form: 'NEW',
    affiliation: 'COMPANY',
  }), 'utf8');
  const dryCreate = await child([
    'hr', 'historical-contract', 'create',
    '--data', `@${contractFile}`,
    '--file', 'scanned.pdf',
    '--idempotency-key', 'hc-proc-1',
    '--dry-run',
  ], dir);
  expect(dryCreate.code).toBe(0);
  expect(JSON.parse(dryCreate.stdout)).toMatchObject({
    ok: true,
    data: {
      command_id: 'hr.historical-contract.create',
      idempotency_key: 'hc-proc-1',
      dry_run: true,
      params: { person_id: 7, contract_number: 'HT-PROC-001', file: 'scanned.pdf' },
    },
  });

  const updateFile = join(dir, 'update.json');
  await writeFile(updateFile, JSON.stringify({
    expected_revision: 1,
    contract_type: 'LABOR',
    contract_number: 'HT-PROC-001',
    contract_form: 'NEW',
    affiliation: 'COMPANY',
    reason: '更正合同',
  }), 'utf8');
  const dryUpdate = await child([
    'hr', 'historical-contract', 'update',
    '--contract-id', '15',
    '--data', `@${updateFile}`,
    '--idempotency-key', 'hc-proc-2',
    '--dry-run',
  ], dir);
  expect(dryUpdate.code).toBe(0);
  expect(JSON.parse(dryUpdate.stdout)).toMatchObject({
    ok: true,
    data: {
      command_id: 'hr.historical-contract.update',
      idempotency_key: 'hc-proc-2',
      dry_run: true,
      params: { contract_id: 15, expected_revision: 1, contract_number: 'HT-PROC-001' },
    },
  });
});
it.each([['file', 'download'], ['call', 'file.download']])('requires output before authentication for %j', async (...command) => {
  const response = await child([...command, '--id', '7']);
  expect(response.code).toBe(2);
  expect(JSON.parse(response.stdout).error.code).toBe('OUTPUT_REQUIRED');
});

it('lists disabled command reasons in help and rejects bypass flags before authentication', async () => {
  const response = await child(['--help']);
  expect(response.code).toBe(0);
  expect(response.stdout).toContain('Windows CurrentUser DPAPI, macOS Keychain, or Linux Secret Service');
  expect(response.stdout).toContain('settlement.receipt.reverse');
  expect(response.stdout).toContain('当前尚无回款冲销业务能力');
  for (const argv of [
    ['requirement','unpublish','--id','1','--version','1','--yes'],
    ['operation','execute','--id','11111111-1111-1111-1111-111111111111','--idempotency-key','key','--data','-'],
    ['operation','execute','--id','11111111-1111-1111-1111-111111111111','--idempotency-key','key','--command-id','project.reassign'],
  ]) {
    const invalid = await child(argv);
    expect(invalid.code).toBe(2);
    expect(JSON.parse(invalid.stdout).ok).toBe(false);
  }
  const disabled = await child(['settlement','receipt','reverse']);
  expect(disabled.code).toBe(5);
  expect(JSON.parse(disabled.stdout).error).toMatchObject({code:'COMMAND_NOT_ENABLED',hint:expect.stringContaining('当前尚无回款冲销业务能力')});
});

it('keeps sensitive dry-run as local validation without a profile or execution key', async () => {
  const response = await child(['requirement','unpublish','--id','1','--version','2','--dry-run']);
  expect(response.code).toBe(0);
  expect(JSON.parse(response.stdout)).toMatchObject({ok:true,data:{command_id:'requirement.unpublish',params:{id:1,version:2},dry_run:true}});
});
