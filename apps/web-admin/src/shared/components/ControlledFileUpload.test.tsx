import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ControlledFileUpload } from "./ControlledFileUpload";
import { Form } from "antd";
import { ApiError } from "../../features/projects/api";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../api/client", () => ({ erpApi: { POST: post } }));
beforeEach(() => vi.resetAllMocks());

it("can mount an empty upload field controlled by Form", () => {
  render(<AppProviders><Form><Form.Item name="file"><ControlledFileUpload projectId={12} purpose="SIGNING" value={null} onChange={() => {}} /></Form.Item></Form></AppProviders>);
  expect(screen.getByRole("button", { name: "上传文件" })).toBeEnabled();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it("uploads a selected controlled file with project and purpose", async () => {
  post.mockResolvedValue({ data: { file_id: 42, original_name: "profit.xlsx", purpose: "PROFIT", size: 20, content_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }, response: new Response() });
  const changed = vi.fn();
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={null} onChange={changed} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  await waitFor(() => expect(changed).toHaveBeenCalledWith(42));
  const options = post.mock.calls[0][1];
  expect(post.mock.calls[0][0]).toBe("/api/v1/integrations/files");
  expect(options.bodySerializer().get("file").name).toBe("profit.xlsx");
  expect(options.bodySerializer().get("project_id")).toBe("12");
  expect(options.bodySerializer().get("purpose")).toBe("PROFIT");
});

it("retains the prior reference after upload failure", async () => {
  post.mockRejectedValue(new Error("上传中断"));
  const changed = vi.fn();
  const denied = vi.fn();
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={31} onChange={changed} onDenied={denied} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText("上传中断")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /已关联附件 #31/ })).toBeInTheDocument();
  expect(changed).not.toHaveBeenCalled();
  expect(denied).not.toHaveBeenCalled();
});

it.each([401, 403, 404])("propagates upload authorization denial %s without replacing the prior file", async status => {
  post.mockResolvedValue({ error: { detail: "附件权限已撤销" }, response: new Response(null, { status }) });
  const changed = vi.fn();
  const denied = vi.fn();
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={31} onChange={changed} onDenied={denied} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText("附件权限已撤销")).toBeVisible();
  expect(denied).toHaveBeenCalledWith(expect.any(ApiError));
  expect(denied.mock.calls[0][0].status).toBe(status);
  expect(changed).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /已关联附件 #31/ })).toBeVisible();
});

it("keeps upload denial local for existing consumers without onDenied", async () => {
  post.mockResolvedValue({ error: { detail: "附件权限已撤销" }, response: new Response(null, { status: 403 }) });
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="SIGNING" value={31} onChange={() => {}} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText("附件权限已撤销")).toBeVisible();
  expect(screen.getByRole("button", { name: /已关联附件 #31/ })).toBeVisible();
});

it.each([200, 403])("ignores a late upload response %s after unmount", async status => {
  let resolve!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(r => { resolve = r; }));
  const changed = vi.fn();
  const denied = vi.fn();
  const pending = vi.fn();
  const view = render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={null} onChange={changed} onDenied={denied} onPendingChange={pending} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(screen.getByRole("status")).toHaveTextContent("正在上传文件");
  view.unmount();
  pending.mockClear();
  await act(async () => resolve(status === 200 ? { data: { file_id: 42, original_name: "profit.xlsx" }, response: new Response() } : { error: { detail: "附件权限已撤销" }, response: new Response(null, { status }) }));
  expect(changed).not.toHaveBeenCalled();
  expect(denied).not.toHaveBeenCalled();
  expect(pending).not.toHaveBeenCalled();
});

function createClipboardData(files: File[], plainText = "") {
  return {
    items: files.map((file) => ({
      kind: "file",
      type: file.type,
      getAsFile: () => file,
    })),
    files,
    getData: (type: string) => (type === "text/plain" ? plainText : ""),
  };
}

it("uploads a pasted screenshot from the paste zone, normalizes generic filenames, and revokes preview URLs", async () => {
  const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:pasted-preview");
  const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  try {
    post.mockResolvedValue({
      data: {
        file_id: 88,
        original_name: "粘贴截图-20261210-133000.png",
        purpose: "EVIDENCE",
        size: 12,
        content_type: "image/png",
      },
      response: new Response(),
    });
    const changed = vi.fn();
    const view = render(
      <AppProviders>
        <ControlledFileUpload projectId={12} purpose="EVIDENCE" value={null} onChange={changed} />
      </AppProviders>,
    );
    const zone = screen.getByLabelText("验收截图粘贴区");
    const pasted = new File(["png-bytes"], "image.png", { type: "image/png" });
    fireEvent.paste(zone, { clipboardData: createClipboardData([pasted]) });
    await waitFor(() => expect(changed).toHaveBeenCalledWith(88));
    const uploadedFile = post.mock.calls[0][1].bodySerializer().get("file") as File;
    expect(uploadedFile.name).toMatch(/^粘贴截图-\d{8}-\d{6}\.png$/);
    expect(post.mock.calls[0][1].bodySerializer().get("purpose")).toBe("EVIDENCE");

    view.rerender(
      <AppProviders>
        <ControlledFileUpload projectId={12} purpose="EVIDENCE" value={88} onChange={changed} />
      </AppProviders>,
    );
    expect(screen.getByAltText(/粘贴截图-20261210-133000\.png 缩略图/)).toHaveAttribute(
      "src",
      "blob:pasted-preview",
    );
    expect(createUrl).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /^移\s*除$/ }));
    expect(changed).toHaveBeenCalledWith(null);
    await waitFor(() => expect(revokeUrl).toHaveBeenCalledWith("blob:pasted-preview"));
  } finally {
    createUrl.mockRestore();
    revokeUrl.mockRestore();
  }
});

it("rejects empty paste, unsupported image format, and oversized pasted screenshots while retaining prior value", async () => {
  const changed = vi.fn();
  render(
    <AppProviders>
      <ControlledFileUpload projectId={12} purpose="EVIDENCE" value={31} onChange={changed} />
    </AppProviders>,
  );
  const zone = screen.getByLabelText("验收截图粘贴区");

  fireEvent.paste(zone, { clipboardData: createClipboardData([], "纯文本") });
  expect(await screen.findByText("剪贴板中未检测到可上传的图片或文件")).toBeVisible();

  const gif = new File(["gif"], "anim.gif", { type: "image/gif" });
  fireEvent.paste(zone, { clipboardData: createClipboardData([gif]) });
  expect(await screen.findByText("验收依据截图仅支持 PNG、JPG、WEBP")).toBeVisible();

  const large = new File([new Uint8Array(2 * 1024 * 1024 + 1)], "", { type: "image/png" });
  fireEvent.paste(zone, { clipboardData: createClipboardData([large]) });
  expect(await screen.findByText("验收依据截图不能超过 2MB")).toBeVisible();

  expect(post).not.toHaveBeenCalled();
  expect(changed).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /已关联附件 #31/ })).toBeVisible();
});

it("routes defaultPasteTarget only for non-editable pure image pastes and never steals from focused sibling zones or background modals", async () => {
  post.mockImplementation((_path: string, options: { body: { purpose: string } }) =>
    Promise.resolve({
      data: {
        file_id: options.body.purpose === "EVIDENCE" ? 101 : 202,
        original_name: `${options.body.purpose}.png`,
        purpose: options.body.purpose,
        size: 10,
        content_type: "image/png",
      },
      response: new Response(),
    }),
  );
  const evidenceChanged = vi.fn();
  const acceptanceChanged = vi.fn();
  render(
    <AppProviders>
      <input aria-label="普通输入框" />
      <ControlledFileUpload
        projectId={12}
        purpose="EVIDENCE"
        value={null}
        defaultPasteTarget
        onChange={evidenceChanged}
      />
      <ControlledFileUpload
        projectId={12}
        purpose="ACCEPTANCE"
        value={null}
        onChange={acceptanceChanged}
      />
    </AppProviders>,
  );

  const img = new File(["img"], "", { type: "image/jpeg" });

  // 1. Pasting inside text input does not trigger defaultPasteTarget upload
  const textInput = screen.getByLabelText("普通输入框");
  textInput.focus();
  fireEvent.paste(textInput, { clipboardData: createClipboardData([img]) });
  expect(post).not.toHaveBeenCalled();

  // 2. Mixed text + image clipboard outside paste zone is ignored (e.g. Excel cell copy)
  textInput.blur();
  fireEvent.paste(document, { clipboardData: createClipboardData([img], "1000") });
  expect(post).not.toHaveBeenCalled();

  // 3. Focusing sibling paste zone routes paste exclusively to sibling uploader
  const siblingZone = screen.getByLabelText("验收单粘贴区");
  siblingZone.focus();
  fireEvent.paste(siblingZone, { clipboardData: createClipboardData([img]) });
  await waitFor(() => expect(acceptanceChanged).toHaveBeenCalledWith(202));
  expect(evidenceChanged).not.toHaveBeenCalled();
  expect(post).toHaveBeenCalledTimes(1);
  expect((post.mock.calls[0][1].bodySerializer().get("file") as File).name).toMatch(/\.jpg$/);

  // 4. Document-level pure image paste outside inputs & paste zones routes to defaultPasteTarget
  siblingZone.blur();
  fireEvent.paste(document, { clipboardData: createClipboardData([img]) });
  await waitFor(() => expect(evidenceChanged).toHaveBeenCalledWith(101));
  expect(post).toHaveBeenCalledTimes(2);

  // 5. When another visible Ant modal overlays the page, background defaultPasteTarget ignores paste
  const modalWrap = document.createElement("div");
  modalWrap.className = "ant-modal-wrap";
  modalWrap.style.zIndex = "1000";
  document.body.appendChild(modalWrap);
  try {
    fireEvent.paste(document, { clipboardData: createClipboardData([img]) });
    expect(post).toHaveBeenCalledTimes(2);
  } finally {
    modalWrap.remove();
  }
});
