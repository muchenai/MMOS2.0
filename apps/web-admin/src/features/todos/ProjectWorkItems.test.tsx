import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectWorkItems } from "./ProjectWorkItems";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("opens the business object without marking its task done", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 3, project_id: 7, project_name: "待启动项目", kind: "STARTUP_OUTPUT", title: "提交产出表链接", status: "OPEN", created_at: "2026-10-23T10:00:00+08:00", completed_at: null, target_url: "/projects/7" }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><ProjectWorkItems navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("提交产出表链接")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "前往处理" }));
  expect(navigate).toHaveBeenCalledWith("/projects/7");
  expect(screen.getByText("待处理")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "标记完成" })).not.toBeInTheDocument();
});

it("explains why the acceptance handoff needs attention", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 4, project_id: 7, project_name: "项目", kind: "ACCEPTANCE_GROUP_EXCEPTION", title: "验收财务交接异常", status: "OPEN", error_code: "CUSTOMER_INACTIVE", created_at: "2026-10-23T10:00:00+08:00", completed_at: null, target_url: "/acceptance-groups/3" }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><ProjectWorkItems navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("客户已停用，请启用后重试财务交接")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "前往处理" }));
  expect(navigate).toHaveBeenCalledWith("/acceptance-groups/3");
});

it("shows the invoice facts finance needs inline, with pending markers for absent values", async () => {
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [{
        id: 9, project_id: 7, project_name: "验收项目", kind: "ACCEPTANCE_BILLING_FINANCE",
        title: "验收开票 · S000000001", status: "OPEN", created_at: "2026-10-23T10:00:00+08:00",
        completed_at: null, target_url: "/invoices?billing_request_id=5", audience: "FINANCE",
        acceptance_task: true, customer_id: 3, total_amount: "100.00", member_count: 1,
        members: [{
          billing_request_id: 5, batch_id: 8, project_code: "P7", project_name: "验收项目",
          acceptance_no: "S000000001", amount: "100.00", current_target_amount: "100.00",
          customer_name: "客户简称", customer_full_name: "", taxpayer_id: "",
          invoice_project_name: "", tax_classification_code: "", payment_terms_days: null,
          pm_name: "张三", status: "PENDING",
        }],
      }],
    },
    response: new Response(),
  });
  const navigate = vi.fn();
  render(<AppProviders><ProjectWorkItems navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("开票待办")).toBeInTheDocument();
  expect(screen.getByText(/系统验收编号：S000000001/)).toBeInTheDocument();
  expect(screen.getByText(/开票状态：待开票/)).toBeInTheDocument();
  // Absent billing data must never be presented as a real business value.
  expect(screen.getAllByText("待补充").length).toBe(10);
  fireEvent.click(screen.getByRole("button", { name: "前往开票" }));
  expect(navigate).toHaveBeenCalledWith("/invoices?billing_request_id=5");
});

it("describes a completed zero-target item without claiming an invoice was issued", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{
    id: 10, project_id: 7, project_name: "项目", kind: "ACCEPTANCE_BILLING_FINANCE",
    title: "零金额验收", status: "DONE", created_at: "2026-10-23T10:00:00+08:00",
    completed_at: "2026-10-24T10:00:00+08:00", target_url: "/invoices?billing_request_id=5",
    acceptance_task: true, total_amount: "100.00", member_count: 1,
    members: [{ billing_request_id: 5, batch_id: 8, project_code: "P7", project_name: "项目",
      acceptance_no: "S000000001", amount: "100.00", current_target_amount: "0.00",
      customer_name: "客户", pm_name: "张三", status: "COMPLETED" }],
  }] }, response: new Response() });
  render(<AppProviders><ProjectWorkItems navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("无需开票")).toBeInTheDocument();
  expect(screen.getByText("开票状态：无需开票")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "查看事项" })).toBeInTheDocument();
  expect(screen.queryByText("已开票")).not.toBeInTheDocument();
});

it("shows all twelve invoice fields inline and copies only actual values including zero", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  const clipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
  get.mockResolvedValue({ data: { count: 1, items: [{
    id: 11, project_id: 7, project_name: "项目", kind: "ACCEPTANCE_BILLING_FINANCE", title: "完整开票事项", status: "OPEN", created_at: "2026-10-23T10:00:00+08:00", completed_at: null, target_url: "/invoices?billing_request_id=5", acceptance_task: true, total_amount: "100.00", current_target_total_amount: "80.00", member_count: 1,
    members: [{ billing_request_id: 5, batch_id: 8, project_code: "P7", project_name: "项目", acceptance_no: "SYSTEM-A1", amount: "100.00", current_target_amount: "80.00", customer_name: "客户", customer_full_name: "客户全名", taxpayer_id: "TAX-1", invoice_project_name: "服务项目", tax_classification_code: "00123", invoice_serial_number: "SERIAL-ONE", invoice_type: "普通发票", is_tax_inclusive: false, ocr_remark: "OCR-A1", quantity: "0.0000", unit_price: "20.0000", tax_rate: "0.00", pm_name: "张三", status: "PENDING" }],
  }] }, response: new Response() });
  try {
    render(<AppProviders><ProjectWorkItems navigate={vi.fn()} /></AppProviders>);
    await screen.findByText("开票待办");
    for (const label of ["发票流水号", "发票类型", "是否含税", "购买方名称", "购买方税号", "OCR备注", "开票项目名称", "税收编码", "数量", "单价", "金额", "税率"]) {
      expect(screen.getByText(new RegExp(`^${label}：`))).toBeInTheDocument();
      expect(screen.getByLabelText(`复制${label}`)).toBeInTheDocument();
    }
    expect(screen.getByText("不含税")).toBeInTheDocument();
    expect(screen.getByText("00123")).toBeInTheDocument();
    expect(screen.getByText(/当前开票合计 CNY 80.00/)).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("复制发票流水号"));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("SERIAL-ONE"));
    fireEvent.click(screen.getByLabelText("复制税率"));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("0.00"));
  } finally {
    if (clipboard) Object.defineProperty(navigator, "clipboard", clipboard);
    else Reflect.deleteProperty(navigator, "clipboard");
  }
});

it("shows absent OCR separately from the system number and has no copy action for placeholders", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{
    id: 12, project_id: 7, project_name: "项目", kind: "ACCEPTANCE_BILLING_FINANCE", title: "缺字段事项", status: "OPEN", created_at: "2026-10-23T10:00:00+08:00", completed_at: null, target_url: "/invoices?billing_request_id=5", acceptance_task: true, total_amount: "100.00", member_count: 1,
    members: [{ billing_request_id: 5, batch_id: 8, project_code: "P7", project_name: "项目", acceptance_no: "SYSTEM-A1", amount: "100.00", current_target_amount: "100.00", customer_name: "客户", customer_full_name: "", taxpayer_id: "", invoice_project_name: "", tax_classification_code: "", ocr_remark: "", pm_name: "张三", status: "PENDING" }],
  }] }, response: new Response() });
  render(<AppProviders><ProjectWorkItems navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("开票待办");
  expect(screen.getByText(/系统验收编号：SYSTEM-A1/)).toBeInTheDocument();
  expect(screen.getByText("待识别")).toBeInTheDocument();
  expect(screen.queryByLabelText("复制OCR备注")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("复制购买方名称")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("复制数量")).not.toBeInTheDocument();
});
