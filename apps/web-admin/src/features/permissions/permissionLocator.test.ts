import { describe, expect, it } from "vitest";
import type { State } from "./api";
import { catalogPermission, menuPagesFixture } from "../../test/permissionCatalogFixtures";
import { groupByPage, matchPermission, missingDependencies, pageIndex, permissionUsage, searchTerms, syncableBindings, UNMAPPED_NAME } from "./permissionLocator";

const pages = pageIndex(menuPagesFixture);
const bank = catalogPermission({ code: "annotation.reconcile_bank_accounts", name: "核对银行余额", object: "bank_accounts", action: "reconcile", page_key: "banking", dependency_names: ["查看银行账户"], dependencies: ["annotation.view_bank_accounts"] });
const viewBank = catalogPermission({ code: "annotation.view_bank_accounts", name: "查看银行账户", object: "bank_accounts", action: "view", page_key: "banking", dependencies: ["iam.access_finance"] });
const gate = catalogPermission({ code: "iam.access_finance", name: "访问财务模块", object: "finance_workspace", action: "access", page_key: "finance_module" });
const project = catalogPermission({ code: "annotation.view_project", name: "查看项目", object: "project", action: "view", page_key: "projects", also_on_pages: ["people"] });
const retired = catalogPermission({ code: "annotation.manage_all_projects", name: "管理全部项目", object: "project", action: "legacy_manage_all", deprecated: true });

describe("search", () => {
  it("splits on spaces and Chinese separators", () => {
    expect(searchTerms(" 银行 余额、核对，PM ")).toEqual(["银行", "余额", "核对", "pm"]);
  });
  it("requires every keyword and matches menu path, also-on pages and prerequisites", () => {
    expect(matchPermission(bank, searchTerms("银行管理 余额"), pages)).toBe(true);
    expect(matchPermission(viewBank, searchTerms("银行管理 余额"), pages)).toBe(false);
    expect(matchPermission(project, searchTerms("人员主库"), pages)).toBe(true);
    expect(matchPermission(bank, searchTerms("查看银行账户"), pages)).toBe(true);
    expect(matchPermission(bank, [], pages)).toBe(true);
  });
});

describe("grouping", () => {
  it("orders groups by menu order and keeps unknown pages last", () => {
    const groups = groupByPage([retired, bank, project], menuPagesFixture);
    expect(groups.map(group => group.name)).toEqual(["项目中心 › 项目主库", "财务 › 银行管理", UNMAPPED_NAME]);
  });
});

describe("usage", () => {
  const now = Date.parse("2026-11-27T00:00:00Z");
  const role = { id: 1, name: "银行角色", description: "", version: 1, is_active: true, permission_codes: [bank.code] };
  const binding = (id: number, patch: Partial<State["bindings"][number]> = {}) => ({
    kind: "binding" as const, id, name: "", description: "", role_id: 1, target_type: "person" as const, person_id: id, is_active: true,
    include_descendants: false, effect: "allow" as const, reason: "职责", is_legacy_source: false,
    scopes: [{ permission_code: bank.code, scope: "all" as const, department_ids: [], person_ids: [] }], ...patch,
  });
  const data = {
    roles: [role, { ...role, id: 2, name: "停用角色", is_active: false }],
    bindings: [
      binding(1), binding(2, { scopes: [] }), binding(3, { is_active: false }), binding(4, { valid_until: "2026-01-01T00:00:00Z" }),
      binding(5, { is_legacy_source: true }), binding(6, { valid_from: "2027-01-01T00:00:00Z" }), binding(7, { role_id: 2 }), binding(8, { role_id: 99 }),
    ],
    exceptions: [{ ...binding(20), kind: "exception" as const, role_id: null, effect: "deny" as const }],
  };
  it("classifies each grant through roles that contain the permission", () => {
    const usage = permissionUsage(bank.code, data, now);
    expect(usage.roles.map(item => item.id)).toEqual([1, 2]);
    expect(usage.bindings.map(item => [item.binding.id, item.state])).toEqual([
      [1, "effective"], [2, "missing_scope"], [3, "inactive"], [4, "expired"], [5, "legacy"], [6, "future"], [7, "role_inactive"],
    ]);
    expect(usage.exceptions.map(item => [item.exception.effect, item.state])).toEqual([["deny", "effective"]]);
  });
  it("syncs only active, non-legacy grants that have not ended, including future ones", () => {
    expect(syncableBindings(1, data, now).map(item => item.id)).toEqual([1, 2, 6]);
  });
});

describe("prerequisites", () => {
  it("collects transitive prerequisites the role lacks and separates read-only ones", () => {
    const catalog = [bank, viewBank, { ...gate, deprecated: true }];
    const result = missingDependencies(bank.code, new Set(), catalog);
    expect(result.addable.map(item => item.code)).toEqual([viewBank.code]);
    expect(result.readOnly.map(item => item.code)).toEqual([gate.code]);
    expect(missingDependencies(bank.code, new Set([viewBank.code]), catalog).addable).toEqual([]);
  });
});
