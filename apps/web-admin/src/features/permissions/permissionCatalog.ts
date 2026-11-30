import type { State } from "./api";

export type CatalogPermission = State["catalog"][number];
export type MenuPage = NonNullable<State["menu_pages"]>[number];

export function integrationLabel(status: string) {
  return status === "integrated" ? "已接入" : status === "pending" ? "拟生效配置" : "接入状态待确认";
}
