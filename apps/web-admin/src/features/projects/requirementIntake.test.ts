import { expect, it } from "vitest";
import { REQUIRED_FIELDS, recognizeRequirement } from "./requirementIntake";

it("recognizes explicit fields and does not treat pricing as required", () => {
  const result = recognizeRequirement(
    "项目名称：豆包小程序人评；业务类型：标注；客户：字节；计价方式：计件；规则文档：https://example.com/rules",
  );

  expect(result.fields["项目名称"]).toBe("豆包小程序人评");
  expect(result.fields["业务类型"]).toBe("标注");
  expect(result.fields["客户"]).toBe("字节");
  expect(result.fields["计价方式"]).toBe("计件");
  expect(result.fields["规则文档"]).toBe("https://example.com/rules");
  expect(result.doc).toBe("https://example.com/rules");
  expect(REQUIRED_FIELDS).toEqual(["项目名称", "业务类型", "客户"]);
  expect(REQUIRED_FIELDS).not.toContain("计价方式");
});
