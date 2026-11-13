import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { test, expect } from '@playwright/test';

const executable = resolve('../../packages/mmos-cli/dist/main.js');
function cli(args: string[]) {
  const output = execFileSync(process.execPath, [executable, ...args], {
    env: process.env, encoding: 'utf8', timeout: 35_000,
  });
  const envelope = JSON.parse(output);
  expect(envelope.ok).toBe(true);
  return envelope.data;
}

test('terminal pairing, employee consent, real queries and immediate revoke', async ({ page, context }) => {
  const fixture = JSON.parse(readFileSync(process.env.MMOS_CLI_E2E_FIXTURES!, 'utf8'));
  cli(['profile', 'add', 'browser-test', '--url', process.env.MMOS_CLI_E2E_ORIGIN!]);
  cli(['profile', 'use', 'browser-test']);
  const login = cli(['auth', 'login', '--no-wait']);
  await page.route('**/api/v1/iam/session', route => route.fulfill({
    json: { authenticated: false, configured: true, sso_enabled: true, user: null },
  }));
  await page.route('**/api/v1/iam/feishu/login?*', route => route.fulfill({ body: 'SSO test boundary' }));
  await page.goto(login.verification_uri);
  await page.getByRole('button', { name: '使用飞书登录' }).click();
  await page.waitForURL('**/api/v1/iam/feishu/login?*');
  expect(new URL(page.url()).searchParams.get('return_to')).toBe(new URL(login.verification_uri).pathname + new URL(login.verification_uri).search);
  await page.unroute('**/api/v1/iam/session');
  await context.addCookies(fixture.storage.cookies);
  await page.goto(login.verification_uri);
  await expect(page.getByRole('heading', { name: 'CLI 设备授权' })).toBeVisible();
  await expect(page.getByText('页面不存在或无权访问', { exact: true })).toHaveCount(0);
  await expect(page.getByText(login.verification_code, { exact: true })).toBeVisible();
  await expect(page.getByText('cli-browser-test', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '允许授权' })).toBeDisabled();
  await expect(page.getByText('写入授权可创建、修改或提交业务数据，请逐项核对所选能力。')).toHaveCount(0);
  mkdirSync('../../scratch/cli', { recursive: true });
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `../../scratch/cli/authorize-${width}.png`, fullPage: true });
  }
  await page.getByLabel('我已核对终端中的确认码一致').check();
  await page.getByRole('button', { name: '允许授权' }).click();
  await expect(page.getByText('已授权，请返回终端继续。')).toBeVisible();
  expect(cli(['auth', 'wait', '--request-id', login.request_id]).authenticated).toBe(true);
  expect(cli(['whoami']).instance_id).toBe('cli-browser-test');
  const projects = cli(['project', 'list']);
  expect(projects.items.some((item: {project_id: number}) => item.project_id === fixture.project_id)).toBe(true);
  expect(cli(['project', 'get', '--id', String(fixture.project_id)]).project_id).toBe(fixture.project_id);
  expect(cli(['quotation', 'context', '--project-id', String(fixture.project_id)]).project_id).toBe(fixture.project_id);
  expect(cli(['trial', 'get', '--project-id', String(fixture.project_id)]).project_id).toBe(fixture.project_id);
  await page.goto('/cli/devices');
  await expect(page.getByRole('heading', { name: '我的 CLI 委托' })).toBeVisible();
  await page.getByRole('button', { name: /^撤销 / }).first().click();
  await expect(page.getByText('已撤销', { exact: true })).toBeVisible();
  const rejected = spawnSync(process.execPath, [executable, 'project', 'list'], {
    env: process.env, encoding: 'utf8', timeout: 35_000,
  });
  expect(rejected.status).toBe(3);
  expect(JSON.parse(rejected.stdout).ok).toBe(false);
  await page.screenshot({ path: '../../scratch/cli/devices-390.png', fullPage: true });
  const repaired = cli(['auth', 'login', '--no-wait']);
  await page.goto(repaired.verification_uri);
  await expect(page.getByText(repaired.verification_code, { exact: true })).toBeVisible();
  await page.getByText('读取审批待办', { exact: true }).click();
  await expect(page.getByLabel('读取审批待办', { exact: true })).not.toBeChecked();
  await page.getByLabel('我已核对终端中的确认码一致').check();
  await page.getByRole('button', { name: '允许授权' }).click();
  await expect(page.getByText('已授权，请返回终端继续。')).toBeVisible();
  expect(cli(['auth', 'wait', '--request-id', repaired.request_id]).authenticated).toBe(true);
  const scopeDenied = spawnSync(process.execPath, [executable, 'approval', 'count'], {
    env: process.env, encoding: 'utf8', timeout: 35_000,
  });
  expect(scopeDenied.status).toBe(4);
  expect(JSON.parse(scopeDenied.stdout).error.code).toBe('SCOPE_DENIED');
  expect(cli(['auth', 'logout']).revoked).toBe(true);
  const writeLogin = cli(['auth', 'login', '--no-wait', '--scopes', 'requirement:read,requirement:write']);
  await page.goto(writeLogin.verification_uri);
  await expect(page.getByLabel('创建和修改需求、承接需求')).toBeChecked();
  await expect(page.getByText('写入授权可创建、修改或提交业务数据，请逐项核对所选能力。')).toBeVisible();
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({width,height:900});
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({path:`../../scratch/cli/authorize-write-${width}.png`,fullPage:true});
  }
  await page.getByLabel('我已核对终端中的确认码一致').check();
  await page.getByRole('button', {name:'允许授权'}).click();
  await expect(page.getByText('已授权，请返回终端继续。')).toBeVisible();
  expect(cli(['auth','wait','--request-id',writeLogin.request_id]).authenticated).toBe(true);
  const options = cli(['requirement','options','--limit','1']);
  expect(options.items.length).toBe(1);
  expect(Object.keys(options.items[0]).sort()).toEqual(['id','label']);
  const createPath = resolve('../../scratch/cli/create.json');
  writeFileSync(createPath,JSON.stringify({name:'CLI browser draft',business_type:'标注',customer_id:options.items[0].id}));
  const args = ['requirement','create','--data',`@${createPath}`,'--idempotency-key','browser-create-1'];
  expect(cli([...args,'--dry-run']).dry_run).toBe(true);
  const created = cli(args);
  const replay = cli(['call','requirement.create',...args.slice(2)]);
  expect(replay.id).toBe(created.id);
  const receipt = cli(['operation','result','--command-id','requirement.create','--idempotency-key','browser-create-1']);
  expect(receipt.status).toBe('SUCCEEDED');
  expect(receipt.result.id).toBe(created.id);
  const patchPath = resolve('../../scratch/cli/patch.json');
  writeFileSync(patchPath,JSON.stringify({id:created.id,version:created.version,accepts_part_time:false,source_text:null}));
  const updated = cli(['requirement','update','--data',`@${patchPath}`,'--idempotency-key','browser-patch-1']);
  expect(updated.accepts_part_time).toBe(false);
  expect(updated.version).toBeGreaterThan(created.version);
  const stale = spawnSync(process.execPath,[executable,'requirement','update','--data',`@${patchPath}`,'--idempotency-key','browser-stale-1'],{env:process.env,encoding:'utf8',timeout:35000});
  expect(stale.status).toBe(5);
  expect(JSON.parse(stale.stdout).ok).toBe(false);
  expect(cli(['requirement','get','--id',String(created.id)]).version).toBe(updated.version);
  await page.goto('/cli/devices');
  await page.getByRole('button',{name:/^撤销 /}).first().click();
  await expect(page.getByRole('button',{name:/^撤销 /}).first()).toBeDisabled();
  const denied = spawnSync(process.execPath,[executable,'operation','result','--command-id','requirement.create','--idempotency-key','browser-create-1'],{env:process.env,encoding:'utf8',timeout:35000});
  expect(denied.status).toBe(3);
});
