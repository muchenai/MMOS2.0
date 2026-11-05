import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { FilePreviewLink } from "./FilePreviewLink";
import { PERMISSIONS_CHANGED_EVENT } from "../../features/projects/permissions";
const get = vi.hoisted(() => vi.fn());
vi.mock("../api/client", () => ({
  erpApi: { GET: get },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));
const info = {
  name: "截图.png",
  content_type: "image/png",
  size: 8,
  preview_kind: "image",
};
beforeEach(() => {
  get.mockReset();
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = vi.fn(() => "blob:preview-test");
      static revokeObjectURL = vi.fn();
    },
  );
});
afterEach(() => vi.unstubAllGlobals());
it("loads only on click and releases protected bytes when permissions change", async () => {
  get
    .mockResolvedValueOnce({ data: info, response: new Response() })
    .mockResolvedValueOnce({
      data: new Blob(["fake"], { type: "image/png" }),
      response: new Response(),
    });
  render(
    <AppProviders>
      <FilePreviewLink fileId={42} label="查看截图" />
    </AppProviders>,
  );
  expect(get).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看截图" }));
  const image = await screen.findByAltText("截图.png");
  fireEvent.load(image);
  expect(get).toHaveBeenCalledWith(
    "/api/v1/integrations/files/{file_id}/info",
    expect.objectContaining({ params: { path: { file_id: 42 } } }),
  );
  expect(screen.getByRole("link", { name: "下载原文件" })).toHaveAttribute(
    "href",
    "/api/v1/integrations/files/42/download",
  );
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() =>
    expect(screen.queryByAltText("截图.png")).not.toBeInTheDocument(),
  );
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview-test");
});
it("does not publish a late response after the viewer closes", async () => {
  let complete!: (value: unknown) => void;
  get.mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  render(
    <AppProviders>
      <FilePreviewLink fileId={42} label="查看截图" />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "查看截图" }));
  fireEvent.click(await screen.findByRole("button", { name: "关闭" }));
  await act(async () => complete({ data: info, response: new Response() }));
  expect(get).toHaveBeenCalledTimes(1);
  expect(URL.createObjectURL).not.toHaveBeenCalled();
});
it("keeps unsupported files downloadable without requesting preview bytes", async () => {
  get.mockResolvedValue({
    data: { ...info, name: "测算.xlsx", preview_kind: "unsupported" },
    response: new Response(),
  });
  render(
    <AppProviders>
      <FilePreviewLink fileId={43} />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "查看附件" }));
  expect(
    await screen.findByText("该文件暂不支持在线预览，可下载原文件查看。"),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "下载原文件" })).toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});
it("clears protected metadata and download links after a denied content request", async () => {
  get
    .mockResolvedValueOnce({ data: info, response: new Response() })
    .mockResolvedValueOnce({
      error: { detail: "secret internal detail" },
      response: new Response(null, { status: 403 }),
    });
  render(
    <AppProviders>
      <FilePreviewLink fileId={42} />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "查看附件" }));
  expect(await screen.findByText("当前无权查看此文件。")).toBeInTheDocument();
  expect(
    screen.queryByRole("link", { name: "下载原文件" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("secret internal detail")).not.toBeInTheDocument();
});
