import type { NavigationItem } from "@enterprise-erp/ui";
import type { Capabilities } from "../features/projects/api";
import { activeNavigationKey } from "./router";

export interface NavigationContext {
  capabilities: Capabilities;
  canReadAudit: boolean;
  canManageOrganization?: boolean;
}

export function buildNavigation({
  capabilities,
  canReadAudit,
  canManageOrganization = false,
}: NavigationContext): NavigationItem[] {
  const projectItems: NavigationItem[] = [];
  const baseDataItems: NavigationItem[] = [];
  const systemItems: NavigationItem[] = [
    { key: "/account", label: "我的账号" },
  ];

  if (capabilities.manage_all_projects) {
    projectItems.push({ key: "/requirements", label: "需求管理" });
  }
  if (capabilities.can_view_projects) {
    projectItems.push(
      { key: "/available-requirements", label: "可承接需求" },
      { key: "/projects", label: "项目主库" },
    );
  }

  if (capabilities.manage_customers) {
    baseDataItems.push({ key: "/customers", label: "客户管理" });
  }
  if (capabilities.manage_people) {
    baseDataItems.push({ key: "/people", label: "人员维护" });
  }
  if (capabilities.manage_person_links) {
    baseDataItems.push({ key: "/person-links", label: "身份关联" });
  }
  if (canManageOrganization) {
    baseDataItems.push(
      { key: "/organization", label: "组织管理" },
      { key: "/organization/sync", label: "同步中心" },
    );
  }

  if (canReadAudit) {
    systemItems.push({ key: "/audit", label: "安全审计" });
  }
  systemItems.push({ key: "/system", label: "系统说明" });

  return [
    { key: "/", label: "工作台" },
    ...(projectItems.length
      ? [{ key: "project-center", label: "项目中心", children: projectItems }]
      : []),
    ...(baseDataItems.length
      ? [{ key: "base-data", label: "基础数据", children: baseDataItems }]
      : []),
    { key: "system-management", label: "账号与系统", children: systemItems },
  ];
}

export function findNavigationLabel(
  items: NavigationItem[],
  path: string,
): string {
  const activeKey = activeNavigationKey(path);
  for (const item of items) {
    if (item.key === activeKey) return item.label;
    if (item.children) {
      const childLabel = findNavigationLabel(item.children, activeKey);
      if (childLabel) return childLabel;
    }
  }
  return activeKey === "/" ? "工作台" : "";
}
