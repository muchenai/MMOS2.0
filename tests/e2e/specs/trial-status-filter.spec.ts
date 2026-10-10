import { expect, test } from "@playwright/test";

test("trial status filters request the server, reset pagination and leave retrospective actions usable", async ({ page }) => {
  const statuses = ["IN_PROGRESS", "RETROSPECTIVE", "SUCCEEDED", "FAILED"];
  const rows = Array.from({ length: 21 }, (_, index) => ({
    trial_id: index + 1, project_id: index + 1,
    project_code: `FILTER-${index + 1}`, project_name: `筛选测试项目-${index + 1}`,
    status: index < 18 ? "IN_PROGRESS" : statuses[index - 17],
    project_status: "TRIAL", result: "", version: 1,
    started_at: "2026-10-09T00:00:00Z", updated_at: "2026-10-09T00:00:00Z",
    can_record_result: false, can_complete_retrospective: index === 18,
    failure_reason: "", retrospective_content: "", material_url: "",
  }));
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    let json: unknown;
    if (url.pathname.endsWith("/iam/session")) json = {
      authenticated: true, configured: true, sso_enabled: true,
      user: { id: 7, display_name: "测试 PM", employee_no: "E007", permissions: [] },
    };
    else if (url.pathname.endsWith("/capabilities")) json = {
      permissions_mode: "LEGACY", operations: {},
      can_view_projects: true, can_edit_projects: false, manage_all_projects: false,
      can_direct_create_project: false, manage_customers: false, manage_people: false,
      manage_person_links: false, person_id: 7,
    };
    else if (url.pathname.endsWith("/todos/count")) json = { count: 0 };
    else if (url.pathname.endsWith("/trials/summary")) json = {
      in_progress: 18, retrospective: 1, succeeded: 1, failed: 1,
    };
    else if (url.pathname.endsWith("/annotation-projects/trials")) {
      const status = url.searchParams.get("status");
      const filtered = rows.filter((row) => !status || row.status === status);
      const offset = Number(url.searchParams.get("offset"));
      const limit = Number(url.searchParams.get("limit"));
      json = { count: filtered.length, items: filtered.slice(offset, offset + limit) };
    } else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  const nextListRequest = (status: string | null, offset: number) => page.waitForRequest((request) => {
    const url = new URL(request.url());
    return url.pathname.endsWith("/annotation-projects/trials") &&
      url.searchParams.get("status") === status &&
      url.searchParams.get("offset") === String(offset) && url.searchParams.get("limit") === "20";
  });
  await page.goto("/trials");
  await expect(page.getByRole("button", { name: "筛选测试项目-1", exact: true })).toBeVisible();
  const next = nextListRequest(null, 20);
  await page.getByRole("listitem", { name: "2", exact: true }).click();
  await next;
  await expect(page.getByRole("button", { name: "筛选测试项目-21", exact: true })).toBeVisible();

  const labels = ["试标中", "复盘中", "试标成功", "试标失败"];
  for (const index of [2, 0, 1, 3]) {
    await page.getByRole("combobox", { name: "试标状态" }).click();
    const filteredRequest = nextListRequest(statuses[index], 0);
    await page.getByRole("option", { name: labels[index], exact: true }).click();
    await filteredRequest;
    const expected = rows.filter((row) => row.status === statuses[index]);
    await expect(page.locator("tbody tr.ant-table-row")).toHaveCount(expected.length);
    for (const row of expected)
      await expect(page.getByRole("button", { name: row.project_name, exact: true })).toBeVisible();
    if (index === 1) {
      await page.getByRole("button", { name: "提交失败复盘", exact: true }).click();
      await expect(page.getByRole("dialog", { name: "提交失败复盘" })).toBeVisible();
      await page.getByRole("dialog", { name: "提交失败复盘" }).getByRole("button", { name: "关闭", exact: true }).click();
    }
  }
  const cleared = nextListRequest(null, 0);
  await page.getByRole("button", { name: "清除条件" }).click();
  await cleared;
  await expect(page.locator("tbody tr.ant-table-row")).toHaveCount(20);
  await expect(page.getByRole("button", { name: "筛选测试项目-1", exact: true })).toBeVisible();
});
