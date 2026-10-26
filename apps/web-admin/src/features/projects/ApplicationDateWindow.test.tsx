import { act, render, screen } from "@testing-library/react";
import { Form } from "antd";
import type { FormInstance } from "antd";
import { afterEach, expect, it, vi } from "vitest";
import { ApplicationBusinessFields } from "./ApplicationBusinessFields";

afterEach(() => vi.useRealTimers());

it("rejects out-of-window dates and accepts inclusive boundaries in the application form", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-26T04:00:00Z"));
  let form: FormInstance;
  function Example() {
    [form] = Form.useForm();
    return <Form form={form}><ApplicationBusinessFields snapshot={{}} required={false} editable={false} loadPeople={async () => ({ count: 0, items: [] })} /></Form>;
  }
  render(<Example />);
  expect(screen.getByText("可选择今天前后两年以内的日期")).toBeVisible();
  for (const value of ["2024-10-25", "2028-10-27"]) {
    act(() => form.setFieldValue("start_date", value));
    await act(async () => { await expect(form.validateFields(["start_date"])).rejects.toMatchObject({ errorFields: [{ name: ["start_date"], errors: ["起始日期只能选择今天前后两年以内的日期"] }] }); });
  }
  for (const value of ["2024-10-26", "2028-10-26", null]) {
    act(() => form.setFieldValue("start_date", value));
    await act(async () => { await expect(form.validateFields(["start_date"])).resolves.toEqual({ start_date: value }); });
  }
});
