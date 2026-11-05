import { expect, it } from "vitest";
import { monthReason } from "./presentation";
it("explains department and strict template errors without exposing internal codes", () => {
  expect(monthReason("department_unavailable")).toBe(
    "部门/交付线不在可提报范围或标准名称不存在",
  );
  expect(monthReason("required:employee_no")).toBe("必填：员工编号");
  expect(monthReason("project_name_mismatch")).toBe(
    "项目编号与项目名称不一致，请修改源表",
  );
  expect(monthReason("unknown_upstream_code")).toBe(
    "校验未通过，请核对源表或刷新状态",
  );
});
