import type { DescriptionsProps } from "antd";
import { canReadField, type FieldAccessMap } from "./fieldAccess";
export function financeItems(access: FieldAccessMap | undefined, mapping: Record<string, string>, items: DescriptionsProps["items"], projectRead = false): DescriptionsProps["items"] {
  return items?.map(item => mapping[String(item.key)] && !projectRead && !canReadField(access, mapping[String(item.key)]) ? { ...item, children: "无权限" } : item);
}
