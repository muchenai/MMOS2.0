import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Pagination, Select, Space, Spin, Typography } from "antd";
import { PasteFileUpload, createSafeObjectUrl, revokeSafeObjectUrl } from "@mmos/ui";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { FileUploadButton } from "../../shared/components/FileUploadButton";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { hrApi, type SubmittedOnboardingMaterial } from "./api";

type Category = "contact" | "education" | "personal" | "bank";
type Access = NonNullable<SubmittedOnboardingMaterial[`${Category}_correction`]>;
type FormValues = Partial<Record<Access["fields"][number]["key"], string>> & { reason: string };
const labels = { contact: "联系资料", education: "学历与能力资料", personal: "本人及证件资料", bank: "银行资料" };
const historyLabels = { contact: "查看更正记录", education: "查看学历与能力更正记录", personal: "查看本人资料更正记录", bank: "查看银行资料更正记录" };
const attachmentLabels = { identity_file: "证件附件", education_file: "学历证明附件", bank_file: "银行卡附件" };

function requestId() {
  return createIdempotencyKey().replace(/^(\w{8})(\w{4})(\w{4})(\w{4})(\w{12})$/, "$1-$2-$3-$4-$5");
}

export function MaterialCorrection({ intakeId, access, category, deny, reload, onSaved, hideBlockedReason = false }: {
  intakeId: number; access: Access; category: Category;
  deny: (error: Error) => void; reload: () => void; onSaved: () => void; hideBlockedReason?: boolean;
}) {
  const label = labels[category];
  const readHistory = useCallback((id: number, offset: number, signal: AbortSignal) => {
    if (category === "contact") return hrApi.materialContactHistory(id, offset, signal);
    if (category === "education") return hrApi.materialEducationHistory(id, offset, signal);
    return hrApi.materialProfileHistory(id, category, offset, signal);
  }, [category]);
  const [editing, setEditing] = useState(false);
  const [history, setHistory] = useState(false);
  const [validation, setValidation] = useState("");
  const attempt = useRef<{ content: string; id: string } | null>(null);
  const mutation = useMutation(deny);
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;

  function submit(values: FormValues) {
    const changes: Record<string, string> = {};
    for (const field of access.fields) {
      const value = (values[field.key] ?? "").trim();
      if (value === (field.value ?? "")) continue;
      if (!value && (!("required" in field) || field.required)) {
        setValidation("请填写" + field.label);
        return;
      }
      changes[field.key] = value;
    }
    if (Object.keys(changes).length === 0) {
      setValidation("请至少修改一项" + label);
      return;
    }
    setValidation("");
    const reason = values.reason.trim();
    const content = JSON.stringify([changes, reason, access.version]);
    if (attempt.current?.content !== content) {
      attempt.current = { content, id: requestId() };
    }
    const body = { changes, reason, expected_version: access.version, request_id: attempt.current.id };
    void mutation.run(() => {
      if (category === "contact") return hrApi.correctMaterialContacts(intakeId, body);
      if (category === "education") return hrApi.correctMaterialEducation(intakeId, body);
      return hrApi.correctMaterialProfile(intakeId, category, body);
    }, onSaved);
  }

  return <section aria-label={"入职" + label + "更正"}>
    <Space wrap>
      {!access.blocked_reason && !editing && <Button onClick={() => setEditing(true)}>更正{label}</Button>}
      {(access.has_history ?? access.version > 0) && <Button type="link" onClick={() => setHistory(!history)}>
        {history ? "收起更正记录" : historyLabels[category]}
      </Button>}
    </Space>
    {access.blocked_reason && !hideBlockedReason && <Alert type="info" showIcon title={access.blocked_reason} />}
    {editing && <Form<FormValues> layout="vertical" disabled={mutation.pending || stale}
      initialValues={Object.fromEntries(access.fields.map(field => [field.key, field.value ?? ""]))} onFinish={submit}>
      {access.fields.map(field => <Form.Item key={field.key} name={field.key} label={field.label}
        extra={"needs_review" in field && field.needs_review ? "缺少有效值，请补齐" : undefined}>
        {"options" in field && field.options.length > 0
          ? <Select allowClear={"required" in field && !field.required}
              options={field.options.map(value => ({ value, label: "option_labels" in field ? field.option_labels[value] ?? value : value }))} />
          : <Input maxLength={field.max_length ?? undefined} type={"input_type" in field ? field.input_type : "text"} />}
      </Form.Item>)}
      <Form.Item name="reason" label="更正原因" rules={[{ required: true, whitespace: true, message: "请填写更正原因" }]}>
        <Input.TextArea maxLength={300} />
      </Form.Item>
      {(validation || mutation.error) && <Alert type={stale ? "warning" : "error"} showIcon title={validation || mutation.error?.message} />}
      <Space>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>保存更正</Button>
        {stale ? <Button disabled={false} onClick={reload}>重新读取资料</Button> :
          <Button onClick={() => { setEditing(false); setValidation(""); }}>取消</Button>}
      </Space>
    </Form>}
    {history && <CorrectionHistory intakeId={intakeId} readHistory={readHistory} />}
  </section>;
}

type AttachmentField = NonNullable<SubmittedOnboardingMaterial["attachment_correction"]>["fields"][number];

const MATERIAL_ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024;
const HR_IMAGE_OR_PDF_EXT = /\.(pdf|png|jpg)$/i;
const HR_IMAGE_EXT = /\.(png|jpg)$/i;

export function MaterialAttachmentCorrection({ intakeId, field, blockedReason, deny, reload, onSaved }: {
  intakeId: number; field: AttachmentField; blockedReason: string;
  deny: (error: Error) => void; reload: () => void; onSaved: () => void;
}) {
  const label = attachmentLabels[field.key];
  const allowsScreenshotPaste = field.key !== "bank_file";
  const [editing, setEditing] = useState(false);
  const [history, setHistory] = useState(false);
  const [selection, setSelection] = useState<{ file: File; previewUrl?: string }>();
  const [fileError, setFileError] = useState("");
  const attempt = useRef<{ file: File; reason: string; id: string } | null>(null);
  const mutation = useMutation(deny);
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;
  const readHistory = useCallback((id: number, offset: number, signal: AbortSignal) =>
    hrApi.materialAttachmentHistory(id, field.key, offset, signal), [field.key]);

  const file = selection?.file;
  const previewUrl = selection?.previewUrl;

  useEffect(() => {
    const url = selection?.previewUrl;
    return () => {
      revokeSafeObjectUrl(url);
    };
  }, [selection?.previewUrl]);

  function selectImageOrPdf(next: File) {
    if (next.size > MATERIAL_ATTACHMENT_MAX_BYTES) {
      setFileError("附件不能超过 10MB");
      return;
    }
    if (!HR_IMAGE_OR_PDF_EXT.test(next.name)) {
      setFileError("仅支持 PDF、PNG 或 JPG 文件");
      return;
    }
    setFileError("");
    const isImage = next.type.startsWith("image/") || HR_IMAGE_EXT.test(next.name);
    const nextPreview = isImage ? createSafeObjectUrl(next) : undefined;
    setSelection({ file: next, previewUrl: nextPreview });
  }

  function submit({ reason }: { reason: string }) {
    if (!file) return;
    reason = reason.trim();
    if (attempt.current?.file !== file || attempt.current.reason !== reason) {
      attempt.current = { file, reason, id: requestId() };
    }
    const body = { field: field.key, expected_version: field.version, reason, request_id: attempt.current.id };
    void mutation.run(() => hrApi.correctMaterialAttachment(intakeId, body, file), onSaved);
  }

  return <section aria-label={label + "更正"}>
    <Space wrap>
      {!blockedReason && !editing && <Button onClick={() => setEditing(true)}>更正{label}</Button>}
      {field.version > 0 && <Button type="link" onClick={() => setHistory(!history)}>
        {history ? "收起版本记录" : "查看" + label + "版本"}
      </Button>}
    </Space>
    {editing && <Form<{ reason: string }> layout="vertical" disabled={mutation.pending || stale} onFinish={submit}>
      <Form.Item
        label={label}
        htmlFor={field.key + "-correction"}
        extra={allowsScreenshotPaste ? "支持选择文件或点击粘贴区按 Ctrl+V 粘贴截图（PDF、PNG、JPG，不超过 10MB）" : "仅支持 PDF 文件（正反面合并）"}
      >
        {allowsScreenshotPaste ? (
          <Space orientation="vertical" size="small" style={{ width: "100%" }}>
            <PasteFileUpload
              accept=".pdf,.png,.jpg"
              buttonLabel="选择文件"
              inputId={field.key + "-correction"}
              pasteZoneAriaLabel={field.key === "identity_file" ? "证件粘贴上传区" : "学历证明粘贴上传区"}
              disabled={mutation.pending || stale}
              strictJpg
              onFile={(picked) => selectImageOrPdf(picked)}
              onEmptyPaste={() => setFileError("剪贴板中未检测到可上传的图片或文件")}
            />
            {file && (
              <div className="mmos-paste-upload-preview">
                {previewUrl && (
                  <img
                    className="mmos-paste-upload-thumb"
                    src={previewUrl}
                    alt={`${file.name} 缩略图`}
                  />
                )}
                <Typography.Text>{file.name}</Typography.Text>
                <Button
                  size="small"
                  disabled={mutation.pending || stale}
                  onClick={() => {
                    setSelection(undefined);
                    setFileError("");
                  }}
                >
                  清除
                </Button>
              </div>
            )}
            {fileError && <Alert type="error" showIcon title={fileError} />}
          </Space>
        ) : (
          <FileUploadButton
            id={field.key + "-correction"}
            accept=".pdf"
            disabled={mutation.pending || stale}
            fileName={file?.name}
            placeholder="支持 PDF 文件"
            onClear={() => setSelection(undefined)}
            onFileChange={picked => {
              setSelection(picked ? { file: picked } : undefined);
            }}
          />
        )}
      </Form.Item>
      <Form.Item name="reason" label="更正原因" rules={[{ required: true, whitespace: true }]}>
        <Input.TextArea maxLength={300} />
      </Form.Item>
      {mutation.error && <Alert type={stale ? "warning" : "error"} showIcon title={mutation.error.message} />}
      <Space>
        <Button type="primary" htmlType="submit" disabled={!file} loading={mutation.pending}>保存附件更正</Button>
        {stale ? <Button disabled={false} onClick={reload}>重新读取资料</Button> :
          <Button onClick={() => { setEditing(false); setSelection(undefined); setFileError(""); }}>取消</Button>}
      </Space>
    </Form>}
    {history && <CorrectionHistory intakeId={intakeId} readHistory={readHistory} />}
  </section>;
}

function CorrectionHistory({ intakeId, readHistory }: {
  intakeId: number; readHistory: typeof hrApi.materialContactHistory;
}) {
  const [page, setPage] = useState(1);
  const load = useCallback((signal: AbortSignal) => readHistory(intakeId, (page - 1) * 20, signal), [intakeId, page, readHistory]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  if (state.error) return <ResourceState error={state.error} reload={state.reload} />;
  if (!state.data) return <Spin />;
  return <section aria-label="更正记录">
    {state.data.items.map(row => <div key={row.version}>
      <Typography.Text strong>{formatDateTime(row.created_at)} · {row.actor_name}</Typography.Text>
      <ul>{row.changes.map(change => <li key={change.label}>
        {change.label}：{change.before || "未填写"} → {change.after || "未填写"}
      </li>)}</ul>
      <Typography.Paragraph>更正原因：{row.reason}</Typography.Paragraph>
    </div>)}
    <Pagination hideOnSinglePage showSizeChanger={false} current={page} pageSize={20}
      total={state.data.count} onChange={setPage} />
  </section>;
}
