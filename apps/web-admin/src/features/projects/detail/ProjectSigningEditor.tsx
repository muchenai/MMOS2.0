import { reasonTextAreaProps } from "@mmos/ui";
import { useEffect, useRef, useState } from "react";
import { Alert, Form, Input, Modal } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs, { type Dayjs } from "dayjs";
import type { Schema } from "../api";
import { signingApi } from "../signingApi";
import { useMutation } from "../useResource";
import { ControlledFileUpload } from "../../../shared/components/ControlledFileUpload";
import { formatDateTime } from "../../../shared/presentation/dateTime";
import { createIdempotencyKey } from "../../../shared/api/idempotencyKey";

type Signing = Schema["ProjectSigningOut"];
type Values = Pick<Schema["ProjectSigningUpdate"], "aidp_project_id" | "aidp_subproject_id" | "signing_confirmed_at" | "signing_file_id" | "remarks" | "reason">;

export function ProjectSigningEditor({ signing, onClose, onSaved, onDenied }: {
  signing: Signing; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const [form] = Form.useForm<Values>();
  const [uploading, setUploading] = useState(false);
  const mutation = useMutation(onDenied);
  const attempt = useRef({ content: "", key: "" });
  const validating = useRef(false);
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const save = async () => {
    if (uploading || mutation.pending || validating.current) return;
    validating.current = true;
    try {
      let values: Values;
      try { values = await form.validateFields(); } catch { return; }
      if (!active.current) return;
      const body = {
        version: signing.version, aidp_project_id: values.aidp_project_id?.trim() || "", aidp_subproject_id: values.aidp_subproject_id?.trim() || "",
        signing_confirmed_at: `${values.signing_confirmed_at}:00+08:00`, signing_file_id: values.signing_file_id!, remarks: values.remarks?.trim() || "", reason: values.reason?.trim() || "",
      };
      const content = JSON.stringify(body);
      if (attempt.current.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      await mutation.run(() => signingApi.save(signing.project_id, { ...body, idempotency_key: attempt.current.key }), onSaved);
    } finally { validating.current = false; }
  };
  return <Modal open title={signing.state === "CONFIRMED" ? "修改签单" : "填写签单"} onCancel={onClose} onOk={() => void save()} okText="保存签单" cancelText="取消" confirmLoading={mutation.pending} okButtonProps={{ disabled: uploading || mutation.pending, "aria-label": "保存签单" }} cancelButtonProps={{ disabled: mutation.pending }} closable={!mutation.pending} mask={{ closable: false }} width={640} destroyOnHidden>
    <Form form={form} layout="vertical" disabled={mutation.pending || uploading} initialValues={{
      aidp_project_id: signing.aidp_project_id, aidp_subproject_id: signing.aidp_subproject_id,
      signing_confirmed_at: signing.signing_confirmed_at ? formatDateTime(signing.signing_confirmed_at).replace(" ", "T") : null,
      signing_file_id: signing.signing_file_id, remarks: signing.remarks, reason: "",
    }}>
      {mutation.error && <Alert role="alert" type="error" showIcon title={mutation.error.message} />}
      <Form.Item label="AIDP项目ID" name="aidp_project_id"><Input maxLength={200} placeholder="选填" /></Form.Item>
      <Form.Item label="AIDP子项目ID" name="aidp_subproject_id"><Input maxLength={200} placeholder="选填" /></Form.Item>
      <Form.Item label="确认时间（北京时间）" name="signing_confirmed_at" rules={[{ required: true, message: "请填写确认时间" }]}
        getValueProps={(value: string | null | undefined) => ({ value: value ? dayjs(value) : null })}
        getValueFromEvent={(value: Dayjs | null) => value?.format("YYYY-MM-DDTHH:mm") ?? null}>
        <DatePicker format="YYYY-MM-DD HH:mm" showTime={{ format: "HH:mm" }} placeholder="请选择确认时间" />
      </Form.Item>
      <Form.Item label="签单凭证" name="signing_file_id" rules={[{ required: true, message: "请上传签单凭证" }]} extra="支持选择文件或粘贴截图；图片 ≤2MB，PDF、DOCX、XLSX ≤20MB。">
        <ControlledFileUpload projectId={signing.project_id} purpose="SIGNING" value={null} originalName={signing.signing_file_name} onChange={() => {}} disabled={mutation.pending || uploading} defaultPasteTarget onPendingChange={setUploading} onDenied={onDenied} />
      </Form.Item>
      <Form.Item label="备注" name="remarks"><Input.TextArea rows={3} maxLength={4000} placeholder="选填" /></Form.Item>
      <Form.Item label="修改原因" name="reason" rules={signing.state === "CONFIRMED" ? [{ required: true, whitespace: true, message: "请填写修改原因" }] : []} extra={signing.state === "CONFIRMED" ? "修改已确认签单必须填写原因。" : "首次填写可留空。"}><Input.TextArea rows={2} {...reasonTextAreaProps} /></Form.Item>
    </Form>
  </Modal>;
}
