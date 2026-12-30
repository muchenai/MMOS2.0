import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectDetailMoreActions } from "./ProjectDetailMoreActions";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post } }));

function actions(canManualClose: boolean, onChanged = vi.fn()) {
  return <AppProviders><ProjectDetailMoreActions id={42} projectName="交付项目" version={9} flowRevision={7}
    canManualClose={canManualClose} canCreateChild={false} canAmend={false} canViewHistory={false}
    canReassign={false} lifecycleActions={[]} navigate={vi.fn()} onMode={vi.fn()} onChanged={onChanged} onDenied={vi.fn()} /></AppProviders>;
}

it("requires project-level permission and a reason before manually closing the current version", async () => {
  const onChanged = vi.fn();
  const view = render(actions(false));
  expect(screen.queryByRole("button", { name: "更多操作" })).not.toBeInTheDocument();
  view.rerender(actions(true, onChanged));
  fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
  fireEvent.click(await screen.findByText("项目结束"));
  const modal = within(await screen.findByRole("dialog"));
  expect(modal.getByText("交付项目")).toBeInTheDocument();
  const reason = modal.getByLabelText("结束原因");
  fireEvent.change(reason, { target: { value: "   " } });
  fireEvent.click(modal.getByText("确认结束"));
  await modal.findByText("请填写结束原因");
  expect(post).not.toHaveBeenCalled();
  post.mockResolvedValue({ data: { project_status: "CLOSED" }, response: new Response() });
  fireEvent.change(reason, { target: { value: "  交付终止  " } });
  fireEvent.click(modal.getByText("确认结束"));
  await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/manual-close", {
    params: { path: { project_id: 42 } },
    body: { version: 9, reason: "交付终止", idempotency_key: expect.any(String) },
  });
});
