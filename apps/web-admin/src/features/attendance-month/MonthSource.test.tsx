import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { MonthSource } from "./MonthSource";
const api = vi.hoisted(() => ({ create: vi.fn() }));
vi.mock("./api", () => ({ monthApi: api }));
it("preserves the source template line breaks and offers a blank download", () => {
  const headers = ["员工编号*", "成员*", "员工类型\n（线上/线下）*"];
  render(
    <AppProviders>
      <MonthSource ownerId={3} month="2026-12" headers={headers} onCreated={vi.fn()} onDenied={vi.fn()} />
    </AppProviders>,
  );
  expect(screen.getByRole("link", { name: "下载模板" })).toHaveAttribute("download", "月度出勤模板.xlsx");
  fireEvent.click(screen.getByText("查看固定 10 列模板要求"));
  expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual(headers);
});
it("does not navigate to a late submitted change after permission revocation", async () => {
  let resolve!: (value: unknown) => void;
  api.create.mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const created = vi.fn();
  render(
    <AppProviders>
      <MonthSource
        ownerId={3}
        month="2026-10"
        headers={[]}
        onCreated={created}
        onDenied={() => {}}
      />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("飞书出勤表格链接"), {
    target: { value: "https://example.feishu.cn/sheets/doc?sheet=one" },
  });
  fireEvent.click(screen.getByRole("button", { name: "读取并预览出勤表" }));
  await waitFor(() => expect(api.create).toHaveBeenCalled());
  await act(async () =>
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)),
  );
  await act(async () => resolve({ id: 1 }));
  expect(created).not.toHaveBeenCalled();
});
