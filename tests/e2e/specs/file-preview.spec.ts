import { expect, test, type Page } from "@playwright/test";
import { EMPTY_CAPABILITIES } from "../../../apps/web-admin/src/features/projects/permissions";

function pdfFixture() {
  const content =
    "BT /F1 24 Tf 60 760 Td (MMOS - Synthetic invoice) Tj 0 -48 Td /F1 14 Tf (Invoice: TEST-2026-001) Tj 0 -28 Td (Amount: CNY 12,000.00) Tj 0 -28 Td (For preview testing only) Tj ET";
  const chinese =
    "BT /F2 26 Tf 60 760 Td <4E2D658765876863988489C8> Tj 0 -48 Td <9A8C65367ED3679CFF1A901A8FC7> Tj ET";
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R 9 0 R] /Count 2 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
    "<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [7 0 R] >>",
    "<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> /FontDescriptor 8 0 R /DW 1000 >>",
    "<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 /FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 900 /Descent -200 /CapHeight 700 /StemV 80 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F2 6 0 R >> >> /Contents 10 0 R >>",
    `<< /Length ${chinese.length} >>\nstream\n${chinese}\nendstream`,
  ];
  let text = "%PDF-1.4\n";
  const offsets = [0];
  objects.forEach((object, index) => {
    offsets.push(text.length);
    text += `${index + 1} 0 obj\n${object}\nendobj\n`;
  });
  const start = text.length;
  text += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets
    .slice(1)
    .map((offset) => `${String(offset).padStart(10, "0")} 00000 n \n`)
    .join(
      "",
    )}trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${start}\n%%EOF`;
  return Buffer.from(text);
}
async function install(
  page: Page,
  kind: "image" | "pdf" | "unsupported" | "denied",
) {
  const unexpected: string[] = [],
    requests: string[] = [],
    downloads: string[] = [],
    errors: string[] = [];
  page.on("download", (download) =>
    downloads.push(download.suggestedFilename()),
  );
  page.on("pageerror", (error) => errors.push(error.message));
  const png = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 900;
    canvas.height = 1200;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "white";
    context.fillRect(0, 0, 900, 1200);
    context.fillStyle = "#23304b";
    context.font = "bold 36px sans-serif";
    context.fillText("MMOS · 验收依据", 60, 90);
    context.font = "24px sans-serif";
    [
      "合成演示文件",
      "项目    多语种数据质量评测",
      "验收周期    2026-10-01 至 2026-10-31",
      "交付数量    12,000 条",
      "验收结论    通过",
    ].forEach((line, index) => {
      context.fillStyle = "#edf2f8";
      context.fillRect(50, 150 + index * 100, 800, 80);
      context.fillStyle = "#23304b";
      context.fillText(line, 70, 200 + index * 100);
    });
    context.fillStyle = "#68748a";
    context.font = "20px sans-serif";
    context.fillText("仅用于预览交互验证", 60, 1120);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  const content = kind === "image" ? Buffer.from(png, "base64") : pdfFixture();
  const name =
    kind === "image"
      ? "验收依据.png"
      : kind === "unsupported"
        ? "利润测算.xlsx"
        : "发票.pdf";
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) return route.continue();
    requests.push(path);
    if (route.request().method() !== "GET") {
      unexpected.push(path);
      return route.fulfill({ status: 405, json: {} });
    }
    const responses: Record<string, unknown> = {
      "/api/v1/iam/session": {
        authenticated: true,
        configured: true,
        user: {
          id: 1,
          display_name: "预览验证",
          employee_no: "TEST-001",
          permissions: [],
        },
      },
      "/api/v1/annotation-projects/capabilities": {
        ...EMPTY_CAPABILITIES,
        permissions_mode: "GRANULAR",
        finance_access: true,
        operations: {
          "annotation.view_settlement_invoice": true,
          "annotation.view_project": true,
        },
      },
      "/api/v1/approvals/todos/count": { count: 0 },
      "/api/v1/annotation-projects/notifications/unread-count": { count: 0 },
      "/api/v1/annotation-projects/settlement/invoices/9": {
        id: 9,
        version: 1,
        invoice_no: "TEST-2026-001",
        project_name: "多语种数据质量评测",
        amount: "12000.00",
        currency: "CNY",
        status: "ISSUED",
        issued_on: "2026-11-05",
        field_access: { invoice_file: { read: "full", editable: false, exportable: true } },
        invoice_file_id: 42,
        invoice_file_name: name,
        invoice_type: "专票",
        invoice_serial_number: "TEST-001",
        quantity: "12000",
        unit_price: "1.00",
        is_tax_inclusive: true,
        tax_rate: "6",
        net_amount: "11320.75",
        tax_amount: "679.25",
        confirmed_by_name: "合成财务",
        can_reverse: false,
        can_record_receipt: false,
        can_view_receipts: false,
        allocations: [],
      },
      "/api/v1/integrations/files/42/info": {
        name,
        size: content.length,
        content_type: kind === "image" ? "image/png" : "application/pdf",
        preview_kind:
          kind === "unsupported"
            ? "unsupported"
            : kind === "image"
              ? "image"
              : "pdf",
      },
    };
    if (path.endsWith("/42/preview"))
      return kind === "denied"
        ? route.fulfill({ status: 403, json: { detail: "forbidden" } })
        : route.fulfill({
            contentType: kind === "image" ? "image/png" : "application/pdf",
            body: content,
          });
    if (!(path in responses)) unexpected.push(path);
    return route.fulfill({
      status: path in responses ? 200 : 404,
      json: responses[path] || {},
    });
  });
  return { name, requests, unexpected, downloads, errors };
}
for (const width of [1440, 390])
  test(`image preview stays in the business page at ${width}px`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width, height: 960 });
    const fixture = await install(page, "image");
    await page.goto("/invoices/9");
    await page.getByRole("button", { name: fixture.name, exact: true }).click();
    const image = page.getByRole("img", { name: fixture.name, exact: true });
    await expect(image).toBeVisible();
    await expect
      .poll(() =>
        image.evaluate((element) => (element as HTMLImageElement).naturalWidth),
      )
      .toBe(900);
    await expect(page.locator(".ant-modal")).not.toHaveClass(
      /ant-zoom-(appear|enter)/,
    );
    await page.screenshot({
      path: testInfo.outputPath(`image-${width}.png`),
      animations: "disabled",
      fullPage: false,
    });
    await page.getByRole("button", { name: "放大", exact: true }).click();
    await expect(page.getByText("125%", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "旋转", exact: true }).click();
    await page.getByRole("button", { name: "原始尺寸", exact: true }).click();
    await page.getByRole("button", { name: "适应窗口", exact: true }).click();
    await page.getByRole("button", { name: "全屏", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "退出全屏", exact: true }),
    ).toBeVisible();
    await page.getByRole("button", { name: "关闭", exact: true }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(fixture.downloads).toEqual([]);
    expect(fixture.unexpected).toEqual([]);
    expect(fixture.errors).toEqual([]);
  });
test("PDF preview opens inline and closes on permission revocation", async ({
  page,
}, testInfo) => {
  const fixture = await install(page, "pdf");
  const maps: string[] = [];
  page.on("response", (response) => {
    if (response.url().includes(".bcmap") && response.ok())
      maps.push(response.url());
  });
  await page.goto("/invoices/9");
  await page.getByRole("button", { name: fixture.name, exact: true }).click();
  const canvas = page.getByRole("img", {
    name: "发票.pdf，第 1 页",
    exact: true,
  });
  await expect(canvas).toHaveAttribute("data-rendered", "true");
  await page.getByRole("button", { name: "放大 PDF", exact: true }).click();
  await expect(
    page.getByRole("img", { name: "发票.pdf，第 1 页", exact: true }),
  ).toHaveAttribute("data-rendered", "true");
  await expect(page.locator(".ant-modal")).not.toHaveClass(
    /ant-zoom-(appear|enter)/,
  );
  await page.screenshot({
    path: testInfo.outputPath("pdf-preview.png"),
    animations: "disabled",
    fullPage: false,
  });
  await page.getByRole("button", { name: "下一页", exact: true }).click();
  await expect(
    page.getByRole("img", { name: "发票.pdf，第 2 页", exact: true }),
  ).toHaveAttribute("data-rendered", "true");
  expect(maps.some((url) => url.includes("UniGB-UCS2-H"))).toBe(true);
  await page.screenshot({
    path: testInfo.outputPath("pdf-chinese.png"),
    animations: "disabled",
  });
  await page.getByRole("button", { name: "上一页", exact: true }).click();
  await expect(
    page.getByRole("img", { name: "发票.pdf，第 1 页", exact: true }),
  ).toHaveAttribute("data-rendered", "true");
  await page.evaluate(() =>
    window.dispatchEvent(new Event("erp:permissions-changed")),
  );
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(fixture.downloads).toEqual([]);
  expect(fixture.unexpected).toEqual([]);
});
test("unsupported documents show download while denied previews remove file access", async ({
  page,
}) => {
  const unsupported = await install(page, "unsupported");
  await page.goto("/invoices/9");
  await page
    .getByRole("button", { name: unsupported.name, exact: true })
    .click();
  await expect(
    page.getByText("该文件暂不支持在线预览，可下载原文件查看。", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "下载原文件" })).toBeVisible();
  expect(unsupported.requests.some((path) => path.endsWith("/preview"))).toBe(
    false,
  );
  await page.unrouteAll({ behavior: "wait" });
  const denied = await install(page, "denied");
  await page.goto("/invoices/9");
  await page.getByRole("button", { name: denied.name, exact: true }).click();
  await expect(
    page.getByText("当前无权查看此文件。", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "下载原文件" })).toHaveCount(0);
});
