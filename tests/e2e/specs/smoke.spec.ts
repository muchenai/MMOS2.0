import { expect, test } from "@playwright/test";

test("loads the MMOS shell", async ({ page }, testInfo) => {
  await page.goto("/");
  await expect(page).toHaveTitle("MMOS");
  await expect(
    page.getByRole("heading", { name: "MMOS" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("button", { name: "使用飞书登录" })
      .or(page.getByText("飞书登录暂未开放")),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "重新检查登录状态" }),
  ).toHaveCount(0);
  await expect(page.getByText("正在检查登录状态")).toHaveCount(0);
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

test("development proxy preserves the browser origin for CSRF-protected writes", async ({ request, baseURL }) => {
  const origin = new URL(baseURL!).origin;
  const session = await request.get("/api/v1/iam/session");
  expect(session.status()).toBe(200);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "erp_csrftoken",
  );
  expect(csrf).toBeDefined();

  const rejected = await request.post("/api/v1/annotation-projects/requirements", {
    data: {},
    headers: { Origin: origin },
  });
  expect(rejected.status()).toBe(403);

  const acceptedByCsrf = await request.post("/api/v1/annotation-projects/requirements", {
    data: {},
    headers: { Origin: origin, "X-CSRFToken": csrf!.value },
  });
  // This anonymous request must reach authentication, without creating a requirement.
  expect(acceptedByCsrf.status()).toBe(401);
});

// 页面交互使用明确的合成会话；不把此测试当作真实飞书授权成功。
test("authorized layout navigates and logs out", async ({ page }, testInfo) => {
  await page.route(/\/api\/v1\/(approvals\/todos\/count|annotation-projects\/notifications\/unread-count)$/, (route) =>
    route.fulfill({ json: { count: 0 } }),
  );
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
  await page.route("**/api/v1/annotation-projects/operations/capabilities", route =>
    route.fulfill({ json: { can_view: false, can_view_cash: false } }),
  );
  // This layout-only fixture must agree with its synthetic auth session.
  // Real capability/permission behavior is covered by test:e2e:project.
  await page.route("**/api/v1/annotation-projects/capabilities", (route) =>
    route.fulfill({
      json: {
        permissions_mode: "LEGACY", operations: {},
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
  await expect(page.getByRole("navigation", { name: "当前位置" }).getByText("工作台", { exact: true })).toBeVisible();
  await expect(page.locator(".erp-brand").getByRole("img", { name: "MMOS" })).toBeVisible();
  await expect(page.getByText("项目中心")).toBeVisible();
  await page.getByText("项目中心").click();
  await expect(
    page.getByRole("menuitem", { name: "项目主库" }),
  ).toBeVisible();
  // The content stays transparent so the approved, non-interactive canvas shows
  // through; the shell retains the same pearl-blue solid fallback beneath it.
  await expect(page.locator(".erp-content")).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  await expect(page.locator(".erp-shell")).toHaveCSS("background-color", "rgb(244, 248, 254)");
  const atmosphere = page.locator(".erp-atmosphere");
  await expect(atmosphere).toBeVisible();
  await expect(atmosphere).toHaveCSS("background-image", /radial-gradient/);
  await expect(atmosphere).toHaveAttribute("aria-hidden", "true");
  await expect(atmosphere).toHaveCSS("pointer-events", "none");
  await page.screenshot({
    path: testInfo.outputPath("workspace.png"),
    fullPage: true,
  });
  const personalMenu = page.getByRole("button", { name: "测试员工的个人菜单" });
  await personalMenu.hover();
  await expect(page.getByRole("menuitem", { name: "个人中心" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "我的设置" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("personal-menu.png") });
  await page.getByRole("menuitem", { name: "个人中心" }).click();
  await expect(page.getByRole("heading", { name: "我的账号" })).toBeVisible();
  await expect(page.getByText("E001")).toBeVisible();
  await personalMenu.hover();
  await page.getByRole("menuitem", { name: "我的设置" }).click();
  await expect(page.getByRole("heading", { name: "我的设置" })).toBeVisible();
  await expect(page.getByText("暂无可配置的个人设置")).toBeVisible();
  await personalMenu.focus();
  await personalMenu.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "个人中心" })).toBeVisible();
  await page.keyboard.press("Escape");
  if (!(await page.getByRole("menuitem", { name: "我的账号" }).isVisible())) {
    await page.getByText("账号与系统").click();
  }
  await page.getByRole("menuitem", { name: "我的账号" }).click();
  await expect(page.getByText("E001")).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "系统说明" })).toHaveCount(0);
  await personalMenu.hover();
  await page.getByRole("menuitem", { name: "退出登录" }).click();
  await expect(
    page.getByRole("button", { name: "使用飞书登录" }),
  ).toBeVisible();
  await expect(page.getByText("测试员工")).not.toBeVisible();
});

test("mobile shell and unauthorized audit route", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/v1/annotation-projects/operations/capabilities", (route) =>
    route.fulfill({ json: { can_view: false, can_view_cash: false } }),
  );
  await page.route(/\/api\/v1\/(approvals\/todos\/count|annotation-projects\/notifications\/unread-count)$/, (route) =>
    route.fulfill({ json: { count: 0 } }),
  );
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
        permissions_mode: "LEGACY", operations: {},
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
  await drawer.getByText("账号与系统").click();
  await drawer.getByRole("menuitem", { name: "我的账号" }).click();
  await expect(page.getByText("E001")).toBeVisible();
  await expect(drawer).not.toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});
