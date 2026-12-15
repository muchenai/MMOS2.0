import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";

test("work avatars load from the current session and fall back for an unavailable person image", async ({ page }) => {
  const control = await pearlBlueApi(page);
  const avatar = "/api/v1/iam/avatar/" + "a".repeat(64);
  await page.route("**/api/v1/iam/session", route => route.fulfill({ json: {
    authenticated: true, configured: true, sso_enabled: true,
    user: { id: 12, display_name: "甲员工", employee_no: "SYNTH-12", permissions: [], avatar_url: avatar },
  } }));
  await page.route("**/api/v1/iam/avatar/**", route => {
    if (new URL(route.request().url()).searchParams.has("person_id")) {
      return route.fulfill({ status: 404 });
    }
    return route.fulfill({
      contentType: "image/png",
      body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=", "base64"),
    });
  });
  await page.route(/\/api\/v1\/hr\/people(\?|$)/, route => route.fulfill({ json: {
    count: 1, items: [{
      person_id: 7, name: "乙员工", employee_no: "SYNTH-7", status: "ACTIVE",
      employment_status: "EMPLOYED", avatar_url: avatar + "?person_id=7",
    }],
  } }));

  await page.goto("/people");
  const menu = page.getByRole("button", { name: "甲员工的个人菜单" });
  await expect(menu.locator("img")).toHaveJSProperty("naturalWidth", 1);
  const row = page.getByRole("row").filter({ hasText: "乙员工" }).first();
  await expect(row.locator(".erp-person-avatar")).toHaveText("乙");
  await menu.click();
  await page.getByRole("menuitem", { name: "个人中心" }).click();
  await expect(page.getByRole("heading", { name: "我的账号" })).toBeVisible();
  const image = page.locator(".ant-descriptions .erp-person-avatar img");
  await expect(image).toHaveAttribute("src", avatar);
  await expect(image).toHaveJSProperty("naturalWidth", 1);
  expect(control.errors).toEqual([]);
  expect(control.unexpected).toEqual([]);
});
