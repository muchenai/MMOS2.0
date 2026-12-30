import type { CatalogPermission, MenuPage } from "../features/permissions/permissionCatalog";

// Subset of the backend menu registry (iam.permission_locations) for component tests.
export const menuPagesFixture: MenuPage[] = [
  { key: "projects", section: "项目中心", menu_path: ["项目中心", "项目主库"], route: "/projects", labels: [], entry: [["annotation.view_project"]], note: "", in_navigation: true, order: 2 },
  { key: "applications", section: "项目中心", menu_path: ["项目中心", "项目管理", "立项申请"], route: "/applications", labels: [], entry: [["annotation.view_application"]], note: "", in_navigation: true, order: 3 },
  { key: "people", section: "人事管理", menu_path: ["人事管理", "人员主库"], route: "/people", labels: [], entry: [["hr.view_people"]], note: "", in_navigation: true, order: 19 },
  { key: "banking", section: "财务", menu_path: ["财务", "银行管理"], route: "/finance/banking", labels: [], entry: [["iam.access_finance", "annotation.view_bank_accounts"]], note: "", in_navigation: true, order: 23 },
];

type Required = Pick<CatalogPermission, "code" | "name" | "object" | "action">;

export function catalogPermission(item: Required & Partial<CatalogPermission>): CatalogPermission {
  return {
    module: item.code.split(".")[0],
    deprecated: false,
    high_risk: false,
    integration_status: "integrated",
    supported_scopes: ["all"],
    scope_description: "",
    description: "",
    kind: "operation",
    kind_label: "业务操作",
    page_key: "unmapped",
    page_area: "",
    ...item,
  };
}
