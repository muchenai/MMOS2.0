import { expect, test, type Page } from '@playwright/test';
import { EMPTY_CAPABILITIES } from '../../../apps/web-admin/src/features/projects/permissions';
import { pearlBlueApi } from '../fixtures/pearl-blue';

async function personnelApi(page: Page, { canSchedule, canAssess }: { canSchedule: boolean; canAssess: boolean }) {
  const { errors } = await pearlBlueApi(page);
  const prefix = '/api/v1/annotation-projects';
  let passed = false;
  const schedulingRequests: string[] = [];
  await page.route('**/api/v1/annotation-projects/capabilities', route => route.fulfill({
    json: { ...EMPTY_CAPABILITIES, can_view_projects: true, permissions_mode: 'GRANULAR',
      operations: { 'annotation.view_project': true, 'annotation.read_personnel_schedule': canSchedule } },
  }));
  await page.route('**/api/v1/annotation-projects/scheduling/**', route => {
    const path = new URL(route.request().url()).pathname;
    schedulingRequests.push(path);
    if (!canSchedule) return route.fulfill({ status: 403, json: {} });
    return route.fulfill({ json: path.endsWith('/workspace') ? { projects: [], reviews: 0 } : { total: 0, items: [] } });
  });
  await page.route(url => url.pathname === prefix + '/project-personnel', route => {
    const query = new URL(route.request().url()).searchParams;
    const person = { key: 'person:7', name: '林宁', employee_no: 'E007', member_type: 'INTERNAL', roles: [] };
    const rows = [
      { ...person, project_id: 11, project_code: 'P11', project_name: '图像项目', work_types: ['图像标注'] },
      { ...person, project_id: 12, project_code: 'P12', project_name: '语音项目', work_types: ['音频审核'],
        candidate_id: 17, can_assess_training: canAssess && !passed, training_stage: passed ? 'passed' : 'training' },
      { ...person, key: 'external:8', name: '合成外协员', employee_no: 'X008', member_type: 'EXTERNAL',
        project_id: 11, project_code: 'P11', project_name: '图像项目', work_types: ['图像审核'] },
    ];
    const workType = query.get('work_type');
    const items = rows.filter(row =>
      (row.name + row.employee_no).includes(query.get('search') || '') &&
      (!workType || row.work_types.includes(workType)));
    return route.fulfill({ json: { items, count: items.length, people_count: new Set(items.map(row => row.key)).size } });
  });
  await page.route('**/api/v1/hr/candidates/17/project-training', route => route.fulfill({ json: {
    id: 17, name: '林宁', project_training: { version: 4, state: 'training', can_assess: canAssess,
      started_on: '2026-11-23', deadline_on: '2026-11-30', locked_days: 5, subsidy_days: null },
  } }));
  await page.route('**/api/v1/hr/candidates/17/project-assessment', route => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({ outcome: 'passed', expected_version: 4, day: 1 });
    passed = true;
    return route.fulfill({ json: {} });
  });
  return { errors, schedulingRequests };
}

test('one menu opens scheduling and the old directory link preserves cross-project search, filters and assessment', async ({ page }) => {
  const { errors } = await personnelApi(page, { canSchedule: true, canAssess: true });
  await page.goto('/project-personnel');
  await expect(page).toHaveURL(/\/project-people\?view=directory$/);
  await expect(page.getByRole('menuitem', { name: '在项人员', exact: true })).toHaveCount(1);
  await expect(page.getByRole('menuitem', { name: '项目人员列表', exact: true })).toHaveCount(0);
  const directory = page.getByRole('tab', { name: '项目人员名册' });
  await expect(directory).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('menuitem', { name: '在项人员', exact: true }).click();
  await expect(page.getByRole('tab', { name: '人员调配' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByText('暂无符合条件的记录')).toBeVisible();
  await directory.click();
  await expect(page.getByText('共 2 人，3 条项目关系')).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('tab', { name: '人员调配' })).toHaveAttribute('aria-selected', 'true');
  await page.goForward();
  await expect(directory).toHaveAttribute('aria-selected', 'true');
  const search = page.getByRole('searchbox', { name: '搜索项目人员' });
  await search.fill('E007');
  await search.press('Enter');
  await expect(page.getByText('共 1 人，2 条项目关系')).toBeVisible();
  await expect(page.getByRole('row').filter({ hasText: 'P11 图像项目' }).filter({ hasText: '林宁' })).toBeVisible();
  await expect(page.getByRole('row').filter({ hasText: 'P12 语音项目' }).filter({ hasText: '林宁' })).toBeVisible();
  const workType = page.getByRole('searchbox', { name: '工作类型' });
  await workType.fill('音频审核');
  await workType.press('Enter');
  await expect(page.getByText('共 1 人，1 条项目关系')).toBeVisible();
  await page.getByRole('button', { name: '培训评定', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '项目培训评定 · 林宁' });
  await dialog.getByRole('combobox', { name: '第一天评定' }).click();
  await page.locator('.ant-select-item-option-content').getByText('培训通过', { exact: true }).click();
  const confirmDialog = page.getByRole('dialog', { name: '确认第一天评定通过' });
  await confirmDialog.getByRole('button', { name: '确认通过' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('cell', { name: '培训通过' })).toBeVisible();
  expect(errors).toEqual([]);
});

test('a directory-only user opens the unified menu without loading the scheduling workspace', async ({ page }) => {
  const { errors, schedulingRequests } = await personnelApi(page, { canSchedule: false, canAssess: false });
  await page.goto('/project-people');
  await expect(page.getByText('共 2 人，3 条项目关系')).toBeVisible();
  await expect(page.getByRole('tab', { name: '人员调配' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '培训评定', exact: true })).toHaveCount(0);
  await expect(page.getByRole('menuitem', { name: '在项人员', exact: true })).toHaveCount(1);
  expect(schedulingRequests.filter(path => /\/(workspace|rows)$/.test(path))).toEqual([]);
  expect(errors).toEqual([]);
});
