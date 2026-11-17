import { expect, test } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { projectFixture } from '../../../apps/web-admin/src/test/fixtures';

for (const width of [1280, 390]) test(`all three V1-project entries use full V2 form (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const writes: Record<string, unknown>[] = [];
  const unexpected: string[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'POST' && path.endsWith('/acceptances')) {
      writes.push(request.postDataJSON());
      return route.fulfill({ json: { acceptance_id: writes.length, project_id: 7, workflow_version: 2, status: 'DRAFT', version: 1, can_submit: true } });
    }
    if (request.method() !== 'GET') { unexpected.push(path); return route.abort(); }
    if (path.endsWith('/projects/7')) return route.fulfill({ json: { ...projectFixture, project_id: 7, project_code: 'SYNTH-V1', project_name: '旧项目完整验收验证', customer_name: '合成客户', pm_name: '合成PM', commercial_workflow_version: 1, status: 'OPERATING', can_create_acceptance: true, can_view_settlement_summary: true } });
    if (path.endsWith('/settlement-summary')) return route.fulfill({ json: { can_create_acceptance: true, acceptance_source: { project_code: 'SYNTH-V1', project_name: '旧项目完整验收验证', customer_name: '合成客户', pm_name: '合成PM', pricing_method: '按条计价', unit_price: '12.50', currency: 'CNY' } } });
    if (path.endsWith('/children') || path.endsWith('/projects') || path.endsWith('/acceptances')) return route.fulfill({ json: { count: 0, items: [] } });
    if (path.endsWith('/project-options')) return route.fulfill({ json: { count: 1, items: [{ id: 7, label: 'SYNTH-V1 · 旧项目完整验收验证' }] } });
    unexpected.push(path); return route.fulfill({ status: 599, json: { detail: 'Unexpected synthetic request' } });
  });
  await page.goto('/test/browser/acceptance-entry.html');
  const snapshots: string[][] = [];
  for (const entry of ['项目详情入口', '项目内验收入口', '验收管理入口']) {
    await page.getByRole('button', { name: entry, exact: true }).click();
    if (entry === '验收管理入口') {
      await page.getByRole('button', { name: '发起验收', exact: true }).click();
      await page.getByRole('dialog', { name: '选择验收项目' }).getByRole('combobox', { name: '项目' }).click();
      await page.getByText('SYNTH-V1 · 旧项目完整验收验证', { exact: true }).click();
    }
    if (entry !== '验收管理入口') await page.getByRole('button', { name: entry === '项目详情入口' ? '发起验收' : '新增验收批次', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '发起验收', exact: true });
    await expect(page.getByRole('dialog')).toHaveCount(1);
    await expect(dialog.getByText('SYNTH-V1 · 旧项目完整验收验证', { exact: true })).toBeVisible();
    await expect(dialog.getByText('合成客户', { exact: true })).toBeVisible();
    await expect(dialog.getByText('合成PM', { exact: true })).toBeVisible();
    await expect(dialog.getByText('按条计价', { exact: true })).toBeVisible();
    await expect(dialog.getByText('12.50 CNY', { exact: true })).toBeVisible();
    await expect(dialog.getByLabel('验收类型')).toBeVisible();
    await expect(dialog.getByLabel('验收数据量')).toBeVisible();
    await expect(dialog.getByText('验收依据截图', { exact: true })).toBeVisible();
    await expect(dialog.getByLabel('批次名称')).toHaveCount(0);
    snapshots.push(await dialog.locator('.ant-form-item-label').allTextContents());
    if (entry === '项目详情入口') {
      const dir = resolve(import.meta.dirname, '../../../scratch/acceptance-unification'); await mkdir(dir, { recursive: true });
      await page.screenshot({ path: resolve(dir, `full-form-${width}.png`), fullPage: true, animations: 'disabled' });
    }
    await dialog.getByRole('button', { name: '提交验收', exact: true }).click();
    await expect(dialog.getByText('请选择验收类型', { exact: true })).toBeVisible();
    expect(writes).toHaveLength(snapshots.length - 1);
    await dialog.getByLabel('验收类型').click();
    await page.getByText('阶段验收', { exact: true }).click();
    await dialog.getByLabel('验收数据量').fill('12.5');
    await dialog.getByLabel('备注（选填）').fill('同一完整表单');
    const box = (await dialog.boundingBox())!;
    expect(box.width).toBeLessThanOrEqual(width);
    await dialog.getByRole('button', { name: '保存草稿', exact: true }).click();
    await expect(dialog).toHaveCount(0);
    expect(writes.at(-1)).toMatchObject({ project_id: 7, workflow_version: 2, amount: '0', quantity_description: '12.5', remarks: '同一完整表单' });
  }
  expect(snapshots[1]).toEqual(snapshots[0]);
  expect(snapshots[2]).toEqual(snapshots[0]);
  expect(writes).toHaveLength(3);
  expect(unexpected).toEqual([]); expect(errors).toEqual([]);
});
