import { expect, test } from "@playwright/test";

for (const signing of [true, false]) test(`quote submission is independent of signing requirement: ${signing}`, async ({ page }) => {
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/v1/**", async route => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({ json: { quote_id: 21, status: "SUCCEEDED" } });
  });
  await page.goto(`/src/test/browser/quotation-signing.html?signing=${signing ? "yes" : "no"}`);
  await page.getByLabel("计价方式", { exact: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: /^计件$/ }).click();
  await page.getByLabel("单价", { exact: true }).fill("2.5");
  await expect(page.getByLabel("确认时间（北京时间）")).toHaveCount(0);
  await page.getByRole("button", { name: "提交项目报价", exact: true }).click();
  await expect(page.getByText("已保存报价")).toBeVisible();
  expect(requests).toHaveLength(1);
  expect(requests[0]).toMatchObject({ submit: true, unit_price: "2.5" });
  for (const field of ["signing_file_id", "signing_confirmed_at", "signing_confirmation_result", "aidp_project_id", "aidp_subproject_id"])
    expect(requests[0]).not.toHaveProperty(field);
});
