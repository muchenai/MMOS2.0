import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));

test("organization preview, confirmation and partial-failure retry stay permission-gated", async ({ browser }) => {
  const outsider = await browser.newContext({ storageState: identities.outsider.storage });
  const outsiderPage = await outsider.newPage();
  await outsiderPage.goto("/organization/sync");
  await expect(outsiderPage.getByText("同步中心", { exact: true })).toHaveCount(0);
  await outsider.close();

  const context = await browser.newContext({ storageState: identities.org_admin.storage });
  const page = await context.newPage();
  let batchStatus = "PARTIAL";
  await page.route("**/api/v1/integrations/feishu/organization/push/preview", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      batch_id: 42, version: "preview-v1", status: "PREVIEWED",
      counts: { departments: 1, people: 1 }, conflicts: [],
    }) }),
  );
  await page.route("**/api/v1/integrations/feishu/organization/push/confirm", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      batch_id: 42, status: "PENDING",
    }) }),
  );
  await page.route("**/api/v1/integrations/feishu/organization/batches/42", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      batch_id: 42, direction: "PUSH", status: batchStatus,
      counts: { departments: 1, people: 1 }, conflicts: [],
      items: [{ id: 1, kind: "PERSON", internal_id: 7, status: "FAILED",
        error_code: "feishu_unavailable", attempt_count: 5 }],
    }) }),
  );
  await page.route("**/api/v1/integrations/feishu/organization/batches/42/retry", (route) => {
    batchStatus = "PENDING";
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      batch_id: 42, status: "PENDING",
    }) });
  });
  await page.goto("/organization/sync");
  await page.getByRole("button", { name: "预览待同步变更" }).click();
  await expect(page.getByText("批次 42 · ERP 回写")).toBeVisible();
  await page.getByRole("button", { name: "确认同步" }).click();
  await page.getByRole("button", { name: /确\s*定/ }).last().click();
  await expect(page.getByText("feishu_unavailable")).toBeVisible();
  await page.getByRole("button", { name: "重试失败项" }).click();
  await expect(page.getByText("批次 42 · PUSH · PENDING")).toBeVisible();
  await context.close();
});
