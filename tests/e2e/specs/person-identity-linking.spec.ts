import { test, expect, type Page, type Route } from '@playwright/test';

const root = '/api/v1/integrations/feishu/person-links';
const name = '合成人员 · 企业运营部跨应用身份核验及长姓名自动换行验收样例';
const capabilities = { permissions_mode: 'GRANULAR', operations: { 'hr.view_people': true, 'hr.edit_person': true, 'integration.view_sync': true, 'integration.preview_sync': true, 'integration.manage_mapping': true } };
const state = { state: 'UNLINKED', verified_at: null, reason: '尚未关联', technical: null };
function person(id = 12, employeeNo: string | null = `SYNTH-${id}`) {
  const directory = { person_id: id, name: `${name} ${id}`, employee_no: employeeNo, person_type: 'INTERNAL', status: 'ACTIVE', employment_status: 'EMPLOYED', organization_id: null, position_id: null, manager_id: null, position_name: null, current_company: { id: 1, name: '合成测试公司', code: 'SYNTH' }, current_department: null, current_position: null, assignment_version: 0, assignment_status: 'NO_CURRENT_ASSIGNMENT', assignment_issue: null };
  return { person: directory, person_id: id, name: directory.name, employee_no: employeeNo, company_id: 1, links: { login: state, hr: { ...state, state: 'LINKED', reason: '', verified_at: '2026-10-19T01:00:00Z' } }, login_access: 'NOT_PROVISIONED', can_preview: true, can_confirm: true };
}
const candidate = { name: '飞书合成候选人 · 长姓名跨列换行验证', employee_no: 'SYNTH-12', technical: { app_id: 'synthetic-app', tenant_key: 'synthetic-tenant', open_id: 'ou_synthetic_identity', user_id: 'user-synthetic', union_id: null } as { app_id: string; tenant_key: string; open_id: string; user_id: string; union_id: string | null } | null, department_labels: ['合成运营部门'], status: 'ACTIVE' };
const readyBatch = { id: 42, count: 4, company_id: 1, profiles: ['login'], status: 'READY', version: 3, expires_at: '2099-10-19T10:00:00Z', error_code: '', selected_item_ids: [] as number[] };
function item(id = 12, classification = 'READY') {
  const code = classification === 'BLOCKED' ? 'MISSING_EMPLOYEE_NO' : '';
  return { id: id + 49, person_id: id, classification, error_code: code, execution_status: 'PENDING', checked_at: null, display_refresh_status: 'NOT_REQUESTED', profiles: { login: { classification, error_code: code, candidate: classification === 'BLOCKED' ? null : { ...candidate, employee_no: `SYNTH-${id}` }, checked_at: null, retryable: false } } };
}
type Harness = Awaited<ReturnType<typeof intercept>>;
async function intercept(page: Page) {
  const control = {
    people: [person(), person(13, null), person(14), person(15)],
    batch: { ...readyBatch },
    items: [item(), item(13, 'BLOCKED'), item(14, 'UNCHANGED'), item(15)],
    preview: undefined as undefined | ((route: Route) => Promise<void>),
    confirm: undefined as undefined | ((route: Route) => Promise<void>),
    unexpected: [] as string[],
    submitted: [] as unknown[],
  };
  page.on('pageerror', error => control.unexpected.push(error.message));
  // All runtime HTTP is fulfilled here; source module paths such as shared/api
  // continue to Vite. Unknown runtime API requests fail rather than reaching proxy.
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    if (!url.pathname.startsWith('/api/')) return route.continue();
    const path = url.pathname;
    let data: unknown;
    if (path.endsWith('/iam/session')) data = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: '合成测试管理员', employee_no: 'SYNTH-HR', permissions: [] } };
    else if (path.endsWith('/capabilities')) data = capabilities;
    else if (path === '/api/v1/approvals/todos/count') data = { count: 0 };
    else if (route.request().method() === 'GET' && path === '/api/v1/annotation-projects/notifications/unread-count') data = { unread_count: 0 };
    else if (path === root + '/people') data = { items: control.people, count: control.people.length };
    else if (path.match(/\/person-links\/people\/\d+$/)) data = control.people.find(p => p.person_id === Number(path.split('/').at(-1)));
    else if (path.endsWith('/history')) data = { count: 0, items: [] };
    else if (path === root + '/previews') {
      if (control.preview) return control.preview(route);
      const ids = route.request().postDataJSON().person_ids as number[];
      control.items = control.items.filter(row => ids.includes(row.person_id));
      control.batch = { ...control.batch, count: control.items.length };
      data = control.batch;
    } else if (path.endsWith('/confirm')) {
      control.submitted.push(route.request().postDataJSON());
      if (control.confirm) return control.confirm(route);
      data = control.batch;
    } else if (path.endsWith('/items')) data = { count: control.items.length, items: control.items };
    else if (path.startsWith(root + '/previews/')) data = control.batch;
    else if (path.match(/\/hr\/people\/\d+$/)) data = { ...control.people[0].person, employment_type: '', job_level: '', hire_date: null, created_at: '2026-10-19T00:00:00Z' };
    else if (path === '/api/v1/hr/people') data = { items: control.people.map(p => p.person), count: control.people.length };
    else if (path === '/api/v1/organizations' || path === '/api/v1/positions') data = { items: [], count: 0 };
    else {
      control.unexpected.push(`${route.request().method()} ${path}`);
      return route.fulfill({ status: 599, json: { detail: 'Unmatched synthetic API' } });
    }
    return route.fulfill({ json: data });
  });
  return control;
}
async function openIdentityTab(page: Page) {
  await page.goto('/people/12');
  await page.getByRole('tab', { name: '来源与身份', exact: true }).click();
  const source = page.getByRole('tabpanel', { name: '来源与身份', exact: true });
  await source.getByRole('tab', { name: '身份与登录', exact: true }).click();
  const identity = source.getByRole('region', { name: '飞书身份关联' });
  await expect(identity.getByText('人事审批身份', { exact: true })).toBeVisible();
}
async function openSingle(page: Page) {
  await openIdentityTab(page);
  await page.getByRole('button', { name: '核验关联', exact: true }).click();
  await expect(page.getByRole('dialog').getByText('仅关联身份，不开通登录')).toBeVisible();
}
async function generate(page: Page) {
  await page.getByRole('dialog').getByRole('button', { name: '生成预检' }).click();
  await expect(page.getByRole('dialog').getByRole('checkbox', { name: '选择人员 12', exact: true })).toBeVisible();
}
async function openBulk(page: Page) {
  await page.goto('/people?identity_links=1');
  for (const id of [12, 13, 14, 15]) await page.getByRole('checkbox', { name: `选择人员 ${id}`, exact: true }).check();
  await page.getByRole('button', { name: '预检已选人员（4/100）' }).click();
  await generate(page);
}
async function assertClean(page: Page, control: Harness) {
  expect(control.unexpected).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(await page.context().cookies()).toEqual([]);
}

for (const width of [1440, 390]) {
  test.describe(`${width}px synthetic person linking`, () => {
    test.use({ viewport: { width, height: 1000 } });

    test('shows independent statuses, long names and nullable employee number; traps native keyboard', async ({ page }, testInfo) => {
      const control = await intercept(page);
      control.people[0] = person(12, null);
      await openIdentityTab(page);
      const identity = page.getByRole('region', { name: '飞书身份关联' });
      for (const label of ['未关联', '已关联', '未开通']) await expect(identity.getByText(label, { exact: true })).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`identity-${width}.png`), animations: 'disabled' });
      await page.getByRole('button', { name: '核验关联', exact: true }).click();
      await generate(page);
      const dialog = page.getByRole('dialog');
      await expect(dialog.getByText('工号：未填写')).toBeVisible();
      await expect(dialog.getByRole('checkbox', { name: '选择人员 12', exact: true })).toBeDisabled();
      await expect(dialog.getByRole('button', { name: '确认关联（0）' })).toBeDisabled();
      await dialog.getByRole('button', { name: /取\s*消/ }).focus();
      for (const key of ['Tab', 'Shift+Tab']) {
        for (let count = 0; count < 14; count++) {
          await page.keyboard.press(key);
          expect(await dialog.evaluate(el => el.contains(document.activeElement))).toBe(true);
        }
      }
      await page.screenshot({ path: testInfo.outputPath(`preview-${width}.png`), animations: 'disabled' });
      await dialog.getByRole('button', { name: /取\s*消/ }).click();
      await expect(dialog).not.toBeVisible();
      await expect(page.getByRole('button', { name: '核验关联', exact: true })).toBeFocused();
      await assertClean(page, control);
    });

    test('selects only eligible items and shows partial success separately from display failure', async ({ page }, testInfo) => {
      const control = await intercept(page);
      control.confirm = async route => {
        control.batch = { ...readyBatch, status: 'PARTIAL', selected_item_ids: [61, 64] };
        control.items = control.items.map(row => ({ ...row, execution_status: row.person_id === 12 ? 'APPLIED' : 'FAILED', display_refresh_status: row.person_id === 12 ? 'FAILED' : 'NOT_REQUESTED' }));
        await route.fulfill({ status: 202, json: control.batch });
      };
      await openBulk(page);
      const dialog = page.getByRole('dialog');
      await expect(dialog.getByRole('checkbox', { name: '选择人员 13', exact: true })).toBeDisabled();
      await expect(dialog.getByRole('checkbox', { name: '选择人员 14', exact: true })).toBeEnabled();
      await expect(dialog.getByRole('checkbox', { name: '选择人员 14', exact: true })).not.toBeChecked();
      const choice = dialog.getByRole('checkbox', { name: '选择人员 12', exact: true });
      await choice.focus(); await page.keyboard.press('Space');
      await expect(choice).toBeChecked();
      await dialog.getByRole('checkbox', { name: '选择人员 15', exact: true }).check();
      await expect(dialog.getByRole('button', { name: '确认关联（2）' })).toBeEnabled();
      await page.screenshot({ path: testInfo.outputPath(`selectable-${width}.png`), animations: 'disabled' });
      await dialog.getByRole('button', { name: '确认关联（2）' }).click();
      await expect(dialog.getByRole('status')).toHaveText('部分完成');
      await expect(dialog.getByText('审批展示刷新：刷新失败（关联结果不变）')).toBeVisible();
      await expect(dialog.getByRole('button', { name: '重新预检' })).toBeEnabled();
      expect(control.submitted).toEqual([expect.objectContaining({ version: 3, item_ids: [61, 64] })]);
      await page.screenshot({ path: testInfo.outputPath(`partial-${width}.png`), animations: 'disabled' });
      await assertClean(page, control);
    });

    test('clears protected candidates and choices after current confirmation permission denial', async ({ page }) => {
      const control = await intercept(page);
      control.confirm = route => route.fulfill({ status: 403, json: { detail: '权限已撤销' } });
      await openSingle(page); await generate(page);
      await page.getByRole('dialog').getByRole('checkbox', { name: '选择人员 12', exact: true }).check();
      await page.getByRole('button', { name: '确认关联（1）' }).click();
      await expect(page.getByRole('dialog')).not.toBeVisible();
      await expect(page.getByText(candidate.name, { exact: true })).toHaveCount(0);
      await expect(page.getByRole('checkbox', { name: '选择人员 12', exact: true })).toHaveCount(0);
      await assertClean(page, control);
    });

    for (const pending of ['preview', 'confirm'] as const) test(`ignores a late old ${pending} 404 after replacement dialog opens`, async ({ page }) => {
      const control = await intercept(page);
      let release: () => void = () => {};
      let arrived: () => void = () => {};
      const seen = new Promise<void>(resolve => { arrived = resolve; });
      control[pending] = async route => {
        control[pending] = undefined;
        arrived();
        await new Promise<void>(resolve => { release = resolve; });
        await route.fulfill({ status: 404, json: { detail: '旧请求已失效' } }).catch(() => {});
      };
      await openSingle(page);
      await page.getByRole('button', { name: '生成预检' }).click();
      if (pending === 'confirm') {
        await page.getByRole('dialog').getByRole('checkbox', { name: '选择人员 12', exact: true }).check();
        await page.getByRole('button', { name: '确认关联（1）' }).click();
      }
      await seen;
      await page.getByRole('dialog').getByRole('button', { name: /取\s*消|关闭（后台继续）/ }).click();
      await expect(page.getByRole('dialog')).not.toBeVisible();
      await page.getByRole('button', { name: '核验关联', exact: true }).click();
      await generate(page);
      const choice = page.getByRole('dialog').getByRole('checkbox', { name: '选择人员 12', exact: true });
      await choice.check();
      const oldResponse = page.waitForResponse(response => response.status() === 404);
      release(); await oldResponse;
      await expect(choice).toBeChecked();
      await expect(page.getByRole('button', { name: '确认关联（1）' })).toBeEnabled();
      await assertClean(page, control);
    });

    test('read-only permission exposes no technical identity and no linking actions', async ({ page }) => {
      const control = await intercept(page);
      control.people[0] = { ...person(), can_preview: false, can_confirm: false, login_access: 'RESTRICTED' };
      await openIdentityTab(page);
      await expect(page.getByText('无权查看', { exact: true })).toBeVisible();
      await expect(page.getByRole('button', { name: '核验关联', exact: true })).toHaveCount(0);
      await expect(page.getByText('技术信息', { exact: true })).toHaveCount(0);
      for (const value of ['open_id', 'user_id', candidate.technical!.open_id, candidate.technical!.user_id, candidate.technical!.app_id]) await expect(page.getByText(value, { exact: false })).toHaveCount(0);
      await assertClean(page, control);
    });

    test('explicit unchanged confirmation verifies legacy identity and updates the result', async ({ page }, testInfo) => {
      const control = await intercept(page);
      control.people[0].links.login = { ...state, state: 'REVIEW_REQUIRED', reason: '缺少核验回执' };
      control.items = [item(12, 'UNCHANGED')];
      control.confirm = async route => {
        control.batch = { ...readyBatch, count: 1, status: 'SUCCEEDED', selected_item_ids: [61] };
        control.items[0].execution_status = 'UNCHANGED';
        control.people[0].links.login = { ...state, state: 'LINKED', reason: '' };
        await route.fulfill({ status: 202, json: control.batch });
      };
      await openSingle(page); await generate(page);
      const dialog = page.getByRole('dialog');
      const choice = dialog.getByRole('checkbox', { name: '选择人员 12', exact: true });
      await expect(choice).toBeEnabled();
      await expect(choice).not.toBeChecked();
      await expect(dialog.getByText('核验无变更', { exact: true })).toBeVisible();
      await expect(dialog.getByRole('button', { name: '确认核验（0）' })).toBeDisabled();
      await choice.focus(); await page.keyboard.press('Space');
      await dialog.getByRole('button', { name: '确认核验（1）' }).click();
      await expect(dialog.getByText('已确认核验（无变更）', { exact: true })).toBeVisible();
      expect(control.submitted).toEqual([expect.objectContaining({ item_ids: [61], version: 3 })]);
      await page.screenshot({ path: testInfo.outputPath(`unchanged-${width}.png`), animations: 'disabled' });
      await dialog.getByRole('button', { name: /取\s*消/ }).click();
      await expect(page.getByRole('region', { name: '飞书身份关联' }).getByText('已关联', { exact: true })).toHaveCount(2);
      await assertClean(page, control);
    });

    test('server-stripped preview identities stay private despite stale manager capability', async ({ page }, testInfo) => {
      const control = await intercept(page);
      control.people[0].can_confirm = false;
      control.items = [item()];
      control.items[0].profiles.login.candidate!.technical = null;
      await openSingle(page); await generate(page);
      const dialog = page.getByRole('dialog');
      await expect(dialog.getByText(candidate.name, { exact: true })).toBeVisible();
      await expect(dialog.getByText('技术信息', { exact: true })).toHaveCount(0);
      for (const value of ['open_id', 'user_id', 'app_id', 'tenant_key', 'ou_synthetic_identity', 'user-synthetic']) await expect(dialog.getByText(value, { exact: false })).toHaveCount(0);
      await expect(dialog.getByRole('checkbox', { name: '选择人员 12', exact: true })).toBeDisabled();
      await page.screenshot({ path: testInfo.outputPath(`private-preview-${width}.png`), animations: 'disabled' });
      await assertClean(page, control);
    });
  });
}
