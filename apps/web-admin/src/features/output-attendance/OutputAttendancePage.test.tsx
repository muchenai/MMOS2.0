import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import OutputAttendancePage from "./OutputAttendancePage";

vi.mock("../output/OutputPage", () => ({
  default: ({ path }: { path: string }) => <div>产出内容 {path}</div>,
}));
vi.mock("../attendance-month/AttendanceMonthPage", () => ({
  default: ({ path }: { path: string }) => <div>出勤内容 {path}</div>,
}));

const capabilities = {
  ...EMPTY_CAPABILITIES,
  operations: {
    "annotation.view_project_output": true,
    "annotation.view_monthly_attendance": true,
  },
};

it("combines both tabs and changes routes when switching", async () => {
  const navigate = vi.fn();
  render(
    <OutputAttendancePage
      path="/output-attendance"
      capabilities={capabilities}
      navigate={navigate}
    />,
  );
  expect(screen.queryByRole("heading", { name: "产出出勤" })).not.toBeInTheDocument();
  expect(await screen.findByText("产出内容 /outputs")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "出勤提报" }));
  expect(navigate).toHaveBeenCalledWith("/attendance");
});

it.each([
  ["/outputs/projects/12", "产出收集", "产出内容 /outputs/projects/12"],
  [
    "/attendance/month-changes/3",
    "出勤提报",
    "出勤内容 /attendance/month-changes/3",
  ],
])("keeps existing detail links usable: %s", async (path, tab, content) => {
  render(
    <OutputAttendancePage
      path={path}
      capabilities={capabilities}
      navigate={vi.fn()}
    />,
  );
  expect(screen.getByRole("tab", { name: tab })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(await screen.findByText(content)).toBeVisible();
  expect(screen.getByRole("region", { name: "产出出勤" })).not.toHaveAttribute("id", "page-title");
});

it("opens attendance by default for an attendance-only account", async () => {
  render(
    <OutputAttendancePage
      path="/output-attendance"
      capabilities={{
        ...capabilities,
        operations: { "annotation.submit_monthly_attendance": true },
      }}
      navigate={vi.fn()}
    />,
  );
  expect(
    screen.queryByRole("tab", { name: "产出收集" }),
  ).not.toBeInTheDocument();
  expect(await screen.findByText("出勤内容 /attendance")).toBeVisible();
  const list = screen.getByRole("region", { name: "产出出勤" });
  expect(list).toHaveAttribute("id", "page-title");
  list.focus();
  expect(list).toHaveFocus();
});

it("denies a revoked detail route instead of displaying an unrelated tab", () => {
  render(
    <OutputAttendancePage
      path="/attendance/month-changes/3"
      capabilities={{
        ...capabilities,
        operations: { "annotation.view_project_output": true },
      }}
      navigate={vi.fn()}
    />,
  );
  expect(screen.queryByText(/出勤内容/)).not.toBeInTheDocument();
  expect(screen.queryByText(/产出内容/)).not.toBeInTheDocument();
  expect(screen.getByText("对象不存在或当前账号无权访问")).toBeVisible();
});

it("hides both tabs after permissions are revoked", async () => {
  const view = render(
    <OutputAttendancePage
      path="/outputs"
      capabilities={capabilities}
      navigate={vi.fn()}
    />,
  );
  expect(await screen.findByText("产出内容 /outputs")).toBeVisible();
  view.rerender(
    <OutputAttendancePage
      path="/outputs"
      capabilities={EMPTY_CAPABILITIES}
      navigate={vi.fn()}
    />,
  );
  expect(screen.queryByRole("tab")).not.toBeInTheDocument();
  expect(screen.queryByText(/产出内容/)).not.toBeInTheDocument();
});

it("opens the attendance tab directly when /output-attendance?section=attendance is requested", async () => {
  window.history.replaceState(null, "", "/output-attendance?section=attendance");
  try {
    render(
      <OutputAttendancePage
        path="/output-attendance"
        capabilities={capabilities}
        navigate={vi.fn()}
      />,
    );
    expect(screen.getByRole("tab", { name: "出勤提报" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(await screen.findByText("出勤内容 /attendance")).toBeVisible();
  } finally {
    window.history.replaceState(null, "", "/");
  }
});
