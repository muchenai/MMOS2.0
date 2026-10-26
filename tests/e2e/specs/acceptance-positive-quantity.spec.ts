import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities } from "../../../apps/web-admin/src/test/fixtures";

test("acceptance quantity blocks nonpositive values and preserves decimal precision", async ({ page }) => {
  const guard = await pearlBlueApi(page);
  const writes: Record<string, unknown>[] = [];
  const batch = {
    acceptance_id: 5, project_id: 12, project_code: "SYNTH-12", project_name: "合成数据量校验",
    workflow_version: 2, flow_revision: 7, version: 1, sequence: 1, title: "合成验收",
    delivery_scope: "", amount: "0.00", status: "DRAFT", is_final: false, submission_number: 0,
    period_start: "2026-10-01", period_end: "2026-10-07", quantity_description: "100 条",
    evidence_file_id: null, acceptance_file_id: null, acceptance_url: "", remarks: "",
    can_edit: true, can_submit: false, can_review: false, revisions: [], source: {},
  };
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/capabilities") && route.request().method() === "GET") return route.fulfill({ json: {
      ...legacyCapabilities, permissions_mode: "GRANULAR", operations: {
        "annotation.view_project": true, "annotation.view_acceptance": true, "annotation.edit_acceptance": true,
      },
    } });
    if (path === "/api/v1/annotation-projects/acceptances" && route.request().method() === "GET") return route.fulfill({ json: { count: 1, items: [batch], summary: { DRAFT: 1 } } });
    if (["/api/v1/annotation-projects/options/projects", "/api/v1/annotation-projects/projects"].includes(path) && route.request().method() === "GET") return route.fulfill({ json: { count: 0, items: [] } });
    if (path === "/api/v1/annotation-projects/acceptances/5") {
      if (route.request().method() === "GET") return route.fulfill({ json: batch });
      if (route.request().method() === "PATCH") {
        const body = route.request().postDataJSON();
        writes.push(body);
        return route.fulfill({ json: { ...batch, ...body, version: 2 } });
      }
    }
    return route.fallback();
  });
  await page.goto("/acceptances");
  await page.getByRole("button", { name: "编辑批次", exact: true }).click();
  const dialog = page.getByRole("dialog");
  const quantity = dialog.getByLabel("验收数据量", { exact: true });
  await expect(quantity).toHaveValue("100 条");
  for (const value of ["-1", "0", "0.00", "-0.5", "100 条"]) {
    await quantity.fill(value);
    await dialog.getByRole("button", { name: "保存草稿", exact: true }).click();
    await expect(dialog.getByText("验收数据量必须是大于 0 的数字", { exact: true })).toBeVisible();
    expect(writes).toHaveLength(0);
  }
  await quantity.fill("0.00000000000001");
  await dialog.getByRole("button", { name: "保存草稿", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1);
  expect(writes[0].quantity_description).toBe("0.00000000000001");
  expect(writes[0].amount).toBe("0.00");
  expect(guard.unexpected).toEqual([]);
  expect(guard.errors).toEqual([]);
});
