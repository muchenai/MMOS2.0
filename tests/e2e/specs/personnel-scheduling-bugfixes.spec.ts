import { expect, test, type Page } from '@playwright/test';
import { EMPTY_CAPABILITIES } from '../../../apps/web-admin/src/features/projects/permissions';
import { pearlBlueApi } from '../fixtures/pearl-blue';

async function setupSchedulingMocks(page: Page) {
  const { errors } = await pearlBlueApi(page);
  const rowsRequests: URLSearchParams[] = [];
  let retryCalled = 0;

  await page.route('**/api/v1/annotation-projects/capabilities', (route) =>
    route.fulfill({
      json: {
        ...EMPTY_CAPABILITIES,
        can_view_projects: true,
        permissions_mode: 'GRANULAR',
        operations: {
          'annotation.view_project': true,
          'annotation.read_personnel_schedule': true,
        },
      },
    }),
  );

  await page.route('**/api/v1/annotation-projects/scheduling/workspace', (route) =>
    route.fulfill({
      json: {
        projects: [
          {
            id: 11,
            name: '图像项目',
            project_code: 'P11',
            pm_id: 2,
            pm_name: 'PM甲',
            actions: ['release', 'request', 'confirm'],
            eligible_target: true,
            current: true,
          },
        ],
        can_handle_assigned: true,
        fulltime: 1,
        interns: 0,
        confirm: 2,
        reviews: 1,
        todo_confirm: 2,
        backfill: 1,
        returns: 1,
        coordination: 0,
      },
    }),
  );

  await page.route('**/api/v1/annotation-projects/scheduling/rows**', (route) => {
    const query = new URL(route.request().url()).searchParams;
    rowsRequests.push(query);
    const view = query.get('view');
    if (view === 'history') {
      return route.fulfill({
        json: {
          total: 1,
          scope_total: 1,
          items: [
            {
              key: 'e:99',
              person_id: 7,
              name: '林宁',
              employee_no: 'E007',
              project_id: 11,
              project_name: '图像项目',
              manager_id: 2,
              manager_name: 'PM甲',
              classification: 'FULL_TIME',
              classification_reason: '',
              relation: 'OWN',
              kind: 'transfer_confirmed',
              status: retryCalled > 0 ? 'SENT' : 'FAILED',
              starts_on: '2026-12-01',
              ends_on: null,
              version: 1,
              actions: retryCalled > 0 ? [] : ['retry_notice'],
              actor_name: 'PA甲',
              authorizer_name: 'PM甲',
              recipient_name: 'PM甲',
              notice_id: 55,
              notice_error_code: retryCalled > 0 ? '' : 'RuntimeError',
              notice_title: 'PA甲已代办 · 长期使用已同意',
              delivery_attempts: retryCalled > 0 ? 2 : 1,
              historical: false,
              recorded_at: '2026-12-01 10:00:00',
              reason: '',
              overdue: false,
            },
          ],
        },
      });
    }
    return route.fulfill({
      json: {
        total: 1,
        scope_total: 3,
        items: [
          {
            key: 'p:11:7',
            person_id: 7,
            name: '林宁',
            employee_no: 'E007',
            project_id: 11,
            project_name: '图像项目',
            manager_id: 2,
            manager_name: 'PM甲',
            classification: 'FULL_TIME',
            classification_reason: '',
            relation: 'OWN',
            kind: 'PERSON',
            status: 'UNPUBLISHED',
            starts_on: null,
            ends_on: null,
            version: 1,
            actions: ['publish'],
            actor_name: '',
            authorizer_name: '',
            historical: false,
            recorded_at: '',
            reason: '',
            overdue: false,
          },
        ],
      },
    });
  });

  await page.route('**/api/v1/annotation-projects/scheduling/notices/55/retry', (route) => {
    retryCalled += 1;
    return route.fulfill({
      json: { notice_id: 55, status: 'SENT', attempts: 2, error_code: '' },
    });
  });

  return { errors, rowsRequests, getRetryCalled: () => retryCalled };
}

test('HXFP-131/138: scheduling pages render without horizontal overflow on 390x844 and 805x900 viewports', async ({
  page,
}) => {
  const { errors } = await setupSchedulingMocks(page);
  for (const viewport of [
    { width: 390, height: 844 },
    { width: 805, height: 900 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto('/project-people');
    await expect(page.getByRole('region', { name: '人员调配待办汇总' })).toBeVisible();
    await expect(page.getByText('林宁')).toBeVisible();
    await expect(page.getByText(/当前范围 3 人 · 符合条件 1 人/)).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, `viewport ${viewport.width}x${viewport.height} horizontal overflow`).toBeLessThanOrEqual(1);

    await page.goto('/project-intern-pool?view=fulltime');
    await expect(page.getByText('林宁')).toBeVisible();
    const poolOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(poolOverflow, `pool viewport ${viewport.width}x${viewport.height} horizontal overflow`).toBeLessThanOrEqual(1);
  }
  expect(errors).toEqual([]);
});

test('HXFP-012/147: date range guards invalid intervals and history retries failed notice', async ({
  page,
}) => {
  const { errors, rowsRequests, getRetryCalled } = await setupSchedulingMocks(page);
  await page.goto('/project-people');
  await expect(page.getByText('林宁')).toBeVisible();
  const beforeCount = rowsRequests.length;

  const start = page.getByLabel('预计可用日期起始日期');
  const end = page.getByLabel('预计可用日期结束日期');
  await start.fill('2026-12-10');
  await start.press('Enter');
  await expect(page.getByText('请同时选择起始与结束日期')).toBeVisible();
  expect(rowsRequests.length).toBe(beforeCount);

  await end.fill('2026-12-05');
  await end.press('Enter');
  await expect(page.getByText('结束日期不能早于开始日期，请修正')).toBeVisible();
  expect(rowsRequests.length).toBe(beforeCount);

  await page.getByRole('tab', { name: '通知与日志' }).click();
  await expect(page.getByText(/仅代表站内投递记录/)).toBeVisible();
  await expect(page.getByText('失败原因：RuntimeError')).toBeVisible();
  await page.getByRole('button', { name: '补发通知' }).click();
  await expect(page.getByText(/通知已补发（累计投递 2 次，未重复触发业务动作）/)).toBeVisible();
  expect(getRetryCalled()).toBe(1);
  expect(errors).toEqual([]);
});

test('HXFP-020/027: incompatible batch selection shows adjust prompt and permission revocation clears open modal & detail', async ({
  page,
}) => {
  const { errors } = await setupSchedulingMocks(page);
  let revoked = false;
  await page.route('**/api/v1/annotation-projects/scheduling/workspace', (route) =>
    route.fulfill({
      json: {
        projects: revoked
          ? []
          : [
              {
                id: 11,
                name: '图像项目',
                project_code: 'P11',
                pm_id: 2,
                pm_name: 'PM甲',
                actions: ['release', 'request', 'confirm', 'rest'],
                eligible_target: true,
                current: true,
              },
            ],
        can_handle_assigned: false,
        fulltime: revoked ? 0 : 1,
        interns: revoked ? 0 : 1,
        confirm: 0,
        reviews: 0,
        todo_confirm: 0,
        backfill: 0,
        returns: 0,
        coordination: 0,
      },
    }),
  );
  await page.route('**/api/v1/annotation-projects/scheduling/rows**', (route) =>
    route.fulfill({
      json: revoked
        ? { total: 0, scope_total: 0, items: [] }
        : {
            total: 2,
            scope_total: 2,
            items: [
              {
                key: 'p:11:7',
                person_id: 7,
                name: '林宁',
                employee_no: 'E007',
                project_id: 11,
                project_name: '图像项目',
                manager_id: 2,
                manager_name: 'PM甲',
                classification: 'FULL_TIME',
                classification_reason: '',
                relation: 'OWN',
                kind: 'PERSON',
                status: 'UNPUBLISHED',
                starts_on: null,
                ends_on: null,
                version: 1,
                actions: ['publish'],
                actor_name: '',
                authorizer_name: '',
                historical: false,
                recorded_at: '',
                reason: '',
                overdue: false,
              },
              {
                key: 'p:11:8',
                person_id: 8,
                name: '周实习',
                employee_no: 'I008',
                project_id: 11,
                project_name: '图像项目',
                manager_id: 2,
                manager_name: 'PM甲',
                classification: 'INTERN',
                classification_reason: '',
                relation: 'OWN',
                kind: 'PERSON',
                status: '',
                starts_on: null,
                ends_on: null,
                version: 1,
                actions: ['rest'],
                actor_name: '',
                authorizer_name: '',
                historical: false,
                recorded_at: '',
                reason: '',
                overdue: false,
              },
            ],
          },
    }),
  );

  await page.goto('/project-people');
  await expect(page.getByText('林宁')).toBeVisible();
  await expect(page.getByText('周实习')).toBeVisible();

  // HXFP-020: 混选全职与实习生 -> 批量按钮全部禁用并提示调整选择
  const checkboxes = page.getByRole('checkbox');
  await checkboxes.nth(1).check();
  await checkboxes.nth(2).check();
  await expect(
    page.getByText('当前所选对象类型不兼容或无共同可执行动作，请调整选择'),
  ).toBeVisible();
  await expect(page.getByRole('button', { name: '批量设置预计释放' })).toBeDisabled();
  await expect(page.getByRole('button', { name: '批量安排调休' })).toBeDisabled();

  // HXFP-027: 打开人员详情抽屉与办理弹窗后权限变更 -> 关闭弹窗、清空旧详情与人员敏感字段并重新读取工作区
  await page.getByRole('button', { name: '详情' }).first().click();
  await expect(page.getByText('业务编号')).toBeVisible();
  await page.getByRole('button', { name: '设置预计释放' }).last().click();
  await expect(page.getByRole('button', { name: '确认办理' })).toBeVisible();

  revoked = true;
  await page.evaluate(() => window.dispatchEvent(new Event('erp:permissions-changed')));

  await expect(page.getByRole('button', { name: '确认办理' })).toBeHidden();
  await expect(page.getByText('业务编号')).toBeHidden();
  await expect(page.getByText('林宁')).toBeHidden();
  await expect(page.getByText('当前范围没有可查看人员')).toBeVisible();
  expect(errors).toEqual([]);
});
