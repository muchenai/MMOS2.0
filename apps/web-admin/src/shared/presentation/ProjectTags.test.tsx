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
