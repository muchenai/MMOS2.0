import { createContext, useContext, useMemo } from "react";
import type { State } from "./api";
import { permissionIsReadOnly } from "./permissionAvailability";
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

export const KIND_ORDER = ["entry", "operation", "scope_extension", "field", "module_gate", "delegation"] as const;

export function sortForLocator(permissions: readonly CatalogPermission[], pages: PageIndex) {
  const order = (item: CatalogPermission) => pages.get(item.page_key ?? UNMAPPED_PAGE)?.order ?? Number.MAX_SAFE_INTEGER;
  const kind = (item: CatalogPermission) => KIND_ORDER.indexOf(item.kind as typeof KIND_ORDER[number]);
  return permissions.toSorted((a, b) => order(a) - order(b) || kind(a) - kind(b) || a.code.localeCompare(b.code));
}

type AuthorizationRecord = State["bindings"][number];
type Role = State["roles"][number];
export type BindingState = "effective" | "future" | "missing_scope" | "inactive" | "expired" | "role_inactive" | "legacy";
export type BindingUsage = { binding: AuthorizationRecord; role: Role; scope?: NonNullable<AuthorizationRecord["scopes"]>[number]; state: BindingState };
export type ExceptionUsage = { exception: AuthorizationRecord; scope: NonNullable<AuthorizationRecord["scopes"]>[number]; state: "effective" | "future" | "inactive" | "expired" | "legacy" };

export const BINDING_STATE_LABELS: Record<BindingState, string> = {
  effective: "生效中", future: "未到生效时间", missing_scope: "未配置此权限范围 · 不生效", inactive: "授权已停用",
  expired: "授权已过期", role_inactive: "角色已停用", legacy: "历史来源 · 只读",
};

const before = (value: string | null | undefined, now: number) => Boolean(value) && new Date(value!).getTime() <= now;
const after = (value: string | null | undefined, now: number) => Boolean(value) && new Date(value!).getTime() > now;

export function bindingTargetLabel(row: AuthorizationRecord, data: Pick<State, "departments" | "positions" | "people">) {
  return [
    row.department_id == null ? null : data.departments.find(item => item.id === row.department_id)?.name ?? `部门 #${row.department_id}`,
    row.position_id == null ? null : data.positions.find(item => item.id === row.position_id)?.name ?? `职位 #${row.position_id}`,
    row.person_id == null ? null : data.people.find(item => item.id === row.person_id)?.name ?? `人员 #${row.person_id}`,
  ].filter(Boolean).join(" / ") || "名称未维护";
}

// Mirrors iam propagate_role_permissions: active, non-legacy and not yet ended (future grants included).
export function syncableBindings(roleId: number, data: Pick<State, "bindings">, now = Date.now()) {
  return data.bindings.filter(row => row.role_id === roleId && row.is_active && !row.is_legacy_source && !before(row.valid_until, now));
}

// Configuration view only; effective access still needs 人员权限查询 (organisation matching, denies).
export function permissionUsage(code: string, data: Pick<State, "roles" | "bindings" | "exceptions">, now = Date.now()) {
  const roles = data.roles.filter(role => role.permission_codes.includes(code));
  const roleById = new Map(roles.map(role => [role.id, role]));
  const bindings: BindingUsage[] = data.bindings.flatMap(binding => {
    const role = binding.role_id == null ? undefined : roleById.get(binding.role_id);
    if (!role) return [];
    const scope = binding.scopes?.find(item => item.permission_code === code);
    const state: BindingState = binding.is_legacy_source ? "legacy" : !binding.is_active ? "inactive"
      : before(binding.valid_until, now) ? "expired" : !role.is_active ? "role_inactive"
      : !scope ? "missing_scope" : after(binding.valid_from, now) ? "future" : "effective";
    return [{ binding, role, scope, state }];
  });
  const exceptions: ExceptionUsage[] = data.exceptions.flatMap(exception => {
    const scope = exception.scopes?.find(item => item.permission_code === code);
    if (!scope) return [];
    const state = exception.is_legacy_source ? "legacy" as const : !exception.is_active ? "inactive" as const
      : before(exception.valid_until, now) ? "expired" as const : after(exception.valid_from, now) ? "future" as const : "effective" as const;
    return [{ exception, scope, state }];
  });
  return { roles, bindings, exceptions };
}

export function usageCounts(data: Pick<State, "roles" | "bindings" | "exceptions">) {
  const counts = new Map<string, { roles: number; bindings: number; exceptions: number }>();
  const bump = (code: string, key: "roles" | "bindings" | "exceptions") => {
    const value = counts.get(code) ?? { roles: 0, bindings: 0, exceptions: 0 };
    value[key]++;
    counts.set(code, value);
  };
  const roleCodes = new Map(data.roles.map(role => [role.id, role.permission_codes]));
  for (const role of data.roles) for (const code of new Set(role.permission_codes)) bump(code, "roles");
  for (const binding of data.bindings) for (const code of new Set(roleCodes.get(binding.role_id ?? -1) ?? [])) bump(code, "bindings");
  for (const exception of data.exceptions) for (const code of new Set(exception.scopes?.map(scope => scope.permission_code))) bump(code, "exceptions");
  return counts;
}

// Prerequisites are guidance only: the catalogue never expands grants implicitly.
export function missingDependencies(code: string, existing: ReadonlySet<string>, catalog: readonly CatalogPermission[]) {
  const byCode = new Map(catalog.map(item => [item.code, item]));
  const seen = new Set<string>([code]);
  const queue = [...(byCode.get(code)?.dependencies ?? [])];
  const addable: CatalogPermission[] = [];
  const readOnly: CatalogPermission[] = [];
  while (queue.length) {
    const next = queue.shift()!;
    if (seen.has(next)) continue;
    seen.add(next);
    const item = byCode.get(next);
    if (!item || existing.has(next)) continue;
    (permissionIsReadOnly(item) ? readOnly : addable).push(item);
    queue.push(...(item.dependencies ?? []));
  }
  return { addable, readOnly };
}

export function menuSections(groups: readonly PageGroup[]) {
  const sections = new Map<string, PageGroup[]>();
  for (const group of groups) sections.set(group.section, [...(sections.get(group.section) ?? []), group]);
  return [...sections.entries()].map(([name, pages]) => ({ name, pages }));
}
