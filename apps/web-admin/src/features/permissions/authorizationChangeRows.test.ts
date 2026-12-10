import { describe, expect, it } from "vitest";
import { authorizationChangeRows } from "./authorizationChangeRows";

describe("authorization change presentation", () => {
  it("names known authorization kinds and preserves unknown values", () => {
    expect(authorizationChangeRows({ kind: "binding", target_type: "person" }, { kind: "future_kind", target_type: "department" })).toEqual(expect.arrayContaining([
      expect.objectContaining({ field: "类型", before: "角色授权", after: "future_kind" }),
      expect.objectContaining({ field: "授权对象", before: "人员", after: "部门" }),
    ]));
  });

  it("retains false, zero, null, empty strings and missing fields distinctly", () => {
    const rows = authorizationChangeRows({ is_active: false, count: 0, value: null, name: "", nested: {} }, { is_active: true, scopes: [] });
    expect(rows).toEqual(expect.arrayContaining([
      expect.objectContaining({ field: "启用状态", before: "否", after: "是" }),
      expect.objectContaining({ field: "count", before: "0", after: "—" }),
      expect.objectContaining({ field: "value", before: "未设置", after: "—" }),
      expect.objectContaining({ field: "名称", before: "空文本", after: "—" }),
      expect.objectContaining({ field: "nested", before: "空配置", after: "—" }),
      expect.objectContaining({ field: "数据范围", before: "—", after: "无项目" }),
    ]));
  });

  it("resolves people and permissions while preserving nested array entries and unknown fields", () => {
    const rows = authorizationChangeRows({ scopes: [{ person_ids: [7], permission_code: "view", scope: "self" }] }, { scopes: [{ person_ids: [8], permission_code: "edit", scope: "all" }], extension: "evidence" }, { "7": "张三", "8": "李四" }, { view: "查看", edit: "编辑" });
    expect(rows).toEqual(expect.arrayContaining([
      expect.objectContaining({ field: "数据范围 / 1 / 范围内人员 / 1", before: "张三 (#7)", after: "李四 (#8)" }),
      expect.objectContaining({ field: "数据范围 / 1 / 操作权限", before: "查看 (view)", after: "编辑 (edit)" }),
      expect.objectContaining({ field: "数据范围 / 1 / 范围", before: "本人 / 本人负责", after: "全部" }),
      expect.objectContaining({ field: "extension", before: "—", after: "evidence" }),
    ]));
  });

  it("maps department_position to Chinese and converts ISO timestamps to Beijing time", () => {
    const rows = authorizationChangeRows(
      { target_type: "department_position", valid_from: "2026-10-08T00:00:00Z" },
      { target_type: "department_position", valid_until: "2026-10-08T16:30:00Z" },
    );
    expect(rows).toEqual(expect.arrayContaining([
      expect.objectContaining({ field: "授权对象", before: "部门 + 职位", after: "部门 + 职位" }),
      expect.objectContaining({ field: "生效时间", before: "2026-10-08 08:00", after: "—" }),
      expect.objectContaining({ field: "截止时间", before: "—", after: "2026-10-09 00:30" }),
    ]));
  });
});
