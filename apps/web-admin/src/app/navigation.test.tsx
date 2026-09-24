import { describe, expect, it } from "vitest";
import type { Capabilities } from "../features/projects/api";
import { buildNavigation, findNavigationLabel } from "./navigation";

const base: Capabilities = {
  can_view_projects: true,
  can_edit_projects: true,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 7,
};

describe("buildNavigation", () => {
  it("shows PM project routes without PMO administration routes", () => {
    const items = buildNavigation({ capabilities: base, canReadAudit: false });
    const serialized = JSON.stringify(items);

    expect(serialized).toContain("项目主库");
    expect(serialized).toContain("可承接需求");
    expect(serialized).not.toContain("需求管理");
    expect(serialized).not.toContain("客户管理");
  });

  it("shows independent administrative capabilities", () => {
    const items = buildNavigation({
      capabilities: {
        ...base,
        can_view_projects: false,
        manage_people: true,
        manage_person_links: true,
      },
      canReadAudit: true,
    });
    const serialized = JSON.stringify(items);

    expect(serialized).toContain("人员维护");
    expect(serialized).toContain("身份关联");
    expect(serialized).toContain("安全审计");
    expect(serialized).not.toContain("项目主库");
  });

  it("finds a child label for deep detail paths", () => {
    const items = buildNavigation({ capabilities: base, canReadAudit: false });

    expect(findNavigationLabel(items, "/projects/18")).toBe("项目主库");
  });

  it("shows organization management only with the explicit permission", () => {
    const without = buildNavigation({
      capabilities: base,
      canReadAudit: false,
      canManageOrganization: false,
    });
    const withPermission = buildNavigation({
      capabilities: base,
      canReadAudit: false,
      canManageOrganization: true,
    });

    expect(JSON.stringify(without)).not.toContain("组织管理");
    expect(JSON.stringify(withPermission)).toContain("组织管理");
    expect(JSON.stringify(withPermission)).toContain("同步中心");
    expect(findNavigationLabel(withPermission, "/organization/sync")).toBe("同步中心");
  });
});
