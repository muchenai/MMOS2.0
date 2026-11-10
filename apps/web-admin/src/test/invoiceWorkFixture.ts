import { fullFinanceAccess } from "./financeFixtures";
import type { Schema } from "../features/projects/api";

export const invoiceWorkFixture: Schema["ProjectWorkItemOut"] = {
  field_access: fullFinanceAccess("invoice"),
  id: 9, project_id: 7, project_code: "P7", project_name: "验收项目", kind: "ACCEPTANCE_BILLING_FINANCE",
  title: "验收开票 · SYSTEM-A1", status: "OPEN", created_at: "2026-10-23T10:00:00+08:00", completed_at: null,
  target_url: "/invoices?billing_request_id=5", audience: "FINANCE", acceptance_task: true, error_code: "",
  customer_id: 3, total_amount: "100.00", current_target_total_amount: "80.00", member_count: 1,
  members: [{ field_access: fullFinanceAccess("invoice"), billing_request_id: 5, batch_id: 8, project_code: "P7", project_name: "验收项目", acceptance_no: "SYSTEM-A1", amount: "100.00", current_target_amount: "80.00", customer_name: "客户简称", customer_full_name: "客户全名", taxpayer_id: "TAX-1", invoice_project_name: "服务项目", tax_classification_code: "00123", invoice_serial_number: "SERIAL-ONE", invoice_type: "普通发票", is_tax_inclusive: false, ocr_remark: "OCR-A1", quantity: "0.0000", unit_price: "20.0000", tax_rate: "0.00", pm_name: "张三", status: "PENDING" }],
};
