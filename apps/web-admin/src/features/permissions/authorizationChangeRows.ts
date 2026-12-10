import { formatDateTime } from "../../shared/presentation/dateTime";
import { scopeLabels } from "./api";

const labels: Record<string, string> = {
  configuration: "配置", archived: "已归档",
  id: "记录编号", kind: "类型", name: "名称", description: "描述", reason: "原因",
  person_id: "人员", person_ids: "范围内人员", role_id: "角色编号", department_id: "部门编号",
  department_ids: "部门范围", position_id: "职位编号", permission_code: "操作权限", permission_codes: "操作权限",
  scope: "范围", scopes: "数据范围", effect: "授权方式", target_type: "授权对象", is_active: "启用状态",
  include_descendants: "包含下级", valid_from: "生效时间", valid_until: "截止时间", version: "版本",
  revision: "配置版本", deleted_at: "删除时间", deleted_by: "删除人", created_at: "创建时间", updated_at: "更新时间",
  is_legacy_source: "历史迁移来源", bindings: "角色授权", exceptions: "人员例外",
};
const timeFields = new Set(["valid_from", "valid_until", "deleted_at", "created_at", "updated_at"]);
type Cell = { field: string; value: string };
const valueLabels: Record<string, Record<string, string>> = {
  kind: {
    role: "角色",
    binding: "角色授权",
    exception: "人员例外",
    batch_binding: "批量角色授权",
    batch_exception: "批量人员例外",
  },
  target_type: {
    person: "人员",
    department: "部门",
    position: "职位",
    department_position: "部门 + 职位",
  },
};
export type AuthorizationChangeRow = { key: string; field: string; before: string; after: string };

/** Present every authorized audit value, including unknown fields and empty containers. */
export function authorizationChangeRows(before: unknown, after: unknown, names: Record<string, string> = {}, permissions: Record<string, string> = {}): AuthorizationChangeRow[] {
  function flatten(value: unknown) {
    const cells = new Map<string, Cell>();
    function visit(item: unknown, path: (string | number)[], context = "") {
      if (Array.isArray(item) && item.length) { item.forEach((child, index) => visit(child, [...path, index], context)); return; }
      if (item && typeof item === "object" && !Array.isArray(item) && Object.keys(item).length) {
        Object.entries(item).forEach(([key, child]) => visit(child, [...path, key], key)); return;
      }
      let value: string;
      if (item === undefined) value = "—";
      else if (item === null) value = "未设置";
      else if (typeof item === "boolean") value = item ? "是" : "否";
      else if (Array.isArray(item)) value = "无项目";
      else if (typeof item === "object") value = "空配置";
      else if (item === "") value = "空文本";
      else if (["person_id", "person_ids"].includes(context)) value = Object.hasOwn(names, String(item)) ? `${names[String(item)]} (#${item})` : `人员 #${item}`;
      else if (["permission_code", "permission_codes"].includes(context)) value = Object.hasOwn(permissions, String(item)) ? `${permissions[String(item)]} (${item})` : String(item);
      else if (context === "scope") value = Object.hasOwn(scopeLabels, String(item)) ? scopeLabels[String(item)] : String(item);
      else if (context === "effect") value = item === "allow" ? "授予" : item === "deny" ? "禁止" : String(item);
      else if (timeFields.has(context) && typeof item === "string") {
        const formatted = formatDateTime(item);
        value = formatted !== "—" ? formatted : item;
      }
      else if (Object.hasOwn(valueLabels, context) && Object.hasOwn(valueLabels[context], String(item))) value = valueLabels[context][String(item)];
      else value = String(item);
      cells.set(JSON.stringify(path), { field: path.map(key => typeof key === "number" ? String(key + 1) : Object.hasOwn(labels, key) ? labels[key] : key).join(" / ") || "配置", value });
    }
    visit(value, []);
    return cells;
  }
  const left = flatten(before), right = flatten(after);
  return [...new Set([...left.keys(), ...right.keys()])].map(key => ({ key, field: (left.get(key) ?? right.get(key))!.field, before: left.get(key)?.value ?? "—", after: right.get(key)?.value ?? "—" }));
}
