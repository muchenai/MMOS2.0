import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { EnumTag } from "./EnumTag";
import { enumPresentation } from "./enumPresentation";

it("gives the four security levels distinct fixed colors and preserves legacy labels", () => {
  for (const [value, tone] of [["L1", "processing"], ["L2", "purple"], ["L3", "attention"], ["L4", "error"]] as const)
    expect(enumPresentation("security", value)).toMatchObject({ label: value, tone });
  expect(enumPresentation("security", "内部-L2").label).toBe("内部-L2");
});

it("renders neutral business categories and semantic returned-state tags", () => {
  render(<><EnumTag domain="businessType" value="标采" /><EnumTag domain="application" value="RETURNED" /></>);
  expect(screen.getByText("标采")).toHaveClass("ant-tag-default");
  expect(screen.getByText("已退回")).toHaveClass("ant-tag-error");
});

it("distinguishes main projects and subprojects with dedicated projectType tags", () => {
  expect(enumPresentation("projectType", "ORDINARY")).toEqual({ label: "主项目", tone: "neutral" });
  expect(enumPresentation("projectType", "SUBPROJECT")).toEqual({ label: "子项目", tone: "purple" });
  expect(enumPresentation("projectType", "OTHER")).toEqual({ label: "未知类型", tone: "neutral", rawValue: "OTHER" });
  render(<><EnumTag domain="projectType" value="ORDINARY" /><EnumTag domain="projectType" value="SUBPROJECT" /></>);
  expect(screen.getByText("主项目")).toHaveClass("ant-tag-default");
  expect(screen.getByText("子项目")).toHaveClass("ant-tag-purple");
});
