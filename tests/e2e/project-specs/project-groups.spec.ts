import { readFileSync, writeFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { expect, test, type Browser, type BrowserContext, type Page } from '@playwright/test';
import type { components } from '../../../packages/api-client/src/generated/schema';
type Application = components['schemas']['InitiationApplicationOut'];
type Configuration = components['schemas']['GroupConfigurationOut'];
type Result = components['schemas']['ProjectGroupResult'];
type Protocol = { creates: { uuid: string; chat_id: string; name: string; owner_id: string; user_id_list: string[] }[]; reads: string[]; fail_next?: string };
const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, 'utf8'));
const fixture = identities.project_groups;
const base = '/api/v1/annotation-projects/';
const groups = '/api/v1/integrations/project-groups';
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const protocolPath = process.env.PROJECT_E2E_GROUP_PROTOCOL!;
function protocol(): Protocol { return JSON.parse(readFileSync(protocolPath, 'utf8')); }
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1' ? route.continue() : route.abort());
  expect((await context.request.get('/api/v1/iam/session')).status()).toBe(200);
  return context;
}
async function mutate(context: BrowserContext, path: string, data: unknown, method: 'POST' | 'PUT' | 'PATCH' = 'POST') {
  const csrf = (await context.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!;
  return context.request.fetch(path, { method, data, headers: { 'X-CSRFToken': csrf.value, Origin: origin } });
}
async function write(context: BrowserContext, path: string, data: unknown, method: 'POST' | 'PUT' | 'PATCH' = 'POST') {
  const response = await mutate(context, path, data, method);
  expect(response.status(), `${method} ${path}`).toBe(200);
  return response.json();
}
async function config(context: BrowserContext): Promise<Configuration> { return (await (await context.request.get(`${groups}/configurations`)).json())[0]; }
async function configure(context: BrowserContext, ceo = fixture.ceo_person_id) {
  const current = await config(context);
  return write(context, `${groups}/configurations/${fixture.sync_config_id}`, { version: current.version, idempotency_key: randomUUID(), enabled: true, person_ids: [ceo], department_ids: [fixture.pmo_department_id] }, 'PUT');
}
async function showResult(page: Page, projectId: number, state: string) {
  const results: string[] = [];
  const watch = (request: { url(): string }) => { if (request.url().includes(`${groups}/projects/`)) results.push(request.url()); };
  page.on('request', watch);
  await page.goto(`/projects/${projectId}`);
  await expect(page.getByRole('tab', { name: '关联记录与配置', exact: true })).toBeVisible();
  expect(results).toHaveLength(0);
  await page.getByRole('tab', { name: '关联记录与配置', exact: true }).click();
  await expect(page.getByRole('region', { name: '飞书项目群', exact: true }).getByText(state, { exact: true })).toBeVisible();
  page.off('request', watch);
  expect(results).toHaveLength(1);
}
async function ordinary(actor: BrowserContext, kind: string): Promise<Application> {
  let app = await write(actor, `${base}requirements/${fixture.requirements[kind]}/claim`, { version: 1, idempotency_key: randomUUID() }) as Application;
  app = await write(actor, `${base}applications/${app.id}`, { version: app.version, project_name: `合成建群验收项目-${kind}`, start_date: '2026-10-01', pa_ids: [identities.output_pa.person_id, identities.subproject_pm.person_id], qa_lead_ids: [identities.subproject_pm.person_id, identities.output_pa.person_id], deputy_pm_id: identities.output_pa.person_id, mentor_pm_id: identities.pm1.person_id }, 'PATCH');
  expect(app.snapshot.pa_ids).toEqual([identities.output_pa.person_id, identities.subproject_pm.person_id]);
  expect(app.snapshot.qa_lead_ids).toEqual([identities.subproject_pm.person_id, identities.output_pa.person_id]);
  return write(actor, `${base}applications/${app.id}/submit`, { version: app.version });
}
async function approve(page: Page, app: Application) {
  await page.goto(`/todos/${app.todo_id}`);
  const completed = page.waitForResponse(response => new URL(response.url()).pathname === `/api/v1/approvals/todos/${app.todo_id}/review` && response.request().method() === 'POST');
  await page.getByRole('button', { name: '通过并立项', exact: true }).click();
  const response = await completed;
  expect(response.status()).toBe(200);
  return response.json() as Promise<Application>;
}

test('real sessions, configuration, ordinary/child approvals and frozen group protocol stay scoped and create once', async ({ browser }, info) => {
  test.setTimeout(180_000);
  const settings = await session(browser, 'group_config');
  const actor = await session(browser, 'pm1');
  const child = await session(browser, 'subproject_pm');
  const reviewer = await session(browser, 'pmo');
  const childReviewer = await session(browser, 'quotation_reviewer');
  const admin = await session(browser, 'permission_admin');
  const outsider = await session(browser, 'outsider');
  try {
    const page = await settings.newPage(), resultPage = await actor.newPage(), reviewPage = await reviewer.newPage();
    expect((await settings.request.get('/api/v1/hr/people')).status()).toBe(403);
    expect((await settings.request.get('/api/v1/integrations/feishu/configs')).status()).toBe(403);
    const configurationCapabilities = await (await settings.request.get(`${base}capabilities`)).json();
    expect(Object.entries(configurationCapabilities.operations).filter(([, granted]) => granted).map(([code]) => code)).toEqual(['integration.configure_project_groups']);
    expect((await reviewer.request.get(`${groups}/configurations`)).status()).toBe(403);
    await page.goto('/project-group-settings');
    await expect(page.getByRole('heading', { name: '项目配置', exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: '自动建群设置', exact: true })).toBeVisible();
    const autoMembers = page.getByRole('region', { name: '默认自动拉入人员', exact: true });
    await expect(autoMembers).toBeVisible();
    await expect(autoMembers.getByText('责任 PM', { exact: true })).toBeVisible();
    await expect(autoMembers.getByText('自动设为群主', { exact: true })).toBeVisible();
    await expect(autoMembers.getByText('PA', { exact: true })).toBeVisible();
    await expect(autoMembers.getByText('QA 负责人', { exact: true })).toBeVisible();
    await page.getByRole('combobox', { name: '额外加入的人员', exact: true }).click();
    await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({ hasText: '合成管理员' }).click();
    await page.keyboard.press('Escape');
    await page.getByRole('combobox', { name: '额外加入的部门', exact: true }).click();
    await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({ hasText: '合成PMO经营治理办公室' }).click();
    await page.keyboard.press('Escape');
    await page.getByRole('switch', { name: '启用自动建群' }).click();
    const saved = page.waitForResponse(response => response.request().method() === 'PUT' && response.url().includes('/project-groups/configurations/'));
    await page.getByRole('button', { name: '保存配置', exact: true }).click();
    const savedResponse = await saved;
    expect(savedResponse.status()).toBe(200);
    expect((await savedResponse.json()).version).toBe(1);
    await expect(page.locator('.ant-select-loading')).toHaveCount(0);
    await expect(page.getByText('配置已保存', { exact: true })).toBeHidden();
    await page.screenshot({ path: info.outputPath('group-settings-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await expect(page.getByRole('combobox', { name: '额外加入的人员', exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath('group-settings-mobile.png'), fullPage: true });
    const start = protocol().creates.length;
    const submitted = await ordinary(actor, 'success');
    expect(protocol().creates).toHaveLength(start);
    expect((await mutate(actor, `${base}applications/${submitted.id}/review`, { version: submitted.version, decision: 'APPROVE' })).status()).toBe(403);
    await configure(settings, identities.pm2.person_id); // Future config must not replace frozen CEO.
    const approved = await approve(reviewPage, submitted);
    const projectId = approved.project_id!;
    const result = await (await actor.request.get(`${groups}/projects/${projectId}`)).json() as Result;
    expect(result.state).toBe('SUCCEEDED');
    expect(protocol().creates).toHaveLength(start + 1);
    const created = protocol().creates[start];
    expect(created.owner_id).toBe(`ou_synthetic_${identities.pm1.person_id}`);
    expect(created.user_id_list).not.toContain(created.owner_id);
    expect([created.owner_id, ...created.user_id_list].sort()).toEqual([identities.pm1.person_id, identities.output_pa.person_id, identities.subproject_pm.person_id, fixture.ceo_person_id, identities.pmo.person_id, identities.quotation_reviewer.person_id, fixture.staff_person_id].map(id => `ou_synthetic_${id}`).sort());
    expect(created.name).toBe(`合成旧流程客户 · 合成建群验收项目-success · ${approved.project_code}`);
    expect(created.uuid).toBe(result.request_id);
    expect(protocol().reads.some(path => path.endsWith('/is_in_chat'))).toBe(true);
    const approvedProject = await (await actor.request.get(`${base}projects/${projectId}`)).json() as components['schemas']['ProjectOut'];
    expect(approvedProject.status).toBe('TRIAL');
    expect(approvedProject.pa_ids).toEqual([identities.output_pa.person_id, identities.subproject_pm.person_id].sort((a, b) => a - b));
    expect(approvedProject.qa_lead_ids).toEqual(approvedProject.pa_ids);
    expect([403, 404]).toContain((await outsider.request.get(`${groups}/projects/${projectId}`)).status());
    await showResult(resultPage, projectId, '建群成功');
    await expect(resultPage.getByText(created.name, { exact: true })).toBeVisible();
    await resultPage.screenshot({ path: info.outputPath('group-result-desktop.png'), fullPage: true });
    await resultPage.setViewportSize({ width: 390, height: 844 });
    expect(await resultPage.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await resultPage.screenshot({ path: info.outputPath('group-result-mobile.png'), fullPage: true });
    await configure(settings);
    const parent = identities.subproject_parents.other;
    expect((await child.request.get(`${base}subprojects/parent-options`)).status()).toBe(403);
    for (const code of ['assign_application_pm', 'create_subproject', 'view_application', 'edit_application', 'submit_application']) {
      const change = { kind: 'exception', person_id: identities.pmo.person_id, effect: 'allow', reason: '合成PMO子项目立项明确授权', scopes: [{ permission_code: `annotation.${code}`, scope: 'all' }] };
      const preview = await write(admin, '/api/v1/iam/authorization/preview', change);
      await write(admin, '/api/v1/iam/authorization/save', { ...change, preview_token: preview.preview_token });
    }
    const restriction = { kind: 'exception', person_id: identities.pmo.person_id, effect: 'deny', reason: '合成子项目审核与独立免审分离', scopes: [{ permission_code: 'annotation.bypass_quotation_review', scope: 'all' }] };
    const restrictionPreview = await write(admin, '/api/v1/iam/authorization/preview', restriction);
    const restrictionSaved = await write(admin, '/api/v1/iam/authorization/save', { ...restriction, preview_token: restrictionPreview.preview_token });
    const inherited = await (await reviewer.request.get(`${base}subprojects/parents/${parent.id}/inheritance`)).json();
    let childApp = await write(reviewer, `${base}subprojects/applications`, { initiation_entry: 'PMO', pm_id: identities.subproject_pm.person_id, parent_id: parent.id, parent_version: inherited.parent_version, inheritance_token: inherited.inheritance_token, version: 0, project_name: '合成建群运行子项目', quotation: { pricing_method: '计件', unit_price: '1.250000' }, idempotency_key: randomUUID() }) as Application;
    childApp = await write(reviewer, `${base}subprojects/applications/${childApp.id}/submit`, { version: childApp.version, idempotency_key: randomUUID() });
    expect(protocol().creates).toHaveLength(start + 1);
    expect((await mutate(child, `${base}subprojects/applications/${childApp.id}/review`, { version: childApp.version, decision: 'APPROVE', idempotency_key: randomUUID() })).status()).toBe(403);
    const childReviewPage = await childReviewer.newPage();
    const childApproved = await approve(childReviewPage, childApp);
    const release = { ...restriction, id: restrictionSaved.id, is_active: false, reason: '结束合成子项目审核限制' };
    const releasePreview = await write(admin, '/api/v1/iam/authorization/preview', release);
    await write(admin, '/api/v1/iam/authorization/save', { ...release, preview_token: releasePreview.preview_token });
    expect(protocol().creates).toHaveLength(start + 2);
    const childCreated = protocol().creates[start + 1];
    expect(childCreated.owner_id).toBe(`ou_synthetic_${identities.subproject_pm.person_id}`);
    expect(childCreated.user_id_list).not.toContain(childCreated.owner_id);
    expect([childCreated.owner_id, ...childCreated.user_id_list].sort()).toEqual([identities.subproject_pm.person_id, identities.output_pa.person_id, fixture.ceo_person_id, identities.pmo.person_id, identities.quotation_reviewer.person_id, fixture.staff_person_id].map(id => `ou_synthetic_${id}`).sort());
    expect((await (await child.request.get(`${base}projects/${childApproved.project_id}`)).json()).status).toBe('OPERATING');
    const childPage = await child.newPage(); await showResult(childPage, childApproved.project_id!, '建群成功');
    await childPage.reload(); await childPage.getByRole('tab', { name: '关联记录与配置', exact: true }).click();
    await expect(childPage.getByRole('region', { name: '飞书项目群', exact: true }).getByText('建群成功', { exact: true })).toBeVisible();
    for (const [kind, state, label] of [['unknown', 'UNKNOWN', '结果待核实'], ['reject', 'FAILED', '建群失败']]) {
      const failure = await ordinary(actor, kind);
      const snapshot = protocol(); snapshot.fail_next = kind; writeFileSync(protocolPath, JSON.stringify(snapshot));
      const failureApproved = await approve(reviewPage, failure);
      expect((await (await actor.request.get(`${base}projects/${failureApproved.project_id}`)).json()).status).toBe('TRIAL');
      expect((await (await actor.request.get(`${groups}/projects/${failureApproved.project_id}`)).json()).state).toBe(state);
      const count = protocol().creates.length;
      await showResult(resultPage, failureApproved.project_id!, label);
      if (state === 'UNKNOWN') await expect(resultPage.getByText('群可能已创建，结果仍待核实')).toBeVisible();
      await expect(resultPage.getByRole('region', { name: '飞书项目群', exact: true }).getByRole('button', { name: /创建|重试/ })).toHaveCount(0);
      await expect(resultPage.getByRole('region', { name: '飞书项目群', exact: true }).getByRole('button')).toHaveCount(1);
      await resultPage.getByRole('button', { name: '刷新建群结果', exact: true }).click();
      await expect(resultPage.getByText(label, { exact: true })).toBeVisible();
      expect(protocol().creates).toHaveLength(count);
    }
    const count = protocol().creates.length;
    // Direct initiation now requires this independent manual operation even
    // for a historical PMO. Authorize only this disposable fixture scenario.
    for (const code of ['assign_application_pm', 'view_application', 'edit_application']) {
      const directGrant = { kind: 'exception', person_id: identities.pmo.person_id, effect: 'allow', reason: '合成建群直接立项现有操作授权', scopes: [{ permission_code: `annotation.${code}`, scope: 'all' }] };
      const directPreview = await write(admin, '/api/v1/iam/authorization/preview', directGrant);
      await write(admin, '/api/v1/iam/authorization/save', { ...directGrant, preview_token: directPreview.preview_token });
    }
    let direct = await write(reviewer, `${base}requirements/${fixture.requirements.direct}/claim`, { version: 1, idempotency_key: randomUUID() }) as Application;
    direct = await write(reviewer, `${base}applications/${direct.id}`, { version: direct.version, start_date: '2026-10-01' }, 'PATCH');
    direct = await write(reviewer, `${base}applications/${direct.id}/direct-initiate`, { version: direct.version });
    expect((await (await reviewer.request.get(`${groups}/projects/${direct.project_id}`)).json()).state).toBeNull();
    expect(protocol().creates).toHaveLength(count);
  } finally { await Promise.all([settings, actor, child, reviewer, childReviewer, outsider, admin].map(context => context.close())); }
});

test('real revoked configuration permission clears a mounted page and rejects late options', async ({ browser }) => {
  const actor = await session(browser, 'group_revoked');
  const admin = await session(browser, 'permission_admin');
  try {
    const page = await actor.newPage(); await page.goto('/project-group-settings');
    await expect(page.getByRole('combobox', { name: '额外加入的人员', exact: true })).toBeVisible();
    let release!: () => void;
    let captured!: () => void;
    const waiting = new Promise<void>(resolve => { captured = resolve; });
    await page.route('**/project-groups/configurations/*/options?search=late*', async route => {
      const response = await route.fetch(); // Real authorized backend response, delayed delivery only.
      captured(); await new Promise<void>(resolve => { release = resolve; }); await route.fulfill({ response });
    });
    await page.getByRole('combobox', { name: '额外加入的人员', exact: true }).fill('late'); await waiting;
    const change = { kind: 'exception', id: identities.group_revoked.group_scope_id, person_id: identities.group_revoked.person_id, effect: 'allow', is_active: false, reason: '隔离撤销建群配置授权', scopes: [{ permission_code: 'integration.configure_project_groups', scope: 'all' }] };
    const preview = await write(admin, '/api/v1/iam/authorization/preview', change);
    await write(admin, '/api/v1/iam/authorization/save', { ...change, preview_token: preview.preview_token });
    expect((await actor.request.get(`${groups}/configurations`)).status()).toBe(403);
    await page.evaluate(() => window.dispatchEvent(new Event('erp:permissions-changed')));
    await expect(page.getByRole('button', { name: '保存配置', exact: true })).toHaveCount(0);
    release();
    await expect(page.getByRole('combobox', { name: '额外加入的人员', exact: true })).toHaveCount(0);
    await page.reload(); await expect(page.getByRole('button', { name: '保存配置', exact: true })).toHaveCount(0);
  } finally { await actor.close(); await admin.close(); }
});
