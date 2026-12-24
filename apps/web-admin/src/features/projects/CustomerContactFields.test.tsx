import { act, render, screen, waitFor } from "@testing-library/react";
import { Form, type FormInstance } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import { CustomerContactFields } from "./CustomerContactFields";
import { customerCompaniesApi } from "./customerCompaniesApi";
import { customerContactsApi } from "./customerContactsApi";
import { customerContactValues } from "./customerContactDefinitions";
import type { Schema } from "./api";

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(customerCompaniesApi, "options").mockResolvedValue({ count: 0, items: [] });
  vi.spyOn(customerContactsApi, "options").mockResolvedValue({
    count: 3,
    items: [
      { id: 1, name: "甲" },
      { id: 2, name: "乙" },
      { id: 3, name: "丙" },
    ],
  });
});
it("supports optional empty fields, many contacts and the same contact across roles", async () => {
  let form: FormInstance;
  function Example() {
    [form] = Form.useForm();
    return (
      <Form
        form={form}
        initialValues={{ customer_id: 7, company_id: 12, ...customerContactValues({}) }}
      >
        <Form.Item name="customer_id" hidden>
          <input />
        </Form.Item>
        <CustomerContactFields snapshot={{}} applicationId={9} />
      </Form>
    );
  }
  render(<Example />);
  await waitFor(() =>
    expect(customerContactsApi.options).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ application_id: 9 }),
      expect.any(AbortSignal),
    ),
  );
  await act(async () => {
    await expect(form.validateFields()).resolves.toMatchObject({
      customer_type: null,
      customer_poc_ids: [],
      customer_pm_ids: [],
      resource_bp_ids: [],
    });
  });
  act(() =>
    form.setFieldsValue({
      customer_type: "RESELL",
      customer_poc_ids: [1, 2, 3],
      customer_pm_ids: [1],
      resource_bp_ids: [1, 3],
    }),
  );
  await act(async () => {
    await expect(form.validateFields()).resolves.toMatchObject({
      customer_poc_ids: [1, 2, 3],
      customer_pm_ids: [1],
      resource_bp_ids: [1, 3],
    });
  });
  act(() => form.setFieldValue("customer_id", 8));
  await waitFor(() =>
    expect(form.getFieldsValue()).toMatchObject({
      customer_poc_ids: [],
      customer_pm_ids: [],
      resource_bp_ids: [],
    }),
  );
  act(() => form.setFieldValue("company_id", 13));
  await waitFor(() => expect(customerContactsApi.options).toHaveBeenCalledWith(
    8,
    expect.objectContaining({ application_id: 9 }),
    expect.any(AbortSignal),
  ));
});
it("shows frozen names without requesting candidates for a read-only application", () => {
  render(
    <Form>
      <CustomerContactFields
        editable={false}
        snapshot={{
          customer_type: "DIRECT",
          customer_poc: [{ id: 1, name: "冻结姓名" }],
        }}
      />
    </Form>,
  );
  expect(screen.getByDisplayValue("冻结姓名")).toBeInTheDocument();
  expect(screen.getByDisplayValue("冻结姓名")).toBeDisabled();
  expect(screen.getByDisplayValue("直签")).toBeInTheDocument();
  expect(customerContactsApi.options).not.toHaveBeenCalled();
});
it("retains explicitly cleared values when normalizing an old application snapshot", () => {
  const values: Pick<
    Schema["ProjectCustomerUpdate"],
    "customer_type" | "customer_poc_ids" | "customer_pm_ids" | "resource_bp_ids"
  > = customerContactValues({
    customer_type: null,
    customer_poc_ids: [],
    customer_pm_ids: [],
    resource_bp_ids: [],
  });
  expect(values).toEqual({
    customer_type: null,
    customer_poc_ids: [],
    customer_pm_ids: [],
    resource_bp_ids: [],
  });
  expect(customerContactValues({ customer_manager: "旧经理" })).toEqual(values);
});

it("displays saved contact names instead of raw numeric IDs when company is not yet selected", () => {
  render(
    <Form
      initialValues={{
        customer_id: 7,
        company_id: null,
        customer_poc_ids: [14],
        customer_pm_ids: [],
        resource_bp_ids: [],
      }}
    >
      <CustomerContactFields
        editable
        snapshot={{
          customer_id: 7,
          customer_poc: [{ id: 14, name: "张联系人" }],
        }}
      />
    </Form>,
  );
  expect(screen.getByDisplayValue("张联系人")).toBeDisabled();
  expect(screen.queryByDisplayValue("14")).not.toBeInTheDocument();
  expect(screen.getAllByPlaceholderText("需先选择公司主体后填写")).toHaveLength(3);
});
