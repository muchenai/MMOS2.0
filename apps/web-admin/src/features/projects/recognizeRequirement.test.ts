import { expect, it } from "vitest";
import { recognizeRequirement } from "./recognizeRequirement";

it("separates comma-delimited labels without truncating commas inside a value", () => {
  const result = recognizeRequirement(
    "项目名称：语音标注，客户：原文客户，业务类型：标注，计价方式：按量；领域知识：语言、医学",
  );

  expect(result).toEqual({
    customerName: "原文客户",
    fields: {
      name: "语音标注",
      business_type: "标注",
      pricing_method: "按量",
      domain_knowledge: "语言、医学",
    },
  });
});

it("recognizes a requirement ID from source text", () => {
  expect(recognizeRequirement("需求ID：REQ-2026-001\n需求名称：语音标注").fields).toMatchObject({
    requirement_code: "REQ-2026-001",
    name: "语音标注",
  });
});
