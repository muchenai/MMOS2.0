import type { Scope, State } from "./api";

export type CatalogPermission = State["catalog"][number];
export type MenuPage = NonNullable<State["menu_pages"]>[number];

export function integrationLabel(status: string) {
  return status === "integrated" ? "已接入" : status === "pending" ? "拟生效配置" : "接入状态待确认";
}

export function defaultPermissionScope(permission: Pick<CatalogPermission, "supported_scopes">): Scope["scope"] {
  return (permission.supported_scopes.includes("all") ? "all" : (permission.supported_scopes[0] ?? "self")) as Scope["scope"];
}

export function defaultScopeInput(permission: Pick<CatalogPermission, "code" | "supported_scopes">): Scope {
  return {
    permission_code: permission.code,
    scope: defaultPermissionScope(permission),
    department_ids: [],
    person_ids: [],
  };
}

export function reconcileSyncScopes(
  catalog: readonly CatalogPermission[],
  initialCodes: readonly string[] | undefined,
  nextCodes: readonly string[] | undefined,
  existingScopes: readonly Scope[] | undefined,
  enabled: boolean | undefined,
): Scope[] {
  if (!enabled) return [];
  const nextSet = new Set(nextCodes ?? []);
  const initialSet = new Set(initialCodes ?? []);
  const existingByCode = new Map((existingScopes ?? []).map((scope) => [scope.permission_code, scope]));
  return catalog
    .filter((item) => nextSet.has(item.code) && (!initialSet.has(item.code) || existingByCode.has(item.code)))
    .map((item) => existingByCode.get(item.code) ?? defaultScopeInput(item));
}
