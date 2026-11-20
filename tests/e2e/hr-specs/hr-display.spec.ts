import { readFileSync } from 'node:fs';
import { expect, test, type BrowserContext } from '@playwright/test';

type Fixture = { cookies: Parameters<BrowserContext['addCookies']>[0]; deniedCookies: Parameters<BrowserContext['addCookies']>[0]; personId: number; hiddenPersonId: number; changeId: number; hiddenChangeId: number; secondPersonId: number; secondChangeId: number };
const fixture = JSON.parse(readFileSync(process.env.HR_E2E_FIXTURES!, 'utf8')) as Fixture;

test('HR pages read real scoped HTTP, preserve observed facts and reject direct out-of-scope reads', async ({ page, context }) => {
  test.skip(process.env.HR_E2E_MODE !== 'GRANULAR', 'Granular scope scenario');
  await context.addCookies(fixture.cookies);
  await page.goto('/people');
  await expect(page.getByRole('heading', { name: '人员主库', exact: true })).toBeVisible();
  for (const name of ['人员主库', '人事审批', '飞书同步中心']) await expect(page.getByRole('menuitem', { name, exact: true })).toBeVisible();
  await expect(page.getByRole('menuitem', { name: '人事异动', exact: true })).toHaveCount(0);
  await expect(page.getByRole('menuitem', { name: '身份关联' })).toHaveCount(0);
  await expect(page.getByText('隐藏姓名', { exact: true })).toHaveCount(0);
  await expect(page.getByText('同部门关联隔离人员', { exact: true })).toBeVisible();
  await page.getByRole('cell', { name: '合成人事验收人员', exact: true }).click();
  await expect(page.getByRole('heading', { name: '合成人事验收人员', exact: true })).toBeVisible();
  await expect(page.getByRole('tab', { name: '任职记录', exact: true })).toBeVisible();
  for (const [tab, path] of [
    ['人事变动', '/api/v1/hr/personnel-changes'],
    ['关联审批', '/api/v1/integrations/feishu/approvals'],
  ] as const) {
    const pending = page.waitForResponse(response => new URL(response.url()).pathname === path);
    await page.getByRole('tab', { name: tab, exact: true }).click();
    const response = await pending;
    const url = new URL(response.url());
    expect(url.pathname).toBe(path);
    expect(url.searchParams.get('person_id')).toBe(String(fixture.personId));
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(data.items.length).toBeGreaterThan(0);
    expect(data.items.every((item: { person_id: number }) => item.person_id === fixture.personId)).toBe(true);
    expect(data.count).toBe(path.endsWith('/approvals') ? 2 : 1);
  }
  await expect(page.getByText('HR-SYNTH-001', { exact: true })).toBeVisible();
  await expect(page.getByText('HR-SYNTH-002', { exact: true })).toBeVisible();
  await expect(page.getByText('HR-SAME-DEPT-APPROVAL', { exact: true })).toHaveCount(0);
  await expect(page.getByText('同部门关联隔离人员', { exact: true })).toHaveCount(0);
  await page.screenshot({ path: '../../scratch/hr-display/person-desktop.png', fullPage: true });
  await page.getByRole('button', { name: '返回人员主库', exact: true }).click();
  const row = page.locator('tr.mmos-clickable-row').filter({ hasText: '合成人事验收人员' });
  await row.focus(); await row.press('Enter');
  await expect(page.getByRole('heading', { name: '合成人事验收人员', exact: true })).toBeVisible();

  await page.goto('/hr-approvals/onboarding');
  await expect(page.getByText('入职办理请使用入职清单', { exact: true })).toBeVisible();
  await page.goto('/hr-approvals');
  await expect(page.getByRole('heading', { name: '人事审批', exact: true })).toBeVisible();
  await expect(page.getByText('审批记录待接入', { exact: true })).toHaveCount(4);
  await expect(page.getByText('接入暂缓', { exact: true })).toHaveCount(1);
  await page.getByRole('menuitem', { name: '人事审批', exact: true }).click();
  for (const name of ['外出申请', '主库个人信息变更申请/提交', '出差申请', '薪资变动审批', '岗位变动申请', '转正申请', '居家办公申请', '离职申请']) {
    await expect(page.getByRole('menuitem', { name, exact: true })).toBeVisible();
  }
  await expect(page.getByRole('tab')).toHaveCount(0);
  await page.getByRole('menuitem', { name: '转正申请', exact: true }).click();
  await expect(page).toHaveURL(/\/hr-approvals\/types\/PROBATION_CONVERSION$/);
  await expect(page.getByLabel('仅观察数量')).toContainText('0');
  await page.getByRole('menuitem', { name: '岗位变动申请', exact: true }).click();
  await expect(page).toHaveURL(/\/hr-approvals\/types\/POSITION_TRANSFER$/);
  await expect(page.getByLabel('仅观察数量')).toContainText('0');
  await page.goBack();
  await expect(page.getByRole('heading', { name: '转正申请', exact: true })).toBeVisible();
  await page.goForward();
  await expect(page.getByRole('heading', { name: '岗位变动申请', exact: true })).toBeVisible();
  await page.getByRole('menuitem', { name: '离职申请', exact: true }).click();
  await expect(page).toHaveURL(/\/hr-approvals\/types\/RESIGNATION$/);
  await page.reload();
  await expect(page.getByRole('heading', { name: '离职申请', exact: true })).toBeVisible();
  await expect(page.getByRole('menuitem', { name: '离职申请', exact: true })).toHaveClass(/ant-menu-item-selected/);
  await expect(page.getByLabel('仅观察数量')).toContainText('3');
  await expect(page.getByLabel('待审批数量')).toContainText('2');
  await expect(page.getByRole('cell', { name: 'HR-SAME-DEPT-APPROVAL', exact: true })).toBeVisible();
  await expect(page.getByText('HR-HIDDEN', { exact: true })).toHaveCount(0);
  const fromDate = page.getByLabel('接收日期起', { exact: true });
  await fromDate.fill('2000-01-01');
  const dateFiltered = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/v1/integrations/feishu/approvals' && url.searchParams.get('received_from') === '2000-01-01';
  });
  await fromDate.press('Enter');
  expect((await dateFiltered).status()).toBe(200);
  const dateCleared = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/v1/integrations/feishu/approvals' && !url.searchParams.has('received_from');
  });
  await page.locator('label').filter({ has: fromDate }).getByRole('button', { name: /清除|Clear/ }).click();
  expect((await dateCleared).status()).toBe(200);
  await expect(page.getByRole('cell', { name: 'HR-SYNTH-001', exact: true })).toBeVisible();
  await page.screenshot({ path: '../../scratch/hr-display/approvals-desktop.png', fullPage: true });
  await page.getByRole('cell', { name: 'HR-SYNTH-001', exact: true }).click();
  await expect(page.getByRole('heading', { name: '人事审批详情', exact: true })).toBeVisible();
  await expect(page.getByText('仅观察未产生人事业务变更。', { exact: true })).toBeVisible();
  await expect(page.getByText('暂无可见人事异动', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: '事件时间线', exact: true })).toBeVisible();
  await expect(page.getByText('PRIVATE-HR-BODY')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /批准|拒绝|强制|释放|生效/ })).toHaveCount(0);
  await page.screenshot({ path: '../../scratch/hr-display/approval-desktop.png', fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByText('仅观察未产生人事业务变更。', { exact: true })).toBeVisible();
  await page.screenshot({ path: '../../scratch/hr-display/approval-mobile.png', fullPage: true });
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole('button', { name: '返回审批列表', exact: true }).click();
  await expect(page).toHaveURL(/\/hr-approvals\/types\/RESIGNATION$/);
  await expect(page.getByRole('heading', { name: '离职申请', exact: true })).toBeVisible();
  await page.goto('/personnel-changes');
  await expect(page.getByText('对象不存在或当前账号无权访问', { exact: true })).toBeVisible();
  await page.goto(`/people/${fixture.personId}`);
  await page.getByRole('tab', { name: '人事变动', exact: true }).click();
  await page.locator('tr.mmos-clickable-row').filter({ hasText: '合成人事验收人员' }).click();
  await expect(page.getByRole('heading', { name: '人事异动详情', exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '变更前', exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '变更后', exact: true })).toBeVisible();
  expect(await page.getByRole('rowheader', { name: '实际执行时间', exact: true }).evaluate(element => element.getBoundingClientRect().width)).toBeGreaterThanOrEqual(132);
  await expect(page.getByText('合成当前部门', { exact: true })).toBeVisible();
  await expect(page.getByText('历史未采集', { exact: true }).first()).toBeVisible();
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: '../../scratch/hr-display/change-mobile.png', fullPage: true });
  await page.goto(`/people/${fixture.personId}`);
  await page.getByRole('tab', { name: '关联审批', exact: true }).click();
  await expect(page.getByText('HR-SYNTH-001', { exact: true })).toBeVisible();
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: '../../scratch/hr-display/person-mobile.png', fullPage: true });
  await page.goto('/directory-sync');
  for (const name of ['目录导入', '账号开通', '映射与配置']) await expect(page.getByRole('tab', { name, exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '生成目录预览' })).toHaveCount(0);
  await page.getByRole('tab', { name: '账号开通', exact: true }).click();
  await expect(page.getByText('当前账号没有独立账号开通权限。', { exact: true })).toBeVisible();

  const base = '/api/v1';
  for (const path of [`/hr/people/${fixture.hiddenPersonId}`, `/hr/personnel-changes/${fixture.hiddenChangeId}`, '/integrations/feishu/approvals/synthetic-hidden']) expect((await context.request.get(base + path)).status()).toBe(404);
  const detail = await context.request.get(base + '/integrations/feishu/approvals/synthetic-instance');
  expect(detail.status()).toBe(200);
  expect(await detail.text()).not.toContain('PRIVATE-HR-BODY');
  expect((await detail.json()).personnel_change_ids).toEqual([]);
  expect((await context.request.get(`${base}/hr/people/${fixture.secondPersonId}`)).status()).toBe(200);
  expect((await context.request.get(`${base}/hr/personnel-changes/${fixture.secondChangeId}`)).status()).toBe(200);
  await context.clearCookies(); await context.addCookies(fixture.deniedCookies);
  for (const path of ['/hr/people', '/hr/personnel-changes', '/integrations/feishu/approvals']) expect((await context.request.get(base + path)).status()).toBe(403);
});

test('real legacy capabilities retain maintenance and deny the granular detail without fetching it', async ({ page, context }) => {
  test.skip(process.env.HR_E2E_MODE !== 'LEGACY', 'Legacy maintenance scenario');
  await context.addCookies(fixture.cookies);
  const capabilities = await context.request.get('/api/v1/annotation-projects/capabilities');
  expect(capabilities.status()).toBe(200);
  const caps = await capabilities.json();
  expect(caps.permissions_mode).toBe('LEGACY');
  expect(caps.operations['hr.view_people']).toBe(true);
  expect((await context.request.get('/api/v1/hr/people')).status()).toBe(200);
  expect((await context.request.get(`/api/v1/hr/people/${fixture.personId}`)).status()).toBe(403);
  const detailRequests: string[] = [];
  page.on('request', request => {
    if (new URL(request.url()).pathname === `/api/v1/hr/people/${fixture.personId}`) detailRequests.push(request.url());
  });
  await page.goto('/people');
  const row = page.getByRole('row').filter({ has: page.getByRole('cell', { name: '合成人事验收人员', exact: true }) });
  await expect(row).toBeVisible();
  await expect(row).not.toHaveAttribute('tabindex');
  await expect(row).not.toHaveClass(/mmos-clickable-row/);
  for (const name of ['编辑人员', '启停人员', '任职管理']) await expect(row.getByRole('button', { name, exact: true })).toBeVisible();
  await row.getByRole('cell', { name: '合成人事验收人员', exact: true }).click();
  await expect(page).toHaveURL(/\/people$/);
  await page.goto(`/people/${fixture.personId}`);
  await expect(page.getByText('对象不存在或当前账号无权访问', { exact: true })).toBeVisible();
  expect(detailRequests).toEqual([]);
});
