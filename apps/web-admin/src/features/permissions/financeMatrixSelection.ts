import type { CatalogPermission } from "./permissionCatalog";
import { permissionIsReadOnly } from "./permissionAvailability";
export function financeReadCodes(permissions: CatalogPermission[], value: string): string[] {
  const actions = value === "deny-all" ? ["view", "mask"] : value === "full" ? ["view"] : value === "masked" ? ["mask"] : [];
  return permissions.filter(p => actions.includes(p.finance_action ?? "") && !permissionIsReadOnly(p)).map(p => p.code);
}
