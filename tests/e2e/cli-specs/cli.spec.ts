import { readFileSync, mkdirSync, writeFileSync, existsSync, copyFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { test, expect } from '@playwright/test';

const executable = process.env.MMOS_CLI_ENTRY ?? '';
if (!executable) throw new Error('Use the CLI browser runner with MMOS_CLI_ENTRY set.');
function cli(args: string[]) {
  const output = execFileSync(process.execPath, [executable, ...args], {
    env: process.env, encoding: 'utf8', timeout: 35_000,
  });
  const envelope = JSON.parse(output);
  expect(envelope.ok).toBe(true);
  return envelope.data;
}

test.beforeEach(({}, testInfo) => {
  const origin = process.env.MMOS_CLI_E2E_ORIGIN!;
  expect(origin).toMatch(/^http:\/\/127\.0\.0\.1:\d{4,5}$/);
  const name = `browser-${testInfo.testId}`;
  cli(['profile', 'add', name, '--url', origin]);
  const selected = cli(['profile', 'use', name]);
  expect(selected.active).toBe(name);
  expect(selected.profiles[name].origin).toBe(origin);
  mkdirSync('../../scratch/cli', { recursive: true });
});

test('terminal pairing, employee consent, real queries and immediate revoke', async ({ page, context }) => {
  const fixture = JSON.parse(readFileSync(process.env.MMOS_CLI_E2E_FIXTURES!, 'utf8'));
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
  await expect(page.getByText('写入授权可创建、修改或提交业务数据，请逐项核对所选能力。')).toBeVisible();
  await expect(page.getByText('包含高危敏感操作权限')).toBeVisible();
  await expect(page.getByLabel('创建和修改需求、承接需求')).toBeChecked();
  await expect(page.getByText('项目经营', { exact: true })).toBeVisible();
  await expect(page.getByText('审批待办', { exact: true })).toBeVisible();
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `../../scratch/cli/authorize-${width}.png`, fullPage: true });
  }
  await page.getByLabel('我已核对终端中的确认码一致').check();
  await page.getByRole('button', { name: '允许授权' }).click();
  await expect(page.getByText('已授权，请返回终端继续。')).toBeVisible();
  expect(cli(['auth', 'wait', '--request-id', login.request_id]).authenticated).toBe(true);
  const session = cli(['whoami']);
  expect(session.instance_id).toBe('cli-browser-test');
  expect(session.grant.scopes).toEqual(expect.arrayContaining([
    'project:read', 'requirement:write', 'iam:authorization:read', 'iam:authorization:write',
  ]));
  // The employee has project access but no permission to view IAM settings.
  const forbidden = spawnSync(process.execPath, [executable, 'iam', 'authorization', 'state'], {
    env: process.env, encoding: 'utf8', timeout: 35_000,
  });
  expect(forbidden.status).toBe(4);
  expect(JSON.parse(forbidden.stdout).error.code).toBe('FORBIDDEN');
  const projects = cli(['project', 'list']);
  expect(projects.items.some((item: {project_id: number}) => item.project_id === fixture.project_id)).toBe(true);
  expect(cli(['project', 'get', '--id', String(fixture.project_id)]).project_id).toBe(fixture.project_id);
  expect(cli(['quotation', 'context', '--project-id', String(fixture.project_id)]).project_id).toBe(fixture.project_id);
  expect(cli(['trial', 'get', '--project-id', String(fixture.project_id)]).project_id).toBe(fixture.project_id);
  await page.goto('/cli/devices');
  await expect(page.getByRole('heading', { name: '我的 CLI 委托' })).toBeVisible();
  await page.getByRole('button', { name: /^撤销 / }).first().click();
  await page.getByRole('button', { name: '确认撤销' }).click();
  await expect(page.getByText('已撤销', { exact: true })).toBeVisible();
  const rejected = spawnSync(process.execPath, [executable, 'project', 'list'], {
    env: process.env, encoding: 'utf8', timeout: 35_000,
  });
  expect(rejected.status).toBe(3);
  expect(JSON.parse(rejected.stdout).ok).toBe(false);
  await page.screenshot({ path: '../../scratch/cli/devices-390.png', fullPage: true });
  const repaired = cli(['auth', 'login', '--no-wait', '--scopes', 'all:read']);
  await page.goto(repaired.verification_uri);
  await expect(page.getByText(repaired.verification_code, { exact: true })).toBeVisible();
  await expect(page.getByText('写入授权可创建、修改或提交业务数据，请逐项核对所选能力。')).toHaveCount(0);
  await expect(page.getByLabel('创建和修改需求、承接需求')).toHaveCount(0);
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
  await page.getByRole('button',{name:'确认撤销'}).click();
  await expect(page.getByRole('button',{name:/^撤销 /}).first()).toBeDisabled();
  const denied = spawnSync(process.execPath,[executable,'operation','result','--command-id','requirement.create','--idempotency-key','browser-create-1'],{env:process.env,encoding:'utf8',timeout:35000});
  expect(denied.status).toBe(3);
  const uploadLogin = cli(['auth', 'login', '--no-wait', '--scopes', 'file:write']);
  await page.goto(uploadLogin.verification_uri);
  await expect(page.getByLabel('上传项目受控文件')).toBeChecked();
  await page.getByLabel('我已核对终端中的确认码一致').check();
  await page.getByRole('button', { name: '允许授权' }).click();
  await expect(page.getByText('已授权，请返回终端继续。')).toBeVisible();
  cli(['auth', 'wait', '--request-id', uploadLogin.request_id]);
  const uploaded: number[] = [];
  for (const [key, name] of [['success', '验收截图.png'], ['failure', 'delete-failure.png'], ['bound', 'bound.png']]) {
    const file = resolve(fixture.upload_path, '..', name);
    if (file !== fixture.upload_path) copyFileSync(fixture.upload_path, file);
    const receipt = cli(['file', 'upload', '--project-id', String(fixture.project_id), '--purpose', 'EVIDENCE',
      '--file', file, '--idempotency-key', `browser-file-${key}`]);
    uploaded.push(receipt.file_id);
  }
  writeFileSync(fixture.prepare_marker, 'prepare');
  await expect.poll(() => existsSync(fixture.ready_marker)).toBe(true);
  // A revoked upload grant still allows current employee Session cleanup.
  cli(['auth', 'logout']);
  await page.goto('/account');
  await page.getByRole('link', { name: '清理我的 CLI 文件' }).click();
  await expect(page.getByRole('heading', { name: '我的 CLI 文件清理' })).toBeVisible();
  await expect(page.getByText('验收截图.png', { exact: true })).toBeVisible();
  await expect(page.getByText('bound.png', { exact: true })).toHaveCount(0);
  const csrf = (await context.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!.value;
  const confirmPath = (id: number) => `/api/v1/integrations/cli-files/${id}/confirm`;
  const bearer = await page.request.post(confirmPath(uploaded[0]), { headers: { Authorization: 'Bearer synthetic', 'X-CSRFToken': csrf } });
  expect(bearer.status()).toBe(403);
  const noCsrf = await page.request.post(confirmPath(uploaded[0]));
  expect(noCsrf.status()).toBe(403);
  const other = await context.browser()!.newContext({ baseURL: process.env.MMOS_CLI_E2E_ORIGIN });
  await other.addCookies([{ name: 'erp_sessionid', value: fixture.other_session, domain: '127.0.0.1', path: '/' }]);
  await other.request.get('/api/v1/iam/session');
  const otherCsrf = (await other.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!.value;
  expect((await other.request.get('/api/v1/integrations/cli-files')).status()).toBe(200);
  expect((await (await other.request.get('/api/v1/integrations/cli-files')).json()).items).toEqual([]);
  expect((await other.request.post(confirmPath(uploaded[0]), { headers: { 'X-CSRFToken': otherCsrf } })).status()).toBe(404);
  await other.close();
  expect((await page.request.post(confirmPath(uploaded[2]), { headers: { 'X-CSRFToken': csrf } })).status()).toBe(409);
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `../../scratch/cli/files-${width}.png`, fullPage: true, animations: 'disabled' });
  }
  await page.getByRole('button', { name: '清理 验收截图.png' }).click();
  await expect(page.getByRole('dialog')).toContainText('验收截图.png');
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: '确认删除' }).scrollIntoViewIfNeeded();
  await page.getByRole('dialog').screenshot({ path: '../../scratch/cli/files-confirm-390.png', animations: 'disabled' });
  await page.getByRole('button', { name: '确认删除' }).click();
  await expect(page.getByText('已请求删除', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: /^刷\s*新$/ }).click();
  await expect(page.getByText('已删除', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '清理 delete-failure.png' }).click();
  await page.getByRole('button', { name: '确认删除' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button', { name: /^刷\s*新$/ }).click();
  await expect(page.getByText('删除失败', { exact: true })).toBeVisible();
  await expect(page.getByText('STORAGE_DELETE_FAILED', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /^刷\s*新$/ })).toBeEnabled();
  await page.screenshot({ path: '../../scratch/cli/files-results-390.png', fullPage: true, animations: 'disabled' });
});

// Uses the same Pytest-owned database and real Session/CLI transport as the pairing flow.
test('sensitive plan Session confirmation, stale rejection and lost response recovery', async ({ page, context }) => {
  const fixture = JSON.parse(readFileSync(process.env.MMOS_CLI_E2E_FIXTURES!, 'utf8'));
  await context.addCookies(fixture.storage.cookies);
  const login = cli(['auth', 'login', '--no-wait', '--scopes', 'requirement:read,requirement:write,requirement:unpublish']);
  await page.goto(login.verification_uri);
  await expect(page.getByLabel('下架需求', { exact: true })).toBeChecked();
  await page.getByLabel('我已核对终端中的确认码一致').check();
  await page.getByRole('button', { name: '允许授权' }).click();
  await expect(page.getByText('已授权，请返回终端继续。')).toBeVisible();
  cli(['auth', 'wait', '--request-id', login.request_id]);
  function operation(args: string[], status: number) {
    const response = spawnSync(process.execPath, [executable, ...args], { env: process.env, encoding: 'utf8', timeout: 35000 });
    expect(response.status, response.stderr + response.stdout).toBe(status);
    return JSON.parse(response.stdout);
  }
  function planFor(id: number) {
    const row = cli(['requirement', 'get', '--id', String(id)]);
    const path = resolve('../../scratch/cli/sensitive-中文.json');
    writeFileSync(path, JSON.stringify({ id, version: row.version, reason: '<img src=x onerror=alert(1)>' }));
    return operation(['operation', 'plan', '--command-id', 'requirement.unpublish', '--data', `@${path}`], 10).data;
  }
  const id = fixture.plan_requirement_ids[0];
  const plan = planFor(id);
  const confirmPath = `/api/v1/assistant/plans/${plan.id}/confirmation`;
  await page.goto(plan.confirmation_url + '?impact=FAKE-URL-IMPACT');
  await expect(page.getByRole('heading', { name: 'CLI 计划确认' })).toBeVisible();
  await expect(page.getByText('Session 确认；不证明真人在场')).toBeVisible();
  await expect(page.getByText('<img src=x onerror=alert(1)>', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('FAKE-URL-IMPACT')).toHaveCount(0);
  expect(await page.locator('main img[src="x"]').count()).toBe(0);
  const csrf = (await context.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!.value;
  const bearer = await page.request.post(confirmPath, { headers: { Authorization: 'Bearer synthetic', 'X-CSRFToken': csrf }, data: {} });
  expect([400, 403]).toContain(bearer.status());
  expect((await page.request.post(confirmPath, { data: {} })).status()).toBe(403);
  const other = await context.browser()!.newContext({ baseURL: process.env.MMOS_CLI_E2E_ORIGIN });
  await other.addCookies([{ name: 'erp_sessionid', value: fixture.other_session, domain: '127.0.0.1', path: '/' }]);
  await other.request.get('/api/v1/iam/session');
  expect((await other.request.get(confirmPath)).status()).toBe(404);
  const otherCsrf = (await other.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!.value;
  expect((await other.request.post(confirmPath, { data: {}, headers: { 'X-CSRFToken': otherCsrf } })).status()).toBe(404);
  await other.close();
  expect(cli(['operation', 'get', '--id', plan.id]).status).toBe('PENDING');
  await expect(page.getByRole('button', { name: '确认此计划' })).toBeDisabled();
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `../../scratch/cli/plan-${width}.png`, fullPage: true, animations: 'disabled' });
  }
  await page.getByLabel('我已核对以上对象、动作和实际影响').check();
  await page.getByRole('button', { name: '确认此计划' }).click();
  await expect(page.getByText('已确认，请返回 CLI 使用原计划和幂等键执行。')).toBeVisible();
  expect(cli(['operation', 'get', '--id', plan.id]).status).toBe('CONFIRMED');
  expect(cli(['requirement', 'get', '--id', String(id)]).status).toBe('AVAILABLE');
  writeFileSync(fixture.loss_marker, 'truncate-after-commit');
  const key = 'browser-sensitive-original-key';
  const unknown = operation(['operation', 'execute', '--id', plan.id, '--idempotency-key', key], 6);
  expect(unknown.error.code).toBe('EXECUTION_OUTCOME_UNKNOWN');
  expect(JSON.stringify(unknown)).toContain(key);
  const receipt = cli(['operation', 'result', '--command-id', 'requirement.unpublish', '--idempotency-key', key]);
  expect(receipt.status).toBe('SUCCEEDED');
  expect(cli(['requirement', 'get', '--id', String(id)]).status).toBe('OFFLINE');
  const staleId = fixture.plan_requirement_ids[1];
  const stale = planFor(staleId);
  await page.goto(stale.confirmation_url);
  await page.getByLabel('我已核对以上对象、动作和实际影响').check();
  await page.getByRole('button', { name: '确认此计划' }).click();
  await expect(page.getByText('已确认，请返回 CLI 使用原计划和幂等键执行。')).toBeVisible();
  const row = cli(['requirement', 'get', '--id', String(staleId)]);
  const updatePath = resolve('../../scratch/cli/stale-update.json');
  writeFileSync(updatePath, JSON.stringify({ id: staleId, version: row.version, business_tags: 'changed after confirmation' }));
  cli(['requirement', 'update', '--data', `@${updatePath}`, '--idempotency-key', 'browser-plan-stale-change']);
  expect(operation(['operation', 'execute', '--id', stale.id, '--idempotency-key', 'browser-plan-stale-execute'], 5).error.code).toBe('PLAN_STALE');
  await page.goto(stale.confirmation_url);
  await expect(page.getByText('业务数据已变化，请返回 CLI 重新生成计划')).toBeVisible();
  await expect(page.getByRole('button', { name: '确认此计划' })).toHaveCount(0);
});


test('finance CLI plan, GET, Session confirmation, execute and result', async ({ page, context }) => {
  const fixture = JSON.parse(readFileSync(process.env.MMOS_CLI_E2E_FIXTURES!, 'utf8'));
  await context.addCookies(fixture.storage.cookies);
  const command = 'settlement.income.create';
  const login = cli(['auth', 'login', '--no-wait', '--scopes', command.replaceAll('.', ':')]);
  await page.goto(login.verification_uri);
  await page.getByLabel('我已核对终端中的确认码一致').check();
  await page.getByRole('button', { name: '允许授权' }).click();
  await expect(page.getByText('已授权，请返回终端继续。')).toBeVisible();
  cli(['auth', 'wait', '--request-id', login.request_id]);
  const input = resolve('../../scratch/cli/finance-plan.json');
  writeFileSync(input, JSON.stringify({ business_date: fixture.finance_date, payer: '客户', summary: '到账',
    bank_account_id: fixture.finance_bank_account_id,
    income: '1.00', allocations: [{ receivable_id: fixture.finance_receivable_id, amount: '1.00' }] }));
  const planned = spawnSync(process.execPath, [executable, 'operation', 'plan', '--command-id', command, '--data', `@${input}`],
    { env: process.env, encoding: 'utf8', timeout: 35000 });
  expect(planned.status, planned.stdout + planned.stderr).toBe(10);
  const plan = JSON.parse(planned.stdout).data;
  expect(cli(['operation', 'get', '--id', plan.id]).bindings).toEqual(plan.bindings);
  await page.goto(plan.confirmation_url);
  await expect(page.getByRole('heading', { name: 'CLI 计划确认' })).toBeVisible();
  await page.getByLabel('我已核对以上对象、动作和实际影响').check();
  await page.getByRole('button', { name: '确认此计划' }).click();
  await expect(page.getByText('已确认，请返回 CLI 使用原计划和幂等键执行。')).toBeVisible();
  const key = 'browser-finance';
  const result = cli(['operation', 'execute', '--id', plan.id, '--idempotency-key', key]);
  expect(result.income).toBe('1.00');
  expect(cli(['operation', 'get', '--id', plan.id]).status).toBe('CONSUMED');
  expect(cli(['operation', 'execute', '--id', plan.id, '--idempotency-key', key])).toEqual(result);
  const receipt = cli(['operation', 'result', '--command-id', command, '--idempotency-key', key]);
  expect(receipt.status).toBe('SUCCEEDED');
  expect(receipt.result).toEqual(result);
});
