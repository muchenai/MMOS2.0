import { expect, test } from "@playwright/test";

for (const signing of [true, false]) test(`quote submission includes required signing: ${signing}`, async ({ page }) => {
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/v1/**", async route => {
    if (route.request().url().endsWith("/integrations/files")) return route.fulfill({ json: { file_id: 73, original_name: "signing.pdf", purpose: "SIGNING", size: 3, content_type: "application/pdf" } });
    requests.push(route.request().postDataJSON());
    return route.fulfill({ json: { quote_id: 21, status: "SUCCEEDED" } });
  });
  await page.goto(`/src/test/browser/quotation-signing.html?signing=${signing ? "yes" : "no"}`);
  await page.getByLabel("计价方式", { exact: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: /^计件$/ }).click();
  await page.getByLabel("单价", { exact: true }).fill("2.5");
  if (signing) {
    await page.getByRole("button", { name: "提交项目报价", exact: true }).click();
    await expect(page.getByText("请上传签单凭证", { exact: true })).toBeVisible();
    expect(requests).toHaveLength(0);
    await page.getByLabel("确认结果", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: /^已确认$/ }).click();
    const at = page.getByLabel("确认时间（北京时间）", { exact: true });
    await at.fill("2026-10-26 10:30"); await at.press("Enter"); await at.press("Tab");
    await page.getByRole("group", { name: "签单状态" }).getByLabel("上传受控文件").setInputFiles({ name: "signing.pdf", mimeType: "application/pdf", buffer: Buffer.from("pdf") });
    await expect(page.getByRole("link", { name: "signing.pdf" })).toBeVisible();
  } else await expect(page.getByLabel("确认结果")).toHaveCount(0);
  await page.getByRole("button", { name: "提交项目报价", exact: true }).click();
  await expect(page.getByText("已保存报价")).toBeVisible();
  expect(requests).toHaveLength(1);
  expect(requests[0]).toMatchObject({ submit: true, unit_price: "2.5" });
  if (signing) expect(requests[0]).toMatchObject({ signing_confirmation_result: "CONFIRMED", signing_confirmed_at: "2026-10-26T10:30:00+08:00", signing_file_id: 73 });
});
