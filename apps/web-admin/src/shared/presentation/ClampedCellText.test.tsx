import { ConfigProvider } from "antd";
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { ClampedCellText } from "@mmos/ui";

function renderUi(ui: React.ReactNode) {
  return render(<ConfigProvider theme={{ token: { motion: false } }}>{ui}</ConfigProvider>);
}

it("clamps long text while preserving full DOM text and shows scrollable tooltip on hover", async () => {
  const longText = "第一段很长的变更说明，用来验证默认最多两行截断并在悬停时弹出完整预览，同时保留完整DOM文本供无障碍和单测读取。";
  renderUi(<ClampedCellText text={longText} />);

  const cell = screen.getByText(longText);
  expect(cell).toHaveClass("erp-clamped-cell-text");

  fireEvent.mouseEnter(cell);
  const tooltip = await screen.findByRole("tooltip");
  expect(tooltip).toHaveTextContent(longText);
  expect(tooltip.querySelector(".erp-clamped-cell-tooltip")).not.toBeNull();
});

it("renders empty fallback without clamping or tooltip when value is empty", () => {
  const { rerender } = renderUi(<ClampedCellText text={null} />);
  expect(screen.getByText("—")).not.toHaveClass("erp-clamped-cell-text");
  fireEvent.mouseEnter(screen.getByText("—"));
  expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();

  rerender(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ClampedCellText text="" emptyText="未记录" />
    </ConfigProvider>,
  );
  expect(screen.getByText("未记录")).not.toHaveClass("erp-clamped-cell-text");
});

it("supports rich children and custom line count while preserving links", async () => {
  renderUi(
    <ClampedCellText lines={3}>
      <ul>
        <li>
          合同编号 OLD-001 → NEW-002
          <a href="/api/v1/hr/historical-contracts/1/pdf">查看更正后原件</a>
        </li>
      </ul>
    </ClampedCellText>,
  );

  const link = screen.getByRole("link", { name: "查看更正后原件" });
  const container = link.closest(".erp-clamped-cell-text") as HTMLElement | null;
  expect(container).not.toBeNull();
  expect(container?.style.getPropertyValue("--erp-clamp-lines")).toBe("3");

  fireEvent.mouseEnter(container!);
  const tooltip = await screen.findByRole("tooltip");
  expect(tooltip).toHaveTextContent("合同编号 OLD-001 → NEW-002");
});
