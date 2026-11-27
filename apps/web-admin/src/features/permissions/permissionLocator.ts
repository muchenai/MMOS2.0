import { createContext, useContext, useMemo } from "react";
import type { CatalogPermission, MenuPage } from "./permissionCatalog";

// Location metadata comes from the backend catalogue (iam.permission_locations); display only.
export const UNMAPPED_PAGE = "unmapped";
export const UNMAPPED_NAME = "未归档位置";

export type PageIndex = ReadonlyMap<string, MenuPage>;
export type PageGroup = { key: string; name: string; section: string; page?: MenuPage; rows: CatalogPermission[] };

export const MenuPagesContext = createContext<readonly MenuPage[]>([]);

export function pageIndex(menuPages: readonly MenuPage[]): PageIndex {
  return new Map(menuPages.map(page => [page.key, page]));
}

export function useMenuPages() {
  const menuPages = useContext(MenuPagesContext);
  return useMemo(() => ({ menuPages, pages: pageIndex(menuPages) }), [menuPages]);
}

export function pageName(page?: MenuPage) {
  return page ? page.menu_path.join(" › ") : UNMAPPED_NAME;
}

export function permissionLocation(permission: CatalogPermission, pages: PageIndex) {
  const page = pages.get(permission.page_key ?? UNMAPPED_PAGE);
  const also = (permission.also_on_pages ?? []).map(key => pageName(pages.get(key)));
  return { page, name: pageName(page), area: permission.page_area ?? "", also };
}

export function searchTerms(query: string) {
  return query.toLocaleLowerCase().split(/[\s、，,]+/).filter(Boolean);
}

export function permissionSearchText(permission: CatalogPermission, pages: PageIndex) {
  const location = permissionLocation(permission, pages);
  return [
    permission.name, permission.code, permission.kind_label, location.name, location.area, ...location.also,
    permission.description, permission.scope_description, ...(permission.conditions ?? []),
    ...(permission.dependency_names ?? []), permission.finance_resource_label, permission.finance_field_name,
    permission.finance_action_label,
  ].filter(Boolean).join(" ").toLocaleLowerCase();
}

// Every keyword must match somewhere, so "银行 余额" narrows instead of widening.
export function matchPermission(permission: CatalogPermission, terms: readonly string[], pages: PageIndex) {
  if (!terms.length) return true;
  const text = permissionSearchText(permission, pages);
  return terms.every(term => text.includes(term));
}

export function groupByPage(permissions: readonly CatalogPermission[], menuPages: readonly MenuPage[]): PageGroup[] {
  const pages = pageIndex(menuPages);
  const groups = new Map<string, PageGroup>();
  for (const permission of permissions) {
    const page = pages.get(permission.page_key ?? UNMAPPED_PAGE);
    const key = page?.key ?? UNMAPPED_PAGE;
    const group = groups.get(key) ?? { key, name: pageName(page), section: page?.section ?? UNMAPPED_NAME, page, rows: [] };
    group.rows.push(permission);
    groups.set(key, group);
  }
  return [...groups.values()].toSorted((a, b) => (a.page?.order ?? Number.MAX_SAFE_INTEGER) - (b.page?.order ?? Number.MAX_SAFE_INTEGER));
}

export function menuSections(groups: readonly PageGroup[]) {
  const sections = new Map<string, PageGroup[]>();
  for (const group of groups) sections.set(group.section, [...(sections.get(group.section) ?? []), group]);
  return [...sections.entries()].map(([name, pages]) => ({ name, pages }));
}
