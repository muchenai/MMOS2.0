import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EnumTag } from "./EnumTag";
import { enumLabel, enumOptions, enumPresentation } from "./enumPresentation";

describe("business value presentation", () => {
  it("builds filter options from the same labels used by tags", () => {
    const options = enumOptions("acceptance");
    expect(options.map(option => option.value)).toEqual(["DRAFT", "SUBMITTED", "INTERNAL_APPROVED", "NEEDS_CHANGES", "WITHDRAWN", "PROCESSING", "ACCEPTED", "VOIDED"]);
    for (const option of options) expect(option.label).toBe(enumLabel("acceptance", option.value));
    expect(options.find(option => option.value === "NEEDS_CHANGES")?.label).toBe("待修改");
  });
  it("keeps ordinary categories quiet while approval states retain semantic color", () => {
    render(<><EnumTag domain="businessType" value="语音标注" /><EnumTag domain="todo" value="PENDING" /></>);
    expect(screen.getByText("语音标注").closest(".ant-tag")).toHaveClass("ant-tag-default");
    expect(screen.getByText("待处理").closest(".ant-tag")).toHaveClass("ant-tag-warning");
  });
  it('distinguishes pending execution, real success and partial failure in synchronization', () => {
    expect(enumPresentation('directoryBatch', 'CONFIRMED')).toMatchObject({ label: '已确认待执行', tone: 'attention' });
    expect(enumPresentation('directoryBatch', 'SUCCEEDED')).toMatchObject({ label: '全部成功', tone: 'success' });
    expect(enumPresentation('directoryBatch', 'PARTIAL_FAILED')).toMatchObject({ label: '部分失败', tone: 'error' });
  });
  it('keeps HR cutoff, pending approval and unverified probation distinct from successful application', () => {
    expect(enumPresentation('hrExecution', 'BEFORE_CUTOFF')).toEqual({ label: '启用前审批', tone: 'neutral' });
    expect(enumPresentation('hrExecution', 'PENDING_APPROVAL')).toEqual({ label: '待审批通过', tone: 'attention' });
    expect(enumPresentation('hrExecution', 'PROCESSED')).toEqual({ label: '事件处理完成', tone: 'processing' });
    expect(enumPresentation('hrExecution', 'APPLIED')).toEqual({ label: '已生效', tone: 'success' });
    expect(enumPresentation('probation', 'UNKNOWN')).toEqual({ label: '未确认', tone: 'neutral' });
    expect(enumPresentation('probation', 'PROBATION')).toEqual({ label: '试用期', tone: 'attention' });
    expect(enumPresentation('probation', 'REGULAR')).toEqual({ label: '已转正', tone: 'success' });
  });
  it("labels scoped read permissions without claiming full access", () => {
    render(<EnumTag domain="permissionScope" value="restricted" />);
    expect(screen.getByText("限定部门 / 人员范围")).toBeInTheDocument();
  });
  it("distinguishes operating, waiting startup and paused project colors", () => {
    render(<><EnumTag domain="project" value="OPERATING" /><EnumTag domain="project" value="WAITING_START" /><EnumTag domain="project" value="PAUSED" /></>);
    expect(screen.getByText("进行中")).toBeInTheDocument();
    expect(enumPresentation("project", "OPERATING").tone).toBe("processing");
    expect(screen.getByText("待启动")).toHaveClass("ant-tag-cyan");
    expect(screen.getByText("已暂停")).toHaveClass("ant-tag-warning");
  });
  it("keeps project history and current trial outcomes distinct", () => {
    expect(enumPresentation("project", "TRIAL_SUCCEEDED")).toMatchObject({ label: "试标成功", tone: "success" });
    expect(enumPresentation("project", "TRIAL_FAILED")).toMatchObject({ label: "试标失败", tone: "error" });
    expect(enumPresentation("project", "RETROSPECTIVE")).toMatchObject({ label: "复盘中", tone: "attention" });
    expect(enumPresentation("project", "ENDED")).toMatchObject({ label: "试标失败已结束", tone: "neutral" });
    expect(enumPresentation("trialResult", "FAILURE")).toMatchObject({ label: "失败", tone: "error" });
  });

  it("renders normal closure as successful project end distinct from trial end", () => {
    render(<><EnumTag domain="project" value="CLOSED" /><EnumTag domain="project" value="ENDED" /></>);
    expect(screen.getByText("项目结束").closest(".ant-tag")).toHaveClass("ant-tag-success");
    expect(screen.getByText("试标失败已结束").closest(".ant-tag")).toHaveClass("ant-tag-default");
  });

  it("does not imply a permission configuration is already enforced", () => {
    expect(enumPresentation("permissionConfig", "ACTIVE")).toMatchObject({ label: "启用配置", tone: "processing" });
    expect(enumPresentation("person", "ACTIVE")).toMatchObject({ label: "启用", tone: "success" });
  });

  it("labels historical personnel states and actual review decisions", () => {
    expect(enumPresentation("person", "PROBATION")).toMatchObject({ label: "试用期", tone: "attention" });
    expect(enumPresentation("person", "RESIGNED")).toMatchObject({ label: "已离职", tone: "neutral" });
    expect(enumPresentation("todo", "APPROVED")).toMatchObject({ label: "已通过", tone: "success" });
    expect(enumPresentation("todo", "RETURNED")).toMatchObject({ label: "已退回", tone: "error" });
  });

  it("translates workflow types and preserves unknown values for diagnosis", () => {
    expect(enumPresentation("initiationMethod", "DIRECT")).toMatchObject({ label: "直接立项", tone: "neutral" });
    expect(enumPresentation("directoryClassification", "CONFLICT")).toMatchObject({ label: "冲突", tone: "error" });
    expect(enumPresentation("directoryBatch", "SOMETHING_NEW")).toEqual({
      label: "未知状态", tone: "neutral", rawValue: "SOMETHING_NEW",
    });
    expect(enumPresentation("project", null)).toEqual({ label: "—", tone: "neutral" });
  });

  it("renders labelled tags and a quiet empty value", () => {
    render(<><EnumTag domain="application" value="SUBMITTED" /><EnumTag domain="trial" value={null} /></>);
    expect(screen.getByText("待审核")).toBeInTheDocument();
    expect(screen.getByText("待审核").closest(".ant-tag")).not.toBeNull();
    expect(screen.getByText("—").closest(".ant-tag")).toBeNull();
  });
});
