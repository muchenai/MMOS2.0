import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { FinanceFieldMatrix } from "./FinanceFieldMatrix";
import { financeReadCodes } from "./financeMatrixSelection";
import type { Scope } from "./api";
import type { CatalogPermission } from "./permissionCatalog";

const permissions = ["view", "mask", "edit", "export"].map(action => ({ code: `iam.fin_invoice_taxpayer_id_${action}`, name: `发票 · 税号 · ${action}`, module: "iam", object: "invoice", action, finance_resource: "invoice", finance_field: "taxpayer_id", finance_action: action, supported_scopes: ["self", "all"], integration_status: "integrated", deprecated: false })) as CatalogPermission[];
it("encodes ordinary read prohibition as the two registered codes", () => {
  expect(financeReadCodes(permissions, "deny-all")).toEqual(permissions.slice(0, 2).map(p => p.code));
  expect(financeReadCodes(permissions, "full")).toEqual([permissions[0].code]);
  expect(financeReadCodes(permissions, "masked")).toEqual([permissions[1].code]);
});
it("shows every finance resource present in the catalogue with backend labels", () => {
  const field = (resource: string, label: string, key: string, name: string) => ["view", "edit"].map(action => ({ code: `iam.fin_${resource}_${key}_${action}`, name: `${label} · ${name} · ${action}`, module: "iam", object: resource, action, finance_resource: resource, finance_field: key, finance_action: action, finance_resource_label: label, finance_field_name: name, finance_action_label: action === "view" ? "完整查看" : "修改", supported_scopes: ["all"], integration_status: "integrated", deprecated: false })) as CatalogPermission[];
  // bank and cash_balance were missing from the former hardcoded resource list.
  const rows = [...field("bank", "银行账户", "account_number", "银行账号"), ...field("cash_balance", "公司总余额", "total", "总余额")];
  render(<AppProviders><FinanceFieldMatrix permissions={rows} selectedCodes={[]} onChange={vi.fn()} /></AppProviders>);
  expect(screen.getByText("银行账户（1）")).toBeVisible();
  expect(screen.getByText("公司总余额（1）")).toBeVisible();
  expect(screen.getByText("银行账号")).toBeVisible();
  expect(screen.getByRole("checkbox", { name: "account_number 修改" })).toBeEnabled();
});
it("selects customer fields without granting finance access in a mixed catalogue", () => {
  const change = vi.fn();
  const customer = permissions.slice(0, 3).map<CatalogPermission>(p => ({
    ...p, code: p.code.replace("_invoice_", "_customer_"), name: p.name.replace("发票", "客户"),
    object: "customer", finance_resource: "customer", finance_resource_label: "客户", supported_scopes: ["all"],
  }));
  render(<AppProviders><FinanceFieldMatrix permissions={[...customer, ...permissions]} selectedCodes={[]} bulkSelect onChange={change} /></AppProviders>);
  expect(screen.getByText(/客户字段需对应的客户操作权限，无需财务入口/)).toBeVisible();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择客户全部字段权限" }));
  expect(change.mock.calls[0][0]).toEqual(customer.map(p => p.code));
});

it("keeps independently configured read scopes when toggling edit and defaults newly checked edit to all", () => {
  const change = vi.fn();
  const scopes: Scope[] = permissions.slice(0, 2).map((p, i) => ({ permission_code: p.code, scope: i ? "all" : "self", department_ids: [], person_ids: [] }));
  render(<AppProviders><FinanceFieldMatrix permissions={permissions} selectedCodes={scopes.map(s => s.permission_code)} scopes={scopes} onChange={change} /></AppProviders>);
  expect(screen.getByText("各动作范围不同")).toBeVisible();
  fireEvent.click(screen.getByRole("checkbox", { name: "taxpayer_id 修改" }));
  expect(change.mock.calls[0][1]).toEqual([
    ...scopes,
    { permission_code: permissions[2].code, scope: "all", department_ids: [], person_ids: [] },
  ]);
  expect(change.mock.calls[0][0]).toEqual([...scopes.map(s => s.permission_code), permissions[2].code]);
});

it("bulk-selects a finance resource without duplicating existing scopes or toggling read-only actions", () => {
  const change = vi.fn();
  const readOnly = { ...permissions[3], integration_status: "pending" };
  const rows = [...permissions.slice(0, 3), readOnly];
  const existing: Scope[] = [{ permission_code: permissions[0].code, scope: "self", department_ids: [], person_ids: [] }];
  const view = render(<AppProviders><FinanceFieldMatrix permissions={rows} selectedCodes={[permissions[0].code, readOnly.code]} scopes={existing} bulkSelect onChange={change} /></AppProviders>);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择invoice全部字段权限" }));
  expect(change).toHaveBeenCalledTimes(1);
  expect(change.mock.calls[0][0]).toEqual([permissions[0].code, readOnly.code, permissions[1].code, permissions[2].code]);
  expect(change.mock.calls[0][1]).toEqual([
    { permission_code: permissions[0].code, scope: "self", department_ids: [], person_ids: [] },
    { permission_code: permissions[1].code, scope: "all", department_ids: [], person_ids: [] },
    { permission_code: permissions[2].code, scope: "all", department_ids: [], person_ids: [] },
  ]);
  const fullCodes = change.mock.calls[0][0] as string[];
  const fullScopes = change.mock.calls[0][1] as Scope[];
  view.rerender(<AppProviders><FinanceFieldMatrix permissions={rows} selectedCodes={fullCodes} scopes={fullScopes} bulkSelect onChange={change} /></AppProviders>);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择invoice全部字段权限" }));
  expect(change.mock.calls[1][0]).toEqual([readOnly.code]);
  expect(change.mock.calls[1][1]).toEqual([]);
});
