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
it("keeps independently configured read scopes when toggling edit", () => {
  const change = vi.fn();
  const scopes: Scope[] = permissions.slice(0, 2).map((p, i) => ({ permission_code: p.code, scope: i ? "all" : "self", department_ids: [], person_ids: [] }));
  render(<AppProviders><FinanceFieldMatrix permissions={permissions} selectedCodes={scopes.map(s => s.permission_code)} scopes={scopes} onChange={change} /></AppProviders>);
  expect(screen.getByText("各动作范围不同")).toBeVisible();
  fireEvent.click(screen.getByRole("checkbox", { name: "taxpayer_id 修改" }));
  expect(change.mock.calls[0][1].slice(0, 2)).toEqual(scopes);
  expect(change.mock.calls[0][0]).toEqual([...scopes.map(s => s.permission_code), permissions[2].code]);
});
