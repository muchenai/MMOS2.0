import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@enterprise-erp/ui";

describe("AppShell", () => {
  it("renders grouped navigation and reports the selected child path", () => {
    const navigate = vi.fn();

    render(
      <AppShell
        title="MMOS 2.0"
        currentLabel="项目主库"
        displayName="测试员工"
        items={[
          { key: "/", label: "工作台" },
          {
            key: "project-center",
            label: "项目中心",
            children: [{ key: "/projects", label: "项目主库" }],
          },
        ]}
        activeKey="/projects"
        onNavigate={navigate}
        onLogout={vi.fn()}
      >
        <p>内容</p>
      </AppShell>,
    );

    fireEvent.click(screen.getByRole("menuitem", { name: "项目主库" }));
    expect(navigate).toHaveBeenCalledWith("/projects");
    expect(screen.getByText("项目中心")).toBeInTheDocument();
    expect(screen.getByText("项目主库", { selector: "strong" })).toBeInTheDocument();
  });
});
