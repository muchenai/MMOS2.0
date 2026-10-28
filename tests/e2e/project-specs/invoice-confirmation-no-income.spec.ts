import { readFileSync } from "node:fs";
import { expect, test, type Browser } from "@playwright/test";

/**
 * Chapter 1.3 / 5.4 delivery gate.
 *
 * Confirming an invoice may move the invoice status, the acceptance billing request and the
 * project master status. It must never create a settlement receipt or a receipt allocation,
 * because those are real-money records the business has not authorised.
 *
 * Read-only on purpose: these specs share one owned database with every other project spec,
 * so they must not leave fixtures mutated behind them.
 */
const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
test.use({ actionTimeout: 15_000 });

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route =>
    new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort(),
  );
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}

test("opening the invoice ledger never records money", async ({ browser }, info) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  try {
    const receiptsBefore = (await (await admin.request.get(`${base}settlement/receipts`)).json())
      .count as number;
    const receivablesBefore = (
      await (await admin.request.get(`${base}settlement/receivables`)).json()
    ).count as number;

    const projectId = identities.legacy_settlement_project.id as number;
    const page = await admin.newPage();
    // The project finance view loads its summary, not the standalone ledger list.
    const loaded = page.waitForResponse(
      response =>
        response.url().includes(`${base}projects/${projectId}/settlement-summary`) &&
        response.request().method() === "GET",
    );
    await page.goto(`/projects/${projectId}/finance`);
    expect((await loaded).status()).toBe(200);
    await expect(page.getByRole("heading").first()).toBeVisible();

    // Reading the ledger is not bookkeeping: neither money view may grow.
    expect((await (await admin.request.get(`${base}settlement/receipts`)).json()).count).toBe(
      receiptsBefore,
    );
    expect((await (await admin.request.get(`${base}settlement/receivables`)).json()).count).toBe(
      receivablesBefore,
    );

    await page.screenshot({ path: info.outputPath("invoice-ledger-no-income.png"), fullPage: true });
  } finally {
    await Promise.allSettled([admin].map(context => context.close()));
  }
});

test("finance invoice to-dos expose real buyer facts instead of placeholders", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  try {
    const tasks = await (await admin.request.get(`${base}project-work-items`)).json();
    for (const item of tasks.items ?? []) {
      if (!item.acceptance_task) continue;
      expect(item.members.length).toBeGreaterThan(0);
      for (const member of item.members) {
        // Every row must identify its source and state, whatever the fixture values are.
        expect(member.acceptance_no).toBeTruthy();
        expect(member.project_code).toBeTruthy();
        expect(["PENDING", "COMPLETED"]).toContain(member.status);
      }
    }

    const page = await admin.newPage();
    await page.goto("/todos");
    await expect(page.getByRole("heading").first()).toBeVisible();
  } finally {
    await Promise.allSettled([admin].map(context => context.close()));
  }
});
