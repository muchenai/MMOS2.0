import { readFileSync } from 'node:fs';
import { expect, test, type BrowserContext } from '@playwright/test';

type Kind = 'PROBATION_CONVERSION' | 'POSITION_TRANSFER' | 'RESIGNATION';
type Cookies = Parameters<BrowserContext['addCookies']>[0];
type Fixture = { cookies: Cookies; scopedCookies: Cookies; deniedCookies: Cookies; resignationCookies: Cookies; configId: number; personIds: Record<Kind, number>; departmentId: number; positionId: number; expiry: string };
const fixture = JSON.parse(readFileSync(process.env.HR_E2E_FIXTURES!, 'utf8')) as Fixture;
const phase = process.env.HR_EXECUTION_E2E_PHASE;
const base = '/api/v1/integrations/feishu/approval-execution';
const configPath = `${base}/configurations/${fixture.configId}`;
const approvalPath = (kind: Kind) => `/api/v1/integrations/feishu/approvals/HR-EXEC-${kind}`;

async function csrf(context: BrowserContext) {
  const token = (await context.cookies()).find(cookie => cookie.name === 'erp_csrftoken')?.value;
  expect(token).toBeTruthy();
  return { 'X-CSRFToken': token! };
}

test('configure explicit transfer mappings, preflight, activation and immutable pause/resume cutoff over real HTTP', async ({ page, context }) => {
  test.skip(phase !== 'configure', 'Configuration phase');
  await context.addCookies(fixture.cookies);
  await page.goto('/directory-sync');
  const settings = page.getByRole('button', { name: '配置', exact: true });
  await expect(settings.or(page.getByRole('heading', { name: '人事审批自动生效' }))).toBeVisible();
  if (await settings.isVisible()) {
    await settings.click();
    await page.getByRole('tab', { name: '人事审批自动生效', exact: true }).click();
  }
  await expect(page.getByText('尚未启用，由服务器在首次开启时确定', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '开启自动生效', exact: true })).toBeDisabled();
  const blocked = page.waitForResponse(response => new URL(response.url()).pathname === `${configPath}/preflight`);
  await page.getByRole('button', { name: '运行预检', exact: true }).click();
  expect((await blocked).status()).toBe(200);
  expect((await (await blocked).json()).can_enable).toBe(false);
  await expect(page.getByRole('row').filter({ hasText: '调岗部门映射' })).toContainText('阻止开启');
  await expect(page.getByRole('row').filter({ hasText: '调岗职位映射' })).toContainText('阻止开启');

  for (const [kind, option, target] of [
    ['departments', '验收部门选项', '验收调岗目标部门'],
    ['positions', '验收职位选项', '验收调岗目标职位'],
  ] as const) {
    if (kind === 'positions') {
      await page.getByRole('combobox', { name: '审批目标映射类型' }).click();
      await page.getByText('职位映射', { exact: true }).click();
    }
    await page.getByRole('button', { name: '新建明确映射', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '明确映射到主库目标' });
    await dialog.getByLabel('审批选项原文', { exact: true }).fill(option);
    await dialog.getByRole('combobox', { name: '本公司主库目标' }).click();
    await dialog.getByRole('combobox', { name: '本公司主库目标' }).fill(target);
    await page.getByText(target, { exact: true }).click();
    const saved = page.waitForResponse(response => response.request().method() === 'PUT' && new URL(response.url()).pathname.endsWith(`/approval-mappings/${kind}`));
    await dialog.getByRole('button', { name: '保存明确映射', exact: true }).click();
    expect((await saved).status()).toBe(200);
    await expect(dialog).toHaveCount(0);
  }
  await page.getByLabel('授权有效期（北京时间）', { exact: true }).fill(fixture.expiry);
  const draft = page.waitForResponse(response => response.request().method() === 'PUT' && new URL(response.url()).pathname === configPath);
  await page.getByRole('button', { name: '保存配置', exact: true }).click();
  const draftData = await (await draft).json();
  expect(draftData.enabled).toBe(false);
  expect(draftData.started_at).toBeNull();
  await expect(page.getByRole('button', { name: '开启自动生效', exact: true })).toBeDisabled();
  const preflight = page.waitForResponse(response => new URL(response.url()).pathname === `${configPath}/preflight`);
  await page.getByRole('button', { name: '运行预检', exact: true }).click();
  expect((await (await preflight).json()).can_enable).toBe(true);
  const before = Date.now();
  await page.getByRole('button', { name: '开启自动生效', exact: true }).click();
  await expect(page.getByRole('dialog', { name: '开启人事审批自动生效' })).toBeVisible();
  const enabled = page.waitForResponse(response => response.request().method() === 'PUT' && new URL(response.url()).pathname === configPath);
  await page.getByRole('button', { name: '确认开启', exact: true }).click();
  const first = await (await enabled).json();
  expect(first.enabled).toBe(true);
  expect(Date.parse(first.started_at)).toBeGreaterThanOrEqual(before - 1000);
  expect(Date.parse(first.started_at)).toBeLessThanOrEqual(Date.now() + 1000);
  await expect(page.getByText('自动生效已开启', { exact: true })).toBeVisible();
  const headers = await csrf(context);
  expect((await context.request.put(configPath, { headers, data: { version: first.version, enabled: true, enabled_types: first.enabled_types, valid_until: first.valid_until, started_at: '2000-01-01T00:00:00Z', idempotency_key: 'browser-forbidden-cutoff' } })).status()).toBe(422);
  expect((await context.request.put(configPath, { headers, data: { version: 0, enabled: true, enabled_types: first.enabled_types, valid_until: first.valid_until, idempotency_key: 'browser-stale-config' } })).status()).toBe(409);
  await page.getByRole('button', { name: '暂停自动生效', exact: true }).click();
  const paused = page.waitForResponse(response => response.request().method() === 'PUT' && new URL(response.url()).pathname === configPath);
  await page.getByRole('button', { name: '确认暂停', exact: true }).click();
  expect((await (await paused).json()).started_at).toBe(first.started_at);
  await page.getByRole('button', { name: '运行预检', exact: true }).click();
  await expect(page.getByRole('button', { name: '开启自动生效', exact: true })).toBeEnabled();
  await page.getByRole('button', { name: '开启自动生效', exact: true }).click();
  const resumed = page.waitForResponse(response => response.request().method() === 'PUT' && new URL(response.url()).pathname === configPath);
  await page.getByRole('button', { name: '确认开启', exact: true }).click();
  expect((await (await resumed).json()).started_at).toBe(first.started_at);
  await expect(page.getByText('自动生效已开启', { exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: '验收部门选项', exact: true })).toBeVisible();
  await expect(page.locator('.ant-skeleton')).toHaveCount(0);
  await page.screenshot({ path: '../../scratch/hr-approval-execution/settings-desktop.png', fullPage: true });
});

test('new confirmed conversion and transfer affect personnel while resignation waits and old observation remains read only', async ({ page, context, browser }) => {
  test.skip(phase !== 'waiting', 'Worker staged the three accepted new approvals');
  await context.addCookies(fixture.cookies);
  await page.goto(`/people/${fixture.personIds.PROBATION_CONVERSION}`);
  await expect(page.getByRole('heading', { name: '人员详情', exact: true })).toBeVisible();
  await expect(page.getByText('已转正', { exact: true }).first()).toBeVisible();
  const person = await (await context.request.get(`/api/v1/hr/people/${fixture.personIds.PROBATION_CONVERSION}`)).json();
  expect(person.probation_status).toBe('REGULAR');
  expect(person.conversion_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  await expect(page.getByRole('cell', { name: 'HR-EXEC-OLD', exact: true })).toBeVisible();
  await expect(page.locator('.ant-skeleton')).toHaveCount(0);
  await page.screenshot({ path: '../../scratch/hr-approval-execution/person-desktop.png', fullPage: true });
  for (const [kind, status] of [['PROBATION_CONVERSION', 'APPLIED'], ['POSITION_TRANSFER', 'APPLIED'], ['RESIGNATION', 'WAITING']] as const) {
    const response = await context.request.get(approvalPath(kind));
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(data.erp_status).toBe(status);
    expect(data.feishu_status).toBe('APPROVED');
    expect(data.person_id).toBe(fixture.personIds[kind]);
    expect(data.execution_job_id).toBeGreaterThan(0);
    expect(data.execution_started_at).toBeTruthy();
    expect(data.personnel_change_ids).toHaveLength(1);
    expect(await response.text()).not.toContain('PRIVATE-SYNTHETIC-HR-BODY');
    await page.goto(`/hr-approvals/HR-EXEC-${kind}`);
    await expect(page.getByRole('heading', { name: '人事审批详情', exact: true })).toBeVisible();
    await expect(page.getByRole('row').filter({ hasText: 'ERP同步状态' })).toContainText(status === 'WAITING' ? '待生效' : '已生效');
    await expect(page.getByRole('button', { name: `异动 #${data.personnel_change_ids[0]}`, exact: true })).toBeVisible();
    if (kind === 'POSITION_TRANSFER') {
      await expect(page.getByText('验收调岗目标部门', { exact: true }).first()).toBeVisible();
      await expect(page.getByRole('heading', { name: '执行前后内容', exact: true })).toBeVisible();
      const target = await (await context.request.get(`/api/v1/hr/people/${fixture.personIds[kind]}`)).json();
      expect(target.organization_id).toBe(fixture.departmentId);
      expect(target.position_id).toBe(fixture.positionId);
      await page.screenshot({ path: '../../scratch/hr-approval-execution/transfer-desktop.png', fullPage: true });
    }
  }
  const waitingPerson = await (await context.request.get(`/api/v1/hr/people/${fixture.personIds.RESIGNATION}`)).json();
  expect(waitingPerson.employment_status).toBe('EMPLOYED');
  const old = await context.request.get('/api/v1/integrations/feishu/approvals/HR-EXEC-OLD');
  expect(old.status()).toBe(200);
  expect((await old.json()).erp_status).toBe('OBSERVED');
  expect((await old.json()).execution_job_id).toBeNull();
  expect((await old.json()).personnel_change_ids).toEqual([]);
  await page.goto('/hr-approvals/HR-EXEC-OLD');
  await expect(page.getByText('仅观察未产生人事业务变更。', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '重新核验', exact: true })).toHaveCount(0);
  await page.goto('/directory-sync');
  const settings = page.getByRole('button', { name: '配置', exact: true });
  await expect(settings.or(page.getByRole('heading', { name: '人事审批自动生效' }))).toBeVisible();
  if (await settings.isVisible()) {
    await settings.click();
    await page.getByRole('tab', { name: '人事审批自动生效', exact: true }).click();
  }
  const jobs = page.getByRole('region', { name: '审批执行任务' });
  for (const kind of ['PROBATION_CONVERSION', 'POSITION_TRANSFER', 'RESIGNATION'] as const) await expect(jobs.getByRole('cell', { name: `HR-EXEC-${kind}`, exact: true })).toBeVisible();
  await expect(jobs.getByRole('cell', { name: 'HR-EXEC-OLD', exact: true })).toHaveCount(0);

  const scoped = await browser.newContext({ baseURL: process.env.HR_E2E_ORIGIN });
  try {
    await scoped.addCookies(fixture.scopedCookies);
    const scopedPage = await scoped.newPage();
    await scopedPage.goto('/people');
    expect((await scoped.request.get(`${base}/configurations`)).status()).toBe(200);
    const scopedJobs = await scoped.request.get(`${configPath}/jobs?offset=0&limit=20`);
    expect(scopedJobs.status()).toBe(200);
    expect((await scopedJobs.json()).total).toBe(0);
    expect((await scoped.request.get(approvalPath('POSITION_TRANSFER'))).status()).toBe(404);
    expect((await scoped.request.get(`/api/v1/hr/people/${fixture.personIds.POSITION_TRANSFER}`)).status()).toBe(404);
    expect((await scoped.request.post(`${base}/instances/HR-EXEC-POSITION_TRANSFER/retry`, { headers: await csrf(scoped), data: { idempotency_key: 'browser-scope-denied' } })).status()).toBe(404);
    await scopedPage.goto('/hr-approvals/HR-EXEC-POSITION_TRANSFER');
    await expect(scopedPage.getByText('当前无权访问或记录不存在，已清除页面资料。', { exact: true })).toBeVisible();
    await expect(scopedPage.getByRole('button', { name: '重新核验', exact: true })).toHaveCount(0);
  } finally { await scoped.close(); }
  const denied = await browser.newContext({ baseURL: process.env.HR_E2E_ORIGIN });
  try {
    await denied.addCookies(fixture.deniedCookies);
    expect((await denied.request.get(`${base}/configurations`)).status()).toBe(403);
    expect((await denied.request.get('/api/v1/integrations/feishu/approvals')).status()).toBe(403);
  } finally { await denied.close(); }
  const resigning = await browser.newContext({ baseURL: process.env.HR_E2E_ORIGIN });
  try {
    await resigning.addCookies(fixture.resignationCookies);
    const session = await resigning.request.get('/api/v1/iam/session');
    expect((await session.json()).authenticated).toBe(true);
  } finally { await resigning.close(); }
});

test('next Shanghai midnight reread applies resignation, retains history and revokes an already issued session', async ({ page, context, browser }) => {
  test.skip(phase !== 'applied', 'Worker ran accepted next-midnight resignation plan');
  await context.addCookies(fixture.cookies);
  await page.goto(`/people/${fixture.personIds.RESIGNATION}`);
  await expect(page.getByRole('heading', { name: '人员详情', exact: true })).toBeVisible();
  const person = await (await context.request.get(`/api/v1/hr/people/${fixture.personIds.RESIGNATION}`)).json();
  expect(person.employment_status).toBe('LEFT');
  expect(person.employee_no).toBe('E2E-RESIGNATION');
  const approval = await (await context.request.get(approvalPath('RESIGNATION'))).json();
  expect(approval.erp_status).toBe('APPLIED');
  expect(approval.applied_at).toBeTruthy();
  expect(approval.personnel_change_ids).toHaveLength(1);
  await page.goto('/hr-approvals/HR-EXEC-RESIGNATION');
  await expect(page.getByRole('row').filter({ hasText: 'ERP同步状态' })).toContainText('已生效');
  await page.getByRole('button', { name: `异动 #${approval.personnel_change_ids[0]}`, exact: true }).click();
  await expect(page.getByRole('heading', { name: '人事异动详情', exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '变更后', exact: true })).toBeVisible();
  await expect(page.locator('.ant-skeleton')).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: '../../scratch/hr-approval-execution/resignation-mobile.png', fullPage: true });
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const resigning = await browser.newContext({ baseURL: process.env.HR_E2E_ORIGIN });
  try {
    await resigning.addCookies(fixture.resignationCookies);
    expect((await (await resigning.request.get('/api/v1/iam/session')).json()).authenticated).toBe(false);
    expect((await resigning.request.get('/api/v1/hr/people')).status()).toBe(401);
  } finally { await resigning.close(); }
  const old = await (await context.request.get('/api/v1/integrations/feishu/approvals/HR-EXEC-OLD')).json();
  expect(old.erp_status).toBe('OBSERVED');
  expect(old.execution_job_id).toBeNull();
  expect(old.personnel_change_ids).toEqual([]);
});
