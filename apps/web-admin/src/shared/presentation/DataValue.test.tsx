import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { CodeValue, DateTimeValue } from "./DataValue";
import { formatDateTime } from "./dateTime";

it("shows copyable identifiers and a quiet placeholder for missing values", () => {
  render(<><CodeValue value="PRJ-001" /><CodeValue value={null} /><CodeValue value="-" /><CodeValue value="—" /></>);
  expect(screen.getByText("PRJ-001")).toBeInTheDocument();
  expect(screen.getByText("PRJ-001").closest(".erp-code-value")).not.toBeNull();
  const placeholders = screen.getAllByText("—");
  expect(placeholders).toHaveLength(3);
  for (const node of placeholders) {
    expect(node.closest(".erp-code-value")).toBeNull();
  }
});

it("formats backend timestamps consistently in the platform timezone", () => {
  expect(formatDateTime("2026-09-29T00:05:00Z")).toBe("2026-09-29 08:05");
  expect(formatDateTime(null)).toBe("—");
  render(<DateTimeValue value="2026-09-29T00:05:00Z" />);
  expect(screen.getByText("2026-09-29 08:05")).toBeInTheDocument();
});
