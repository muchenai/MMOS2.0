import type { CatalogPermission } from "./permissionCatalog";

export function permissionIsReadOnly(permission: CatalogPermission) {
  return permission.deprecated || permission.integration_status !== "integrated";
}
