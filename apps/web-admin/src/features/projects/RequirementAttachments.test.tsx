import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { RequirementAttachments, RequirementFiles } from "./RequirementAttachments";
import { checkRequirementUploads } from "./requirementUploadRules";

const { post, get } = vi.hoisted(() => ({ post:vi.fn(), get:vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post, GET: get } }));

it("keeps both screenshots in display order, retries just the failed item and never requests OCR", async () => {
  const change = vi.fn();
  const saved = (fileId: number) => ({ data: { file_id: fileId }, response: new Response() });
  post.mockResolvedValueOnce(saved(41))
    .mockResolvedValueOnce({error:{detail:"上传失败"}, response:new Response(null, { status:422 })})
    .mockResolvedValueOnce(saved(52));
  render(<RequirementAttachments onChange={change} />);
  const images = ["甲.png","乙.png"].map(name => new File(["png"], name, { type: "image/png" }));
  fireEvent.paste(screen.getByText("选择、拖入或粘贴附件"), {clipboardData:{files:images}});
  const retry = await screen.findByRole("button", { name: /重\s*试/ });
  expect(change).toHaveBeenLastCalledWith([41,0]);
  await expect(checkRequirementUploads(null,[41,0])).rejects.toThrow("请完成上传");
  fireEvent.click(retry);
  await waitFor(() => expect(change).toHaveBeenLastCalledWith([41,52]));
  fireEvent.click(screen.getAllByRole("button",{name:/上\s*移/})[1]);
  expect(change).toHaveBeenLastCalledWith([52,41]);
  fireEvent.click(screen.getAllByRole("button",{name:/移\s*除/})[0]);
  expect(change).toHaveBeenLastCalledWith([41]);
  expect(post).toHaveBeenCalledTimes(3);
  for (const call of post.mock.calls) expect(call[0]).toBe("/api/v1/annotation-projects/requirement-attachments");
});


it("uses the same frozen round for listing, previewing and downloading application materials", async () => {
  const response = (id: number) => ({ data: [{ file_id: id, name: id + ".png", content_type: "image/png", attachment_role: "ORIGINAL" }], response: new Response() });
  get.mockResolvedValueOnce(response(12)).mockResolvedValueOnce(response(32));
  const view = render(<RequirementFiles applicationId={8} submissionRound={1} />);
  const base = "/api/v1/annotation-projects/applications/8/attachments/";
  expect(await screen.findByText("12.png")).toHaveAttribute("href", base + "12?preview=false&submission_round=1");
  expect(screen.getByText("预览")).toHaveAttribute("href", base + "12?preview=true&submission_round=1");
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/applications/{application_id}/attachments", expect.objectContaining({
    params: { path: { application_id: 8 }, query: { submission_round: 1 } },
  }));
  view.rerender(<RequirementFiles applicationId={8} />);
  expect(screen.queryByText("12.png")).not.toBeInTheDocument();
  expect(await screen.findByText("32.png")).toHaveAttribute("href", base + "32?preview=false");
});
