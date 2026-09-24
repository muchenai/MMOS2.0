import { expect, test } from "@playwright/test";

test("loads the ERP shell", async ({ page }, testInfo) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "MMOS 2.0" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "重新检查登录状态" }),
  ).toBeVisible();
  await expect(page.getByText("登录服务暂时不可用")).not.toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("login.png"),
    fullPage: true,
  });
});

test("real anonymous API denies protected access", async ({ request }) => {
  const session = await request.get("/api/v1/iam/session");
  expect(session.status()).toBe(200);
  expect((await session.json()).authenticated).toBe(false);
  expect((await request.get("/api/v1/assistant/health")).status()).toBe(401);
  expect((await request.get("/api/v1/audit/security-events")).status()).toBe(
    401,
  );
});

// 页面交互使用明确的合成会话；不把此测试当作真实飞书授权成功。
test("authorized layout navigates and logs out", async ({ page }, testInfo) => {
  await page.route("**/api/v1/iam/session", (route) =>
    route.fulfill({
      json: {
        authenticated: true,
        configured: true,
        sso_enabled: true,
        user: {
          id: 1,
          display_name: "测试员工",
          employee_no: "E001",
          permissions: [],
        },
      },
    }),
  );
  await page.route("**/api/v1/iam/logout", (route) =>
    route.fulfill({ json: { ok: true } }),
  );
  // This layout-only fixture must agree with its synthetic auth session.
  // Real capability/permission behavior is covered by test:e2e:project.
  await page.route("**/api/v1/annotation-projects/capabilities", (route) =>
    route.fulfill({
      json: {
        can_view_projects: true,
        can_edit_projects: true,
        manage_all_projects: true,
        manage_customers: false,
        manage_people: false,
        manage_person_links: false,
        person_id: null,
      },
    }),
  );
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "工作台" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "项目", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "项目主库" })).toBeVisible();
  await expect
    .poll(() =>
      page
        .locator(".erp-content")
        .evaluate((element) => getComputedStyle(element).backgroundColor),
    )
    .toBe("rgb(247, 248, 252)");
  await page.screenshot({
    path: testInfo.outputPath("workspace.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "系统", exact: true }).click();
  await page.getByRole("button", { name: "我的账号" }).click();
  await expect(page.getByText("E001")).toBeVisible();
  await page.getByRole("button", { name: "系统说明" }).click();
  await expect(
    page.getByText("为单人开发收敛的企业经营管理 ERP"),
  ).toBeVisible();
  await page.getByRole("button", { name: /退出/ }).click();
  await expect(
    page.getByRole("button", { name: "使用飞书登录" }),
  ).toBeVisible();
  await expect(page.getByText("测试员工")).not.toBeVisible();
});

test("mobile shell and unauthorized audit route", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/v1/iam/session", (route) =>
    route.fulfill({
      json: {
        authenticated: true,
        configured: true,
        sso_enabled: true,
        user: {
          id: 1,
          display_name: "测试员工",
          employee_no: "E001",
          permissions: [],
        },
      },
    }),
  );
  await page.route("**/api/v1/annotation-projects/capabilities", (route) =>
    route.fulfill({
      json: {
        can_view_projects: false,
        can_edit_projects: false,
        manage_all_projects: false,
        manage_customers: false,
        manage_people: false,
        manage_person_links: false,
        person_id: null,
      },
    }),
  );
  await page.goto("/audit");
  await expect(page.getByText("对象不存在或当前账号无权访问")).toBeVisible();
  await page.goto("/");
  await page.getByRole("button", { name: "打开导航" }).click();
  const drawer = page.locator(".erp-mobile-navigation");
  await expect(drawer).toBeVisible();
  await drawer.getByRole("button", { name: "系统", exact: true }).click();
  await drawer.getByRole("button", { name: "我的账号" }).click();
  await expect(page.getByText("E001")).toBeVisible();
  await expect(drawer).not.toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});
