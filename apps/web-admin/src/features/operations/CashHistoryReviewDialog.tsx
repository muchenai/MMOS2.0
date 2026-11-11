import { useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Typography } from "antd";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { ApiError, type Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { cashAdjustmentsApi } from "./cashAdjustmentsApi";
import type { CashActionDialogProps } from "./CashEntryActions";

export function CashHistoryReviewDialog({ entry, onSaved, onClose, onDenied }: CashActionDialogProps) {
  const [form] = Form.useForm<Schema["CashReviewPreviewInput"]>();
  const [preview, setPreview] = useState<Schema["CashReviewPreviewOut"]>();
  const key = useRef<string | undefined>(undefined);
  const mutation = useMutation(onDenied);
  return <Modal open centered title="核对历史流水" width={680} footer={null} onCancel={() => { if (!mutation.pending) onClose(); }} mask={{ closable: false }}>
    <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={{ decision: "POSTED" }} onValuesChange={() => { setPreview(undefined); key.current = undefined; }} onFinish={values => void mutation.run(() => cashAdjustmentsApi.previewReview(entry.id, { ...values, version: entry.version }), result => { setPreview(result); key.current = createIdempotencyKey(); })}>
      <Form.Item name="decision" label="核对结果" rules={[{ required: true }]}><Select options={[{ value: "POSTED", label: "已核实为实际收付，计入资金" }, { value: "EXCLUDED", label: "不计入资金，保留原记录" }]} /></Form.Item>
      <Form.Item name="reason" label="核对说明" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={2} maxLength={1000} /></Form.Item>
      <Form.Item name="evidence_reference" label="核对依据" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={2} maxLength={1000} /></Form.Item>
      {preview && <Alert type="info" showIcon title="请确认核对结果" description={<>{["income", "expense"].every(key => preview.field_access?.[key]?.read === "full") && <Typography.Paragraph>计入的资金变动：{preview.impact ?? "待核对"} 元</Typography.Paragraph>}{preview.detected_source_effects?.map(item => <div key={item}>{item}</div>)}</>} style={{ marginBottom: 16 }} />}
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} style={{ marginBottom: 12 }} />}
      <Space wrap><Button type={preview ? "default" : "primary"} htmlType="submit" aria-label="预览核对结果" loading={mutation.pending}>预览核对结果</Button>
        {preview && <Button type="primary" aria-label="确认核对结果" loading={mutation.pending} onClick={() => void mutation.run(async () => {
          try { return await cashAdjustmentsApi.confirmReview(entry.id, { preview_token: preview.preview_token, idempotency_key: key.current ?? (key.current = createIdempotencyKey()) }); }
          catch (error) { if (error instanceof ApiError && [409, 422].includes(error.status)) setPreview(undefined); throw error; }
        }, onSaved)}>确认核对结果</Button>}
        <Button onClick={onClose} disabled={mutation.pending}>取消</Button>
      </Space>
    </Form>
  </Modal>;
}
