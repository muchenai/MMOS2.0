import { act, render, screen, waitFor } from "@testing-library/react";
import { Form, type FormInstance } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import { CustomerContactFields } from "./CustomerContactFields";
import { customerContactsApi } from "./customerContactsApi";
import { customerCompaniesApi } from "./customerCompaniesApi";

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(customerCompaniesApi, "options").mockResolvedValue({ count: 0, items: [] });
  vi.spyOn(customerContactsApi, "options").mockResolvedValue({ count: 0, items: [] });
});
it("requires a company before loading people and clears all roles on company/customer changes", async () => {
  let form!: FormInstance;
  function Example() {
    [form] = Form.useForm();
    return <Form form={form} initialValues={{ customer_id: 7, company_id: null, customer_poc_ids: [], customer_pm_ids: [], resource_bp_ids: [] }}><Form.Item name="customer_id" hidden><input /></Form.Item><CustomerContactFields snapshot={{}} applicationId={9} /></Form>;
  }
  render(<Example />);
  await screen.findByLabelText("公司主体");
  expect(customerContactsApi.options).not.toHaveBeenCalled();
  act(() => form.setFieldValue("company_id", 12));
  await waitFor(() => expect(customerContactsApi.options).toHaveBeenCalledWith(7, expect.objectContaining({ company_id: 12, application_id: 9 }), expect.any(AbortSignal)));
  act(() => form.setFieldsValue({ customer_poc_ids: [1], customer_pm_ids: [2], resource_bp_ids: [1, 3] }));
  act(() => form.setFieldValue("company_id", 13));
  await waitFor(() => expect(form.getFieldsValue()).toMatchObject({ customer_poc_ids: [], customer_pm_ids: [], resource_bp_ids: [] }));
  act(() => form.setFieldValue("customer_id", 8));
  await waitFor(() => expect(form.getFieldValue("company_id")).toBeNull());
});
it("displays the application company snapshot without reading current company data", () => {
  render(<Form><CustomerContactFields editable={false} snapshot={{ company_id: 12, company_snapshot: { short_name: "历史主体", full_name: "历史公司全称" } }} /></Form>);
  expect(screen.getByDisplayValue("历史主体 · 历史公司全称")).toBeInTheDocument();
  expect(customerCompaniesApi.options).not.toHaveBeenCalled();
});
