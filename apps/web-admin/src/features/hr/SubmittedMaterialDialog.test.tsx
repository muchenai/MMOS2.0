import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { hrApi, type SubmittedOnboardingMaterial } from "./api";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";

vi.mock("./api", () => ({ hrApi: {
  submittedOnboardingMaterial: vi.fn(), correctMaterialContacts: vi.fn(), materialContactHistory: vi.fn(),
  correctMaterialEducation: vi.fn(), materialEducationHistory: vi.fn(),
  correctMaterialProfile: vi.fn(), materialProfileHistory: vi.fn(),
  correctMaterialAttachment: vi.fn(), materialAttachmentHistory: vi.fn(),
  revealOnboardingMaterialSensitive: vi.fn(),
} }));
const check = { state: "INCOMPLETE", missing_fields: ["学历证明附件"] } as const;
const access = {
  version: 0, blocked_reason: "",
  fields: [
    { key: "phone", label: "当前联系电话", value: null, max_length: 40 },
    { key: "address", label: "当前联系地址", value: "原地址", max_length: 300 },
  ],
} satisfies NonNullable<SubmittedOnboardingMaterial["contact_correction"]>;
const detail: SubmittedOnboardingMaterial = {
  recruitment_number: "QA-CONTACT", match_status: "已关联", match_issue: "", has_registered_binding: false,
  can_reveal_identity: false, can_reveal_bank: false,
  material_check: { state: "INCOMPLETE", missing_fields: ["当前联系电话", "学历证明附件"] },
  submitted_at: "2026-11-18T02:00:00Z", fields: [
    { label: "当前联系电话", value: null },
    { label: "工作地点", value: "线上" },
  ], attachments: [], contact_correction: access,
};
beforeEach(() => { vi.resetAllMocks(); });

it("saves only changed contact fields, rereads missing items and opens restricted history", async () => {
  const load = vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValueOnce(detail).mockResolvedValue({
    ...detail, contact_correction: { ...access, version: 1 }, material_check: { ...check, missing_fields: [...check.missing_fields] },
  });
  const save = vi.mocked(hrApi.correctMaterialContacts).mockResolvedValue({
    version: 1, material_check: { state: "INCOMPLETE", missing_fields: ["学历证明附件"] },
  });
  vi.mocked(hrApi.materialContactHistory).mockResolvedValue({ count: 1, items: [{
    actor_name: "测试人事", actor_id: 29, created_at: "2026-11-18T10:00:00Z", version: 1,
    reason: "本人核实", changes: [{ label: "当前联系电话", before: null, after: "0101" }],
  }] });
  const onSaved = vi.fn();
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} onSaved={onSaved} />);
  expect(await screen.findByText("已提供")).toBeInTheDocument();
  expect(screen.getByText("待补齐")).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "更正联系资料" }));
  fireEvent.change(screen.getByLabelText("当前联系电话"), { target: { value: "0101" } });
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "本人核实" } });
  fireEvent.click(screen.getByRole("button", { name: "保存更正" }));
  expect(await screen.findByText("联系资料已更正")).toBeInTheDocument();
  expect(save).toHaveBeenCalledWith(9, {
    expected_version: 0, changes: { phone: "0101" }, reason: "本人核实",
    request_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
  });
  expect(onSaved).toHaveBeenCalledOnce();
  expect(load).toHaveBeenCalledTimes(2);
  expect(await screen.findByText("学历证明附件")).toBeInTheDocument();
  expect(hrApi.materialContactHistory).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看更正记录" }));
  const history = await screen.findByRole("region", { name: "更正记录" });
  expect(await within(history).findByText(/未填写 → 0101/)).toBeInTheDocument();
  expect(within(history).getByText(/测试人事/)).toBeInTheDocument();
});

it("uses the same request on an uncertain retry and requires reloading after a conflict", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValueOnce(detail).mockResolvedValue({
    ...detail, contact_correction: { ...access, blocked_reason: "资料已建档，请通过飞书人员信息变更审批办理。", fields: [] },
  });
  const save = vi.mocked(hrApi.correctMaterialContacts).mockRejectedValueOnce(new Error("连接中断"))
    .mockRejectedValueOnce(new ApiError(409, "请重新读取最新资料"));
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  fireEvent.click(await screen.findByRole("button", { name: "更正联系资料" }));
  fireEvent.change(screen.getByLabelText("当前联系电话"), { target: { value: "021" } });
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "核对" } });
  fireEvent.click(screen.getByRole("button", { name: "保存更正" }));
  expect(await screen.findByText("连接中断")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存更正" }));
  const reload = await screen.findByRole("button", { name: "重新读取资料" });
  expect(save.mock.calls[0]).toEqual(save.mock.calls[1]);
  expect(screen.getByRole("button", { name: "保存更正" })).toBeDisabled();
  fireEvent.click(reload);
  expect(await screen.findByText(/资料已建档，请通过飞书/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "更正联系资料" })).toBeNull();
});

it("shows a read-only user's details without loading correction history or offering a write", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({ ...detail, contact_correction: null });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  await waitFor(() => expect(screen.getByText("QA-CONTACT")).toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "更正联系资料" })).toBeNull();
  expect(screen.queryByRole("button", { name: "查看更正记录" })).toBeNull();
  expect(hrApi.materialContactHistory).not.toHaveBeenCalled();
});

const educationAccess = {
  version: 0, has_history: false, blocked_reason: "",
  fields: [
    { key: "school", label: "学校", value: null, max_length: 180, options: [], needs_review: true },
    { key: "education", label: "学历", value: "本科", max_length: null, options: ["本科", "研究生", "硕士研究生"], needs_review: false },
  ],
} satisfies NonNullable<SubmittedOnboardingMaterial["education_correction"]>;

it("shows missing education fields, saves through the education route and reloads the checklist", async () => {
  const original = { ...detail, education_correction: educationAccess };
  const updated = { ...original, education_correction: { ...educationAccess, version: 1, has_history: true } };
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValueOnce(original).mockResolvedValue(updated);
  const save = vi.mocked(hrApi.correctMaterialEducation).mockResolvedValue({
    version: 1, material_check: { state: "INCOMPLETE", missing_fields: ["学历证明附件"] },
  });
  vi.mocked(hrApi.materialEducationHistory).mockResolvedValue({ count: 1, items: [{
    actor_name: "测试人事", actor_id: 29, created_at: "2026-11-18T10:00:00Z", version: 1,
    reason: "核对毕业信息", changes: [{ label: "学校", before: null, after: "测试毕业学校" }],
  }] });
  const refreshed = vi.fn();
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} onSaved={refreshed} />);
  fireEvent.click(await screen.findByRole("button", { name: "更正学历与能力资料" }));
  const editor = screen.getByRole("region", { name: "入职学历与能力资料更正" });
  expect(within(editor).getByText("缺少有效值，请补齐")).toBeInTheDocument();
  expect(within(editor).getByRole("combobox", { name: "学历" })).toBeInTheDocument();
  fireEvent.change(within(editor).getByLabelText("学校"), { target: { value: "测试毕业学校" } });
  fireEvent.change(within(editor).getByLabelText("更正原因"), { target: { value: "核对毕业信息" } });
  fireEvent.click(within(editor).getByRole("button", { name: "保存更正" }));
  expect(await screen.findByText("学历与能力资料已更正")).toBeInTheDocument();
  expect(save).toHaveBeenCalledWith(9, expect.objectContaining({
    expected_version: 0, changes: { school: "测试毕业学校" }, reason: "核对毕业信息",
  }));
  expect(hrApi.correctMaterialContacts).not.toHaveBeenCalled();
  expect(refreshed).toHaveBeenCalledOnce();
  fireEvent.click(await screen.findByRole("button", { name: "查看学历与能力更正记录" }));
  expect(await screen.findByText(/未填写 → 测试毕业学校/)).toBeInTheDocument();
  expect(hrApi.materialContactHistory).not.toHaveBeenCalled();
});

it("closes education editing when only contact permission remains", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial)
    .mockResolvedValueOnce({ ...detail, education_correction: educationAccess })
    .mockResolvedValue({ ...detail, education_correction: null });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  fireEvent.click(await screen.findByRole("button", { name: "更正学历与能力资料" }));
  fireEvent.change(screen.getByLabelText("学校"), { target: { value: "编辑中的学校" } });
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(await screen.findByRole("button", { name: "更正联系资料" })).toBeInTheDocument();
  expect(screen.queryByLabelText("学校")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "更正学历与能力资料" })).not.toBeInTheDocument();
});

it("submits a cleared optional field through the personal profile correction route", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail, personal_correction: { version: 3, has_history: false, blocked_reason: "", fields: [{
      key: "native_place", label: "籍贯", value: "待更正", required: false, input_type: "text",
      max_length: 180, options: [], option_labels: {}, needs_review: false,
    }] },
  });
  const save = vi.mocked(hrApi.correctMaterialProfile).mockResolvedValue({
    version: 4, material_check: { state: "COMPLETE", missing_fields: [] },
  });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  fireEvent.click(await screen.findByRole("button", { name: "更正本人及证件资料" }));
  fireEvent.change(screen.getByLabelText("籍贯"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "按原件核对" } });
  fireEvent.click(screen.getByRole("button", { name: "保存更正" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(9, "personal", expect.objectContaining({
    expected_version: 3, changes: { native_place: "" }, reason: "按原件核对",
  })));
});

it("submits a replacement attachment with the displayed version", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail, attachment_correction: { blocked_reason: "", fields: [{ key: "identity_file", version: 2 }] },
  });
  const save = vi.mocked(hrApi.correctMaterialAttachment).mockResolvedValue({
    field: "identity_file", version: 3, material_check: { state: "COMPLETE", missing_fields: [] },
  });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  fireEvent.click(await screen.findByRole("button", { name: "更正证件附件" }));
  const file = new File(["fixture"], "new-identity.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("证件附件"), { target: { files: [file] } });
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "已核对附件" } });
  fireEvent.click(screen.getByRole("button", { name: "保存附件更正" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(9, expect.objectContaining({
    field: "identity_file", expected_version: 2, reason: "已核对附件",
  }), file));
});

it("accepts pasted PNG/JPG screenshots for identity and education corrections while keeping bank_file PDF-only", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail,
    attachment_correction: {
      blocked_reason: "",
      fields: [
        { key: "identity_file", version: 1 },
        { key: "bank_file", version: 1 },
      ],
    },
  });
  const save = vi.mocked(hrApi.correctMaterialAttachment).mockResolvedValue({
    field: "identity_file", version: 2, material_check: { state: "COMPLETE", missing_fields: [] },
  });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);

  fireEvent.click(await screen.findByRole("button", { name: "更正银行卡附件" }));
  expect(screen.queryByLabelText(/银行卡.*粘贴/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "更正证件附件" }));
  const zone = screen.getByLabelText("证件粘贴上传区");

  const webp = new File(["webp"], "id.webp", { type: "image/webp" });
  fireEvent.paste(zone, {
    clipboardData: {
      items: [{ kind: "file", type: "image/webp", getAsFile: () => webp }],
      files: [webp],
      getData: () => "",
    },
  });
  expect(await screen.findByText("仅支持 PDF、PNG 或 JPG 文件")).toBeInTheDocument();

  const jpeg = new File(["jpg-bytes"], "photo.jpeg", { type: "image/jpeg" });
  fireEvent.paste(zone, {
    clipboardData: {
      items: [{ kind: "file", type: "image/jpeg", getAsFile: () => jpeg }],
      files: [jpeg],
      getData: () => "",
    },
  });
  expect(await screen.findByText("photo.jpg")).toBeInTheDocument();

  const identitySection = screen.getByRole("region", { name: "证件附件更正" });
  fireEvent.change(within(identitySection).getByLabelText("更正原因"), { target: { value: "粘贴证件截图" } });
  fireEvent.click(within(identitySection).getByRole("button", { name: "保存附件更正" }));
  await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  const submittedFile = save.mock.calls[0][2];
  expect(submittedFile.name).toBe("photo.jpg");
  expect(submittedFile.type).toBe("image/jpeg");
});

it("deduplicates identical blocked_reason alerts across the four profile correction sections", async () => {
  const blocked = { ...access, has_history: false, blocked_reason: "资料已建档，请通过飞书人员信息变更审批办理。", fields: [] };
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail,
    contact_correction: blocked,
    education_correction: blocked,
    personal_correction: blocked,
    bank_correction: blocked,
  });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  expect(await screen.findAllByText("资料已建档，请通过飞书人员信息变更审批办理。")).toHaveLength(1);
});

it("formats numeric 0/1 values for boolean-like material fields such as 是否有曾用名", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail,
    fields: [
      { label: "是否有曾用名", value: 0 as unknown as boolean },
      { label: "曾用名", value: "" },
    ],
  });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  expect(await screen.findByText("没有")).toBeInTheDocument();
  expect(screen.getByText("无需填写")).toBeInTheDocument();
  expect(screen.queryByText("0")).not.toBeInTheDocument();

  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail,
    fields: [{ label: "是否有曾用名", value: "1" }],
  });
  render(<SubmittedMaterialDialog intakeId={10} close={() => {}} />);
  expect(await screen.findByText("有")).toBeInTheDocument();
});

it("masks sensitive identity and bank numbers and shows readable attachment links", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail,
    fields: [
      { label: "证件号码", value: "500101199901011234" },
      { label: "银行卡号", value: "6225880112345678" },
    ],
    attachments: ["identity_file", "education_file", "bank_file"],
  });
  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  expect(await screen.findByText("****1234")).toBeInTheDocument();
  expect(screen.getByText("****5678")).toBeInTheDocument();
  expect(screen.queryByText("500101199901011234")).not.toBeInTheDocument();
  expect(screen.queryByText("6225880112345678")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "证件附件" })).toHaveAttribute(
    "href",
    "/api/v1/hr/onboarding-materials/9/attachments/identity_file/",
  );
  expect(screen.getByRole("link", { name: "银行卡附件（正反面）" })).toHaveAttribute(
    "href",
    "/api/v1/hr/onboarding-materials/9/attachments/bank_file/",
  );
  expect(screen.queryByRole("button", { name: "查看完整号码" })).not.toBeInTheDocument();
});

it("Wave 1 #7: supports independent controlled reveal for identity and bank numbers and clears on intakeId switch", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial).mockResolvedValue({
    ...detail,
    can_reveal_identity: true,
    can_reveal_bank: false,
    fields: [
      { label: "证件号码", value: "5001**********1234" },
      { label: "银行卡号", value: "****5678" },
    ],
    attachments: [],
  });
  let resolveReveal!: (value: { identity_number?: string | null; bank_account?: string | null }) => void;
  let capturedSignal: AbortSignal | undefined;
  vi.mocked(hrApi.revealOnboardingMaterialSensitive).mockImplementation((_id, signal) => {
    capturedSignal = signal;
    return new Promise((resolve) => {
      resolveReveal = resolve;
    });
  });

  const { rerender } = render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  expect(await screen.findByText("****1234")).toBeInTheDocument();
  expect(screen.getByText("****5678")).toBeInTheDocument();

  // Only identity reveal button is shown because can_reveal_bank is false
  const revealButtons = screen.getAllByRole("button", { name: "查看完整号码" });
  expect(revealButtons).toHaveLength(1);
  fireEvent.click(revealButtons[0]);
  expect(hrApi.revealOnboardingMaterialSensitive).toHaveBeenCalledWith(9, expect.any(AbortSignal));

  await act(async () => {
    resolveReveal({ identity_number: "500101199901011234", bank_account: null });
  });
  expect(await screen.findByText("500101199901011234")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "隐藏" })).toBeInTheDocument();

  // Click 隐藏 restores mask
  fireEvent.click(screen.getByRole("button", { name: "隐藏" }));
  expect(screen.queryByText("500101199901011234")).not.toBeInTheDocument();
  expect(screen.getByText("****1234")).toBeInTheDocument();

  // Start another reveal and switch intakeId while in-flight -> must abort and drop stale response
  fireEvent.click(screen.getByRole("button", { name: "查看完整号码" }));
  expect(capturedSignal?.aborted).toBe(false);
  rerender(<SubmittedMaterialDialog intakeId={10} close={() => {}} />);
  expect(capturedSignal?.aborted).toBe(true);
  await act(async () => {
    resolveReveal({ identity_number: "500101199901011234", bank_account: null });
  });
  expect(screen.queryByText("500101199901011234")).not.toBeInTheDocument();
});

it("Wave 1 P2-6: aborts in-flight reveal and drops stale plaintext when permissions are revoked on reload", async () => {
  vi.mocked(hrApi.submittedOnboardingMaterial)
    .mockResolvedValueOnce({
      ...detail,
      can_reveal_identity: true,
      can_reveal_bank: false,
      fields: [{ label: "证件号码", value: "5001**********1234" }],
    })
    .mockResolvedValue({
      ...detail,
      can_reveal_identity: false,
      can_reveal_bank: false,
      fields: [{ label: "证件号码", value: "5001**********1234" }],
    });
  let resolveReveal!: (value: { identity_number?: string | null; bank_account?: string | null }) => void;
  let capturedSignal: AbortSignal | undefined;
  vi.mocked(hrApi.revealOnboardingMaterialSensitive).mockImplementation((_id, signal) => {
    capturedSignal = signal;
    return new Promise((resolve) => {
      resolveReveal = resolve;
    });
  });

  render(<SubmittedMaterialDialog intakeId={9} close={() => {}} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看完整号码" }));
  expect(capturedSignal?.aborted).toBe(false);

  act(() => {
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
  });
  await waitFor(() => expect(capturedSignal?.aborted).toBe(true));

  await act(async () => {
    resolveReveal({ identity_number: "500101199901011234", bank_account: null });
  });
  expect(screen.queryByText("500101199901011234")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看完整号码" })).not.toBeInTheDocument();
});
