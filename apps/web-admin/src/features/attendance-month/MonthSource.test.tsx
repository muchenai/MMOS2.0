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
