import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { RecruitmentRequestForm } from "./RecruitmentRequestForm";
import type { RecruitmentOptions } from "./api";

const options: RecruitmentOptions = {
  applicant_id: 1, applicant_name: "张经理", department_id: 2, department_name: "开发部",
  conditional_fields: ["project_overview", "confidentiality", "written_test", "face_verification"],
  required_conditional_fields: ["project_overview", "confidentiality"],
  fixed_options: { capability_direction: ["AI"], priority: ["常规招聘"], employment_types: ["全职"], currently_employed: ["不限"], majors: ["不限"], institution_levels: ["不限"], keywords: ["不限"], gender: ["不限"], job_hopping: ["不限"], education: ["不限"], experience: ["不限"], confidentiality: ["L1"] },
  positions: [], work_locations: [], ownerships: [], reviewers: [], hr_people: [],
  capabilities: { can_submit: true, can_review: false, can_assign: false, can_resubmit: false, can_reassign: false, can_retry: false },
};
it("locks project ownership while global forms retain the selector", () => {
  const scoped = { ...options, ownerships: [{ type: "PROJECT" as const, id: 12, name: "当前项目" }, { type: "PROJECT" as const, id: 13, name: "其他项目" }] };
  render(<AppProviders><RecruitmentRequestForm options={scoped} projectId={12} onSubmit={vi.fn()} pending={false} /></AppProviders>);
  expect(screen.getByLabelText("需求归属")).toHaveValue("当前项目");
  expect(screen.getByLabelText("需求归属")).toHaveAttribute("readonly");
});
it("uses server department applicability and preserves mandatory validation before submission", async () => {
  const submit = vi.fn();
  render(<AppProviders><RecruitmentRequestForm options={options} onSubmit={submit} pending={false} /></AppProviders>);
  expect(screen.getByDisplayValue("张经理")).toBeInTheDocument();
  expect(screen.getByLabelText("项目概览")).toBeInTheDocument();
  expect(screen.getByLabelText("是否需要人脸验证")).toBeInTheDocument();
  expect(screen.queryByLabelText("有无需要自带设备（耳机、电脑等）")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("请填写项目概览")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
});

it("rejects fractional headcount without rounding it into a valid request", async () => {
  render(<AppProviders><RecruitmentRequestForm options={options} onSubmit={vi.fn()} pending={false} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("人数"), { target: { value: "1.5" } });
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("人数必须为大于零的整数")).toBeInTheDocument();
});

it("rejects negative and zero headcount with the positive-integer error instead of required prompt", async () => {
  const submit = vi.fn();
  render(<AppProviders><RecruitmentRequestForm options={options} onSubmit={submit} pending={false} /></AppProviders>);
  const input = screen.getByLabelText("人数");
  fireEvent.change(input, { target: { value: "-5" } });
  fireEvent.blur(input);
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("人数必须为大于零的整数")).toBeInTheDocument();
  expect(screen.queryByText("请填写人数")).not.toBeInTheDocument();
  fireEvent.change(input, { target: { value: "0" } });
  fireEvent.blur(input);
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("人数必须为大于零的整数")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
});

it("rejects whitespace-only required url fields", async () => {
  const submit = vi.fn();
  render(<AppProviders><RecruitmentRequestForm options={options} onSubmit={submit} pending={false} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("项目概览"), { target: { value: "   " } });
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("请填写项目概览")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
});

it("rejects excessive headcount and dotless localhost urls, and supports explicit cancel", async () => {
  const submit = vi.fn();
  const cancel = vi.fn();
  render(<AppProviders><RecruitmentRequestForm options={options} onSubmit={submit} onCancel={cancel} pending={false} /></AppProviders>);
  const headcount = screen.getByLabelText("人数");
  fireEvent.change(headcount, { target: { value: "10000" } });
  fireEvent.change(screen.getByLabelText("项目概览"), { target: { value: "http://localhost/spec" } });
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("人数不能超过 9999")).toBeInTheDocument();
  expect(await screen.findByText("请输入有效的 HTTP(S) 链接")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
  expect(cancel).toHaveBeenCalledTimes(1);
});

it("renders project_overview as a single-line url input with link placeholder and populates placeholders across selects and inputs", async () => {
  const submit = vi.fn();
  const { container } = render(
    <AppProviders>
      <RecruitmentRequestForm options={options} onSubmit={submit} pending={false} />
    </AppProviders>,
  );

  const overview = screen.getByLabelText("项目概览");
  expect(overview.tagName).toBe("INPUT");
  expect(overview).toHaveAttribute("placeholder", "请粘贴项目概览飞书文档链接（https://...）");

  const writtenTest = screen.getByLabelText("招聘笔试题");
  expect(writtenTest.tagName).toBe("INPUT");
  expect(writtenTest).toHaveAttribute("placeholder", "请粘贴招聘笔试题链接（https://...）");

  expect(screen.getByLabelText("人数")).toHaveAttribute("placeholder", "请输入招聘人数（1–9999 的正整数）");
  expect(screen.getByLabelText("年龄")).toHaveAttribute("placeholder", "例如：20–35岁，或填写不限");
  expect(screen.getByLabelText("是否需要人脸验证")).toHaveAttribute("placeholder", "例如：需要 / 不需要，或说明验证方式");

  const placeholders = Array.from(container.querySelectorAll(".ant-select-placeholder")).map(el => el.textContent);
  expect(placeholders).toEqual(
    expect.arrayContaining([
      "请选择工作地点",
      "请选择岗位",
      "请选择需求归属",
      "请选择能力方向",
      "请选择申请优先级",
      "请选择用工类型",
      "请选择职场密级要求",
    ]),
  );

  fireEvent.change(overview, { target: { value: "这是一个中文项目说明而非链接" } });
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("请输入有效的 HTTP(S) 链接")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
});
