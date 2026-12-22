import { describe, expect, it } from "vitest";
import { catalogPermission } from "../../test/permissionCatalogFixtures";
import { defaultPermissionScope, defaultScopeInput, reconcileSyncScopes } from "./permissionCatalog";

describe("permissionCatalog default scope helpers", () => {
  it("defaults to all whenever supported and falls back to the first supported scope otherwise", () => {
    expect(defaultPermissionScope({ supported_scopes: ["all"] })).toBe("all");
    expect(defaultPermissionScope({ supported_scopes: ["self", "all"] })).toBe("all");
    expect(defaultPermissionScope({ supported_scopes: ["self", "all", "assigned"] })).toBe("all");
    expect(defaultPermissionScope({ supported_scopes: ["department", "department_tree", "departments", "all"] })).toBe("all");
    expect(defaultPermissionScope({ supported_scopes: ["self", "department", "department_tree", "departments", "people", "all"] })).toBe("all");
    expect(defaultPermissionScope({ supported_scopes: ["self"] })).toBe("self");
  });

  it("builds a complete default Scope input", () => {
    expect(defaultScopeInput({ code: "annotation.view_project", supported_scopes: ["self", "all"] })).toEqual({
      permission_code: "annotation.view_project",
      scope: "all",
      department_ids: [],
      person_ids: [],
    });
    expect(defaultScopeInput({ code: "annotation.delegate_project_member_quote", supported_scopes: ["self"] })).toEqual({
      permission_code: "annotation.delegate_project_member_quote",
      scope: "self",
      department_ids: [],
      person_ids: [],
    });
  });

  it("reconciles role sync scopes while preserving customized selections and clearing when disabled", () => {
    const catalog = [
      catalogPermission({ code: "annotation.view_project", name: "查看项目", object: "project", action: "view", supported_scopes: ["self", "all"] }),
      catalogPermission({ code: "annotation.change_project", name: "编辑项目", object: "project", action: "change", supported_scopes: ["self", "all"] }),
      catalogPermission({ code: "annotation.delegate_project_member_quote", name: "可授权项目成员 · 报价", object: "project_member_delegation", action: "delegate_project_member_quote", supported_scopes: ["self"] }),
      catalogPermission({ code: "hr.view_people", name: "查看人员", object: "person", action: "view", supported_scopes: ["self", "department", "department_tree", "departments", "people", "all"] }),
    ];
    const existing = [
      { permission_code: "annotation.change_project", scope: "self" as const, department_ids: [], person_ids: [] },
      { permission_code: "hr.view_people", scope: "departments" as const, department_ids: [12], person_ids: [] },
    ];

    expect(
      reconcileSyncScopes(
        catalog,
        ["annotation.view_project"],
        ["annotation.view_project", "annotation.change_project", "annotation.delegate_project_member_quote", "hr.view_people"],
        existing,
        true,
      ),
    ).toEqual([
      { permission_code: "annotation.change_project", scope: "self", department_ids: [], person_ids: [] },
      { permission_code: "annotation.delegate_project_member_quote", scope: "self", department_ids: [], person_ids: [] },
      { permission_code: "hr.view_people", scope: "departments", department_ids: [12], person_ids: [] },
    ]);

    expect(
      reconcileSyncScopes(
        catalog,
        ["annotation.view_project"],
        ["annotation.view_project", "hr.view_people"],
        existing,
        false,
      ),
    ).toEqual([]);

    // Preserves manually selected existing role permissions and drops them if removed from role
    const withExistingRoleSync = [
      { permission_code: "annotation.view_project", scope: "self" as const, department_ids: [], person_ids: [] },
    ];
    expect(
      reconcileSyncScopes(
        catalog,
        ["annotation.view_project", "annotation.change_project"],
        ["annotation.view_project", "annotation.change_project"],
        withExistingRoleSync,
        true,
      ),
    ).toEqual([
      { permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] },
    ]);
    expect(
      reconcileSyncScopes(
        catalog,
        ["annotation.view_project", "annotation.change_project"],
        ["annotation.change_project"],
        withExistingRoleSync,
        true,
      ),
    ).toEqual([]);
  });
});
