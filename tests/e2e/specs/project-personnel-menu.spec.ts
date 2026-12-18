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
    const workTypes = [
      ...query.getAll('work_types').flatMap(value => value.split(',')),
      ...query.getAll('work_type'),
    ].map(value => value.trim()).filter(Boolean);
    const items = rows.filter(row =>
      (row.name + row.employee_no).includes(query.get('search') || '') &&
      (!workTypes.length || workTypes.some(workType => row.work_types.includes(workType))));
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
  const workType = page.getByRole('combobox', { name: '工作类型' });
  await workType.click();
  await workType.fill('音频审核');
  await workType.press('Enter');
  await expect(page.getByText('共 1 人，1 条项目关系')).toBeVisible();
  await page.getByRole('button', { name: '培训评定', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '项目培训评定 · 林宁' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('combobox', { name: '第一天评定' }).click();
  await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText('培训通过', { exact: true }).click();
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

for (const width of [1440, 1280]) {
  test(`directory table wraps long project links and stacks employee identity without overlap at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const { errors } = await pearlBlueApi(page);
    await page.route('**/api/v1/annotation-projects/capabilities', route => route.fulfill({
      json: {
        ...EMPTY_CAPABILITIES,
        can_view_projects: true,
        permissions_mode: 'GRANULAR',
        operations: { 'annotation.view_project': true, 'annotation.read_personnel_schedule': false },
      },
    }));
    await page.route(url => url.pathname === '/api/v1/annotation-projects/project-personnel', route => route.fulfill({
      json: {
        count: 2,
        people_count: 2,
        items: [
          {
            key: 'person:101',
            project_id: 101,
            project_code: 'MS20261130307',
            project_name: 'zerobench出题',
            name: '张检闻',
            employee_no: 'MCE00002687',
            member_type: 'INTERNAL',
            position: 'AI训练与评测专员(线下实习生)',
            work_types: ['标注', '试标'],
            special_plans: [],
            training_stage: '',
            onboarding_anomalies: [],
            relation_review_state: 'NORMAL',
            roles: [],
          },
          {
            key: 'person:102',
            project_id: 102,
            project_code: 'MS20261130307_UNBROKEN_LONG_CODE_20261209',
            project_name: 'zerobench出题超长项目名称边界验证',
            name: '超长姓名测试人员欧阳娜娜',
            employee_no: 'MCE00002400',
            member_type: 'INTERNAL',
            position: 'AI训练与评测专员(线上实习生)',
            work_types: ['标注', '试标'],
            special_plans: ['超长特殊计划名称边界验证测试'],
            training_stage: 'passed',
            onboarding_anomalies: [],
            relation_review_state: 'NORMAL',
            roles: [],
          },
        ],
      },
    }));

    await page.goto('/project-people?view=directory');
    await expect(page.getByText('共 2 人，2 条项目关系')).toBeVisible();
    await expect(page.getByRole('button', { name: 'MS20261130307 zerobench出题' })).toBeVisible();
    await expect(page.getByText('AI训练与评测专员(线下实习生)')).toBeVisible();

    const rows = page.locator('.project-personnel-summary-table .ant-table-tbody > tr.ant-table-row');
    await expect(rows).toHaveCount(2);

    const layoutReport = await rows.evaluateAll(rowEls => rowEls.map(rowEl => {
      const cells = Array.from(rowEl.querySelectorAll<HTMLTableCellElement>('td.ant-table-cell'));
      const projectCell = cells[0];
      const nameCell = cells[1];
      const projectBtn = projectCell.querySelector<HTMLButtonElement>('button');
      const projectSpan = projectBtn?.querySelector<HTMLSpanElement>('span');
      const nameBtn = nameCell.querySelector<HTMLButtonElement>('button');
      const empNo = nameCell.querySelector<HTMLElement>('small');
      const pCellRect = projectCell.getBoundingClientRect();
      const nCellRect = nameCell.getBoundingClientRect();
      const pBtnRect = projectBtn!.getBoundingClientRect();
      const pSpanRect = projectSpan!.getBoundingClientRect();
      const nBtnRect = nameBtn!.getBoundingClientRect();
      const empRect = empNo!.getBoundingClientRect();
      return {
        projectBtnRight: pBtnRect.right,
        projectSpanRight: pSpanRect.right,
        projectCellRight: pCellRect.right,
        nameCellLeft: nCellRect.left,
        nameCellRight: nCellRect.right,
        nameBtnLeft: nBtnRect.left,
        nameBtnRight: nBtnRect.right,
        nameBtnBottom: nBtnRect.bottom,
        empTop: empRect.top,
        empRight: empRect.right,
        overflowingCells: cells
          .map((cell, index) => ({ index, scrollWidth: cell.scrollWidth, clientWidth: cell.clientWidth }))
          .filter(item => item.scrollWidth > item.clientWidth + 1),
      };
    }));

    for (const row of layoutReport) {
      expect(row.projectBtnRight).toBeLessThanOrEqual(row.projectCellRight + 1);
      expect(row.projectSpanRight).toBeLessThanOrEqual(row.projectCellRight + 1);
      expect(row.projectBtnRight).toBeLessThanOrEqual(row.nameCellLeft + 1);
      expect(row.projectSpanRight).toBeLessThanOrEqual(row.nameBtnLeft + 1);
      expect(row.nameBtnRight).toBeLessThanOrEqual(row.nameCellRight + 1);
      expect(row.empRight).toBeLessThanOrEqual(row.nameCellRight + 1);
      expect(row.empTop).toBeGreaterThanOrEqual(row.nameBtnBottom - 1);
      expect(row.overflowingCells).toEqual([]);
    }

    await page.screenshot({
      path: test.info().outputPath(`project-personnel-summary-${width}.png`),
      fullPage: true,
      animations: 'disabled',
    });
    expect(errors).toEqual([]);
  });
}
