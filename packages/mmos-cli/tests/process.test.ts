import { afterEach, expect, it } from 'vitest';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { mkdtemp, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { mergePayload, parseCommand } from '../src/commands.js';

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
    expect(JSON.parse(response.stdout).data.content).toContain('schema');
  }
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
