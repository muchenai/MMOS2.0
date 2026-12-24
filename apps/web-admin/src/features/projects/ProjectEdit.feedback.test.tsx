import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { fillDateInput } from "../../test/dateInput";
import { ProjectEdit } from "./ProjectForms";
import { projectFixture } from "../../test/fixtures";
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: vi.fn(async () => ({ data: { count: 0, items: [] }, response: new Response() })) } }));

it("disables saving unchanged values and disables it again when an edit is reverted", () => {
  render(<ProjectEdit project={{ ...projectFixture, remarks: "原备注" }} onSaved={() => {}} onDenied={() => {}} onCancel={() => {}} />);
  const save = screen.getByRole("button", { name: "保存项目" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("备注"), { target: { value: "新备注" } });
  expect(save).toBeEnabled();
  fireEvent.change(screen.getByLabelText("备注"), { target: { value: "原备注" } });
  expect(save).toBeDisabled();
});

it("PRJ-07 & PRJ-08: blocks ended_on earlier than started_on and right-aligns footer with Cancel left of Save", async () => {
  render(
    <ProjectEdit
      project={{ ...projectFixture, confidentiality_level: "L1", started_on: "2026-10-10", ended_on: "2026-10-20" }}
      onSaved={() => {}}
      onDenied={() => {}}
      onCancel={() => {}}
    />,
  );
  const cancelBtn = screen.getByRole("button", { name: "取消编辑" });
  const saveBtn = screen.getByRole("button", { name: "保存项目" });
  const footer = cancelBtn.parentElement!;
  expect(footer).toBe(saveBtn.parentElement);
  expect(footer).toHaveStyle({ justifyContent: "flex-end" });
  const buttons = Array.from(footer.querySelectorAll("button")).map((b) => b.textContent?.trim());
  expect(buttons).toEqual(["取消编辑", "保存项目"]);

  fillDateInput(screen.getByLabelText("结束日期"), "2026-10-01");
  fireEvent.click(saveBtn);
  expect(await screen.findByText("结束日期不能早于开始日期")).toBeInTheDocument();
});
