import { expect, it } from "vitest";
import { recognizeRequirement } from "./recognizeRequirement";

it("separates comma-delimited labels without truncating commas inside a value", () => {
  const result = recognizeRequirement(
    "项目名称：语音标注，客户：原文客户，业务类型：标注，计价方式：计件；领域知识：语言、医学",
  );

  expect(result).toEqual({
    customerName: "原文客户",
    fields: {
      name: "语音标注",
      business_type: "标注",
      pricing_method: "计件",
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

it.each(["按量", "按人天", "包周", "计件或包天", ""])(
  "does not fill an unsupported pricing method: %s",
  (value) => {
    expect(recognizeRequirement(`计价方式：${value}`).fields).not.toHaveProperty("pricing_method");
  },
);

it.each(["包时", "包天", "包月", "计件"])(
  "fills a supported pricing method: %s",
  (value) => {
    expect(recognizeRequirement(`计价方式： ${value} `).fields).toEqual({ pricing_method: value });
  },
);
