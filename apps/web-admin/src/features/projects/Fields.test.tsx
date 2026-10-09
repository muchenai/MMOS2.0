import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Button, Form } from "antd";
import { expect, it, vi } from "vitest";
import { FieldDetails, FieldInputs } from "./Fields";
import {
  masterDataStatusLabel,
  projectStatusLabel,
  requirementGroups,
} from "./fieldDefinitions";
import { ApiError, errorText } from "./api";

it("keeps project lifecycle labels separate from master-data status labels", () => {
  expect(projectStatusLabel("WAITING_TRIAL")).toBe("待试标");
  expect(projectStatusLabel("CANCELLED")).toBe("已取消");
  expect(projectStatusLabel("")).toBe("—");
  expect(masterDataStatusLabel("ACTIVE")).toBe("启用");
  expect(masterDataStatusLabel("WAITING_TRIAL")).toBe("未知状态");
});

it("shows colored business categories and security labels without implying access control", () => {
  render(<FieldDetails fields={[{ name: "business_type", label: "业务类型" }, { name: "confidentiality_level", label: "密级标记" }]} values={{ business_type: "语音标注", confidentiality_level: "L2" }} />);
  expect(screen.getByText("语音标注").closest(".erp-value-tag")).not.toBeNull();
  expect(screen.getByText("L2").closest(".erp-value-tag")).not.toBeNull();
});

it("rejects unsafe document URLs before submission and renders validation arrays safely", async () => {
  const submit = vi.fn();
  render(
    <Form layout="vertical" onFinish={submit}>
      <FieldInputs fields={[{ name: "url", label: "规则文档", kind: "url" }]} />
      <Button htmlType="submit">保存字段</Button>
    </Form>,
  );
  fireEvent.change(screen.getByLabelText("规则文档"), {
    target: { value: "javascript:alert(1)" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存字段" }));
  expect(
    await screen.findByText("文档链接仅支持 http 或 https"),
  ).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
  expect(
    errorText([{ msg: "请输入合法日期", loc: ["body", "started_on"] }]),
  ).toContain("请输入合法日期");
  expect(new ApiError(422, [{ msg: { invalid: true } }]).message).not.toContain(
    "[object Object]",
  );
});

it("uses real boolean and null values for optional personnel requirements", async () => {
  const submit = vi.fn();
  render(
    <Form
      layout="vertical"
      initialValues={{ accepts_part_time: false, resource_start_date: null }}
      onFinish={submit}
    >
      <FieldInputs
        fields={requirementGroups[1].fields.filter((field) =>
          ["accepts_part_time", "resource_start_date"].includes(field.name),
        )}
      />
      <Button htmlType="submit">保存字段</Button>
    </Form>,
  );
  expect(screen.getByLabelText("资源开始日期")).toHaveValue("");
  fireEvent.mouseDown(screen.getByLabelText("接受兼职"));
  fireEvent.click(await screen.findByText("是"));
  fireEvent.click(screen.getByRole("button", { name: "保存字段" }));
  await waitFor(() =>
    expect(submit).toHaveBeenCalledWith({
      accepts_part_time: true,
      resource_start_date: null,
    }),
  );
});

it("only renders HTTP(S) document links with isolated opener", () => {
  const { rerender } = render(
    <FieldDetails
      fields={[{ name: "url", label: "文档", kind: "url" }]}
      values={{ url: "javascript:alert(1)" }}
    />,
  );
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  rerender(
    <FieldDetails
      fields={[{ name: "url", label: "文档", kind: "url" }]}
      values={{ url: "https://example.com/rules" }}
    />,
  );
  expect(screen.getByRole("link")).toHaveAttribute(
    "rel",
    "noopener noreferrer",
  );
});

it("requires choosing a pricing method from exactly four options", async () => {
  const submit = vi.fn();
  render(
    <Form onFinish={submit}>
      <FieldInputs fields={requirementGroups[0].fields.filter((field) => field.name === "pricing_method")} compact />
      <Button htmlType="submit">保存计价</Button>
    </Form>,
  );
  const pricing = screen.getByRole("combobox", { name: "计价方式" });
  expect(screen.queryByRole("textbox", { name: "计价方式" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存计价" }));
  expect(await screen.findByText("请选择计价方式")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
  fireEvent.mouseDown(pricing);
  expect(Array.from(document.querySelectorAll(".ant-select-item-option-content"), (item) => item.textContent))
    .toEqual(["包时", "包天", "包月", "计件"]);
  fireEvent.click(screen.getByText("计件", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "保存计价" }));
  await waitFor(() => expect(submit).toHaveBeenCalledWith({ pricing_method: "计件" }));
});

it("requires reselection before saving an unsupported historical pricing value", async () => {
  const submit = vi.fn();
  render(
    <Form initialValues={{ pricing_method: "按量" }} onFinish={submit}>
      <FieldInputs fields={requirementGroups[0].fields.filter((field) => field.name === "pricing_method")} compact />
      <Button htmlType="submit">保存计价</Button>
    </Form>,
  );
  fireEvent.click(screen.getByRole("button", { name: "保存计价" }));
  expect(await screen.findByText("请选择有效的计价方式")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "计价方式" }));
  fireEvent.click(screen.getByText("包月", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "保存计价" }));
  await waitFor(() => expect(submit).toHaveBeenCalledWith({ pricing_method: "包月" }));
});
