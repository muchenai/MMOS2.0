import { test, expect } from "@playwright/test";
import { batch, row } from "../fixtures/attendance-preview";
for (const width of [1440, 390]) {
  test(`reread selects the new preview without confirmation at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    let reread = false;
    let confirmed = false;
    await page.route("**/api/v1/**", async route => {
      const path = new URL(route.request().url()).pathname;
      let data: unknown = {};
      if (path.endsWith("/preview")) { expect(route.request().postDataJSON()).toEqual({ version: 4, refresh_source: true }); reread = true; data = { ...batch, id: 9 }; }
      else if (path.endsWith("/confirm")) { confirmed = true; }
      else if (path.endsWith("/rows")) data = { count: 1, items: [{ ...row, can_read: true, values: { wage_days: reread ? "19" : "20" } }] };
      else if (path.endsWith("/9")) data = { ...batch, id: 9, source: { ...batch.source, revision: "r2" } };
      else if (path.endsWith("/3")) data = batch;
      await route.fulfill({ json: data });
    });
    page.on("pageerror", error => console.log("PAGEERROR", error.message));
    page.on("console", message => { if (message.type() === "error") console.log(message.text()); });
    await page.goto("/test/browser/attendance-preview.html");
    await expect(page.getByRole("cell", { name: "20", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "重新读取" }).click();
    await expect(page.getByRole("cell", { name: "19", exact: true })).toBeVisible();
    expect(reread).toBe(true);
    expect(confirmed).toBe(false);
  });
}
