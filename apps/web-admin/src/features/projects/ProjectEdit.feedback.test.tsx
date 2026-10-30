import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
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
