import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type BrowserContext } from '@playwright/test';
const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, 'utf8'));
const base = '/api/v1/annotation-projects/';
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1' ? route.continue() : route.abort());
  await context.request.get('/api/v1/iam/session'); return context;
}
async function write(context: BrowserContext, path: string, data?: unknown, method = 'POST') {
  const csrf = (await context.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!;
  const response = await context.request.fetch(path, { method, data, headers: { 'X-CSRFToken': csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200); return response.json();
}
async function grant(admin: BrowserContext, person: number, codes: string[], scope: 'self' | 'all') {
  const configure = async (change: Record<string, unknown>) => { const preview = await write(admin, '/api/v1/iam/authorization/preview', change); return write(admin, '/api/v1/iam/authorization/save', { ...change, preview_token: preview.preview_token }); };
  const role = await configure({ kind: 'role', name: `合成产出闭环授权-${person}-${Date.now()}`, permission_codes: codes, is_active: true, reason: '隔离产出闭环验收' });
  await configure({ kind: 'binding', role_id: role.id, target_type: 'person', person_id: person, is_active: true, scopes: codes.map(permission_code => ({ permission_code, scope })), reason: '隔离明确数据范围' });
}
function protocol(project: { protocol_path: string }) { return JSON.parse(readFileSync(project.protocol_path, 'utf8')); }
function changeProtocol(project: { protocol_path: string }, change: Record<string, unknown>) { const body = protocol(project); writeFileSync(project.protocol_path, JSON.stringify({ ...body, ...change }), { encoding: 'utf8' }); }
async function settled(context: BrowserContext, jobId: number, status: string) {
  await expect.poll(async () => (await (await context.request.get(`${base}output-jobs/${jobId}`)).json()).job.status, { timeout: 20_000 }).toBe(status);
  return (await (await context.request.get(`${base}output-jobs/${jobId}`)).json()).job;
}

test('real HTTP output configure, recent sync, history review, deletion evidence and recipient notices', async ({ browser }) => {
  test.setTimeout(150_000);
  const admin = await session(browser, 'permission_admin'); const pm = await session(browser, 'pm1');
  const source = await session(browser, 'output_source_only'); const reader = await session(browser, 'output_fact_only');
  const reviewer = await session(browser, 'output_reviewer'); const developer = await session(browser, 'output_developer');
  const project = identities.output_collection_project;
  try {
    await grant(admin, identities.output_source_only.person_id, ['annotation.view_project_output_configuration', 'annotation.manage_project_output_configuration'], 'all');
    await grant(admin, identities.pm1.person_id, ['annotation.view_project_output', 'annotation.sync_project_output'], 'self');
    await grant(admin, identities.output_fact_only.person_id, ['annotation.view_project_output'], 'all');
    await grant(admin, identities.output_reviewer.person_id, ['annotation.review_project_output_backfill'], 'all');
    await grant(admin, identities.output_developer.person_id, ['annotation.view_project_output', 'annotation.sync_project_output', 'annotation.review_project_output_backfill', 'annotation.bypass_project_output_backfill'], 'all');
    expect((await source.request.get(`${base}output-projects/${project.id}`)).status()).toBe(403);
    expect((await reader.request.get(`${base}projects/${project.id}/output-config`)).status()).toBe(403);
    expect((await reviewer.request.get(`${base}output-projects/${project.id}`)).status()).toBe(403);
    const workspaceCheck = await source.request.get(`${base}output-workspace?search=${encodeURIComponent(project.code)}`);
    expect(workspaceCheck.status()).toBe(200);
    expect((await workspaceCheck.json()).items).toEqual(expect.arrayContaining([expect.objectContaining({ project_id: project.id, can_edit_source: true })]));
    const sourcePage = await source.newPage(); await sourcePage.goto('/outputs');
    await sourcePage.getByLabel('产出项目搜索', { exact: true }).fill(project.code);
    await sourcePage.getByLabel('产出项目搜索', { exact: true }).press('Enter');
    const row = sourcePage.getByRole('row').filter({ hasText: project.code }); await row.getByRole('button', { name: '配置产出表', exact: true }).click();
    const config = sourcePage.getByRole('dialog', { name: '产出来源配置' });
    await config.getByLabel('飞书产出表格链接').fill(project.table_url); await config.getByRole('button', { name: '跳过预览直接保存', exact: true }).click();
    await expect(config).toHaveCount(0); await expect(row.getByText('已校验', { exact: true })).toBeVisible();
    const page = await pm.newPage(); await page.goto(`/outputs/projects/${project.id}`);
    await page.getByRole('button', { name: '同步产出', exact: true }).click();
    const sync = page.getByRole('dialog', { name: '同步产出', exact: true });
    await expect(sync.getByLabel('结束日期')).toHaveValue(project.today);
    const submitted = page.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith(`/projects/${project.id}/output-sync-requests`));
    await sync.getByRole('button', { name: '开始同步', exact: true }).click();
    const response = await submitted; expect(response.status()).toBe(200);
    const intent = response.request().postDataJSON(); expect(intent.idempotency_key).toMatch(/^[0-9a-f]{32}$/);
    const first = await response.json(); await settled(pm, first.id, 'PARTIAL');
    // Replay through real UUID body parsing and current authorization; does not reread source.
    const readsAfter = protocol(project).record_reads;
    expect((await write(pm, `${base}projects/${project.id}/output-sync-requests`, intent)).id).toBe(first.id);
    expect(protocol(project).record_reads).toBe(readsAfter);
    await expect(sync).toHaveCount(0);
    await page.getByLabel('产出结束日期', { exact: true }).fill(project.today);
    await expect(page.getByRole('button', { name: '合成外部人员', exact: true })).toBeVisible();
    await page.getByRole('button', { name: '合成外部人员', exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/outputs/projects/${project.id}/people/`));
    await expect(page.getByText('项目汇总', { exact: true })).toHaveCount(0);
    await page.getByRole('button', { name: '全部字段', exact: true }).first().click();
    await expect(page.getByRole('dialog').getByText('试标成本', { exact: true })).toBeVisible();
    const captures = fileURLToPath(new URL('../../../.data/output-batch2-ui/', import.meta.url)); mkdirSync(captures, { recursive: true });
    const factDialog = page.getByRole('dialog');
    await expect(factDialog.getByText('工号', { exact: true })).toBeVisible();
    await expect(factDialog).toHaveCSS('transform', 'none');
    console.info('Output modal desktop bounds', JSON.stringify(await factDialog.boundingBox()));
    await page.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-person-desktop.png`), fullPage: true, animations: 'disabled' });
    await factDialog.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-person-fields-desktop.png`), animations: 'disabled' });
    const lastCanonicalField = factDialog.getByText('确认状态', { exact: true });
    await lastCanonicalField.scrollIntoViewIfNeeded();
    await expect(lastCanonicalField).toBeInViewport();
    await page.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-person-fields-desktop-bottom.png`), fullPage: true, animations: 'disabled' });
    await factDialog.getByText('工号', { exact: true }).scrollIntoViewIfNeeded();
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    console.info('Output modal initial mobile bounds', JSON.stringify(await factDialog.boundingBox()));
    await page.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-person-mobile-before-bounds.png`), fullPage: true, animations: 'disabled' });
    await expect.poll(async () => {
      const bounds = await factDialog.boundingBox();
      return Boolean(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 390);
    }, { timeout: 5000, message: '产出字段弹窗必须完全位于390px视口内' }).toBe(true);
    await expect(factDialog).toHaveCSS('transform', 'none');
    console.info('Output modal stable mobile bounds', JSON.stringify(await factDialog.boundingBox()));
    await page.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-person-mobile.png`), fullPage: true, animations: 'disabled' });
    await lastCanonicalField.scrollIntoViewIfNeeded();
    await expect(lastCanonicalField).toBeInViewport();
    await page.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-person-fields-mobile-bottom.png`), fullPage: true, animations: 'disabled' });
    await page.setViewportSize({ width: 1280, height: 900 }); await page.goto(`/outputs/jobs/${first.id}`);
    await expect(page.getByText('部分完成', { exact: true })).toBeVisible();
    await page.getByRole('button', { name: '来源字段', exact: true }).click(); await expect(page.getByRole('dialog').locator('.ant-descriptions-row').filter({ has: page.getByText('产出量', { exact: true }) }).getByText('invalid', { exact: true })).toBeVisible();
    await page.goto(`/outputs/projects/${project.id}`); await page.getByRole('button', { name: '同步产出', exact: true }).click();
    await sync.getByLabel('开始日期').fill(project.old); await sync.getByLabel('结束日期').fill(project.old); await sync.getByLabel('同步说明').fill('合成历史补采');
    const backfillResponse = page.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/output-sync-requests'));
    await sync.getByRole('button', { name: '申请历史补采', exact: true }).click(); const pending = await (await backfillResponse).json(); expect(pending.status).toBe('PENDING_APPROVAL');
    expect(protocol(project).record_reads).toBe(readsAfter);
    const todoList = await (await reviewer.request.get('/api/v1/approvals/todos?tab=PENDING')).json();
    const todo = todoList.items.find((item: { output_request_id: number }) => item.output_request_id === pending.id); expect(todo).toBeTruthy();
    const reviewerPage = await reviewer.newPage(); await reviewerPage.goto(`/todos/${todo.id}`);
    await expect(reviewerPage.getByText(`${project.old} 至 ${project.old}`, { exact: true })).toBeVisible(); expect(await reviewerPage.locator('input[type=date]').count()).toBe(0);
    await reviewerPage.getByRole('button', { name: '通过补采', exact: true }).click(); await settled(pm, pending.id, 'SUCCEEDED');
    const records = await (await pm.request.get(`${base}projects/${project.id}/output-records?limit=100`)).json();
    const external = records.items.find((item: { person_name: string }) => item.person_name === '合成外部人员');
    const personRows = await (await pm.request.get(`${base}projects/${project.id}/output-people/${external.person_key}/records`)).json();
    expect(personRows.items.map((item: { work_date: string }) => item.work_date)).toEqual([project.today, project.old]);
    // Hidden/forbidden records are preserved; only SDK's explicit absent IDs remove facts.
    const payload = protocol(project); changeProtocol(project, { records: payload.records.filter((record: { record_id: string }) => record.record_id !== 'syntheticDelete'), hidden: ['syntheticInternal', 'syntheticForbidden'], forbidden: ['syntheticForbidden'] });
    const next = await write(pm, `${base}projects/${project.id}/output-sync-requests`, { version: 1, date_from: project.today, date_to: project.today, idempotency_key: crypto.randomUUID() });
    const deletion = await settled(pm, next.id, 'PARTIAL'); expect(deletion.deleted_count).toBe(1); expect(deletion.deletion_status).toBe('PENDING_VERIFICATION');
    const remaining = await (await pm.request.get(`${base}projects/${project.id}/output-records?limit=100`)).json();
    expect(remaining.items.map((item: { source_record_key: string }) => item.source_record_key)).toEqual(expect.arrayContaining(['syntheticInternal', 'syntheticForbidden']));
    expect(remaining.items.map((item: { source_record_key: string }) => item.source_record_key)).not.toContain('syntheticDelete');
    const beforeRejected = protocol(project).record_reads;
    const rejected = await write(pm, `${base}projects/${project.id}/output-sync-requests`, { version: 1, date_from: project.old, date_to: project.old, reason: '合成退回', idempotency_key: crypto.randomUUID() });
    await write(developer, `${base}output-sync-requests/${rejected.id}/review`, { version: rejected.version, decision: 'RETURN', reason: '合成不采集' });
    await settled(pm, rejected.id, 'REJECTED'); expect(protocol(project).record_reads).toBe(beforeRejected);
    const direct = await write(developer, `${base}projects/${project.id}/output-sync-requests`, { version: 1, date_from: project.old, date_to: project.old, idempotency_key: crypto.randomUUID() });
    expect(direct.authority_mode).toBe('BYPASS'); await settled(developer, direct.id, 'SUCCEEDED');
    changeProtocol(project, { fail: true });
    const failed = await write(pm, `${base}projects/${project.id}/output-sync-requests`, { version: 1, date_from: project.today, date_to: project.today, idempotency_key: crypto.randomUUID() });
    await settled(pm, failed.id, 'FAILED');
    // Public IAM preview/save on the runner-owned actor: global VIEW with SELF,
    // alongside REVIEW ALL, must keep this unowned project's notice readonly.
    await grant(admin, identities.output_reviewer.person_id, ['annotation.view_project_output'], 'self');
    const reviewerAccess = await (await reviewer.request.get(`${base}capabilities`)).json();
    expect(reviewerAccess.operations['annotation.view_project_output']).toBe(true);
    const notices = await (await reviewer.request.get(`${base}output-notices`)).json(); expect(notices.items.some((notice: { summary: { job_id: number; status: string } }) => notice.summary.job_id === failed.id && notice.summary.status === 'FAILED')).toBe(true);
    const failedNotice = notices.items.find((notice: { summary: { job_id: number } }) => notice.summary.job_id === failed.id);
    expect(failedNotice.can_view_task).toBe(false);
    expect((await reviewer.request.get(`${base}output-jobs/${failed.id}`)).status()).toBe(403);
    for (const notice of notices.items) expect(Object.keys(notice.summary).sort()).toEqual(['project_id','project_code','project_name','job_id','date_from','date_to','status','processed_count','error_count','updated_count','deleted_count','error_code','error_message'].sort());
    const readerNotices = await reader.request.get(`${base}output-notices`); expect(readerNotices.status()).toBe(200); expect((await readerNotices.json()).count).toBe(0);
    const forbiddenRead = await reader.request.post(`${base}output-notices/${notices.items[0].id}/read`, { headers: { 'X-CSRFToken': (await reader.cookies()).find(cookie => cookie.name === 'erp_csrftoken')!.value, Origin: origin } }); expect(forbiddenRead.status()).toBe(404);
    await reviewerPage.goto('/todos');
    await reviewerPage.getByRole('button', { name: /^通知/ }).click();
    const center = reviewerPage.getByRole('dialog', { name: '通知中心', exact: true });
    await center.getByRole('button', { name: '产出同步', exact: true }).click();
    await expect(center.getByRole('button', { name: '标记已读', exact: true }).first()).toBeVisible();
    await expect(center.getByRole('button', { name: '查看任务', exact: true })).toHaveCount(0);
    await center.getByRole('button', { name: '标记已读', exact: true }).first().click(); await expect(center.getByText('已读', { exact: true }).first()).toBeVisible();
    await page.goto(`/outputs/projects/${project.id}`);
    await page.getByLabel('产出结束日期', { exact: true }).fill(project.today);
    await expect(page.getByRole('button', { name: '合成外部人员', exact: true }).first()).toBeVisible();
    await expect(page.getByText('output_quantity', { exact: true })).toHaveCount(0);
    await expect(page.getByText('effective_quantity', { exact: true })).toHaveCount(0);
    await page.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-facts-desktop.png`), fullPage: true, animations: 'disabled' }); await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: resolve(captures, `${process.env.PROJECT_E2E_MODE}-facts-mobile.png`), fullPage: true, animations: 'disabled' });
  } finally { await Promise.all([admin, pm, source, reader, reviewer, developer].map(context => context.close())); }
});
