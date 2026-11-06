import { fireEvent, render, screen } from "@testing-library/react";
import { Input } from "antd";
import { expect, it } from "vitest";
import { reasonTextAreaProps } from "@mmos/ui";

it("counts Unicode code points like the backend and clips pasted reasons at 1000", () => {
  render(<Input.TextArea aria-label="处理原因" {...reasonTextAreaProps} />);
  const input = screen.getByRole("textbox", { name: "处理原因" });
  fireEvent.change(input, { target: { value: "中😀e\u0301" } });
  expect(screen.getByText("4 / 1000")).toBeInTheDocument();
  fireEvent.change(input, { target: { value: "😀".repeat(1001) } });
  expect(input).toHaveValue("😀".repeat(1000));
  expect(screen.getByText("1000 / 1000")).toBeInTheDocument();
});

it("keeps an IME composition intact then applies the shared limit", () => {
  render(<Input.TextArea aria-label="处理原因" {...reasonTextAreaProps} />);
  const input = screen.getByRole("textbox", { name: "处理原因" });
  fireEvent.compositionStart(input);
  fireEvent.change(input, { target: { value: "中".repeat(1001) } });
  fireEvent.compositionEnd(input, { data: "中" });
  expect(input).toHaveValue("中".repeat(1000));
});
