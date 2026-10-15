import { useState } from "react";
import { Alert, Button, Form, Input, Select, Space, Typography } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs, { type Dayjs } from "dayjs";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { quotationApi, type Quote } from "./api";
import { refreshTodos } from "../todos/api";

type Review = Schema["QuotationReview"];
export function QuotationActions({ quote, onChanged, onDenied, submitReview }: {
  quote: Quote; onChanged: () => void; onDenied: (error: Error) => void;
  submitReview?: (body: Review) => Promise<unknown>;
}) {
  const [form] = Form.useForm<Review>();
  const [uploading, setUploading] = useState(false);
  const mutation = useMutation(onDenied);
  if (!quote.capabilities.can_review) return null;
  const review = async (decision: "APPROVE" | "RETURN") => {
    if (uploading || mutation.pending) return;
    const reason = (form.getFieldValue("reason") || "").trim();
    if (decision === "RETURN" && !reason) { form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]); return; }
    const body: Review = { version: quote.version, decision, reason };
    if (decision === "APPROVE" && quote.requires_signing_confirmation) {
      let values: Review;
      try { values = await form.validateFields(); } catch { return; }
      Object.assign(body, {
        aidp_project_id: values.aidp_project_id?.trim() || "",
        aidp_subproject_id: values.aidp_subproject_id?.trim() || "",
        signing_confirmation_result: values.signing_confirmation_result,
        // The form stores Beijing wall time, independent of device timezone.
        signing_confirmed_at: `${values.signing_confirmed_at?.length === 16 ? `${values.signing_confirmed_at}:00` : values.signing_confirmed_at}+08:00`,
        signing_file_id: values.signing_file_id,
      });
    }
    await mutation.run(() => submitReview ? submitReview(body) : quotationApi.review(quote.quote_id, body), () => { refreshTodos(); onChanged(); });
  };
  return <section className="quotation-review-panel" aria-label="报价审核">
    <div className="quotation-review-title"><Typography.Title level={4}>报价审核</Typography.Title><Typography.Text type="secondary">核对报价材料后处理，本人提交的报价不可自审。</Typography.Text></div>
    <Form form={form} layout="vertical" disabled={mutation.pending} validateTrigger="onBlur" initialValues={{ signing_file_id: null }}>
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
    {quote.requires_signing_confirmation && <>
      <Alert showIcon type="info" title="该客户须完成签单确认后才能通过报价" description="AIDP 信息选填；确认结果、确认时间和签单凭证仅在通过时必填。" />
      <fieldset className="quotation-review-fields"><legend>AIDP 信息 · 选填</legend>
        <Form.Item label="AIDP项目ID" name="aidp_project_id"><Input maxLength={200} placeholder="选填" /></Form.Item>
        <Form.Item label="AIDP子项目ID" name="aidp_subproject_id"><Input maxLength={200} placeholder="选填" /></Form.Item>
      </fieldset>
      <fieldset className="quotation-review-fields"><legend>签单状态</legend>
        <Form.Item label="确认结果" name="signing_confirmation_result" rules={[
          { required: true, message: "请选择确认结果" },
          { validator: (_, value: string | undefined) => !value || value === "CONFIRMED" ? Promise.resolve() : Promise.reject(new Error("仅已确认签单的报价可以通过")) },
        ]}><Select placeholder="请选择" options={[{ value: "CONFIRMED", label: "已确认" }, { value: "NOT_CONFIRMED", label: "未确认" }]} /></Form.Item>
        <Form.Item label="确认时间（北京时间）" name="signing_confirmed_at"
          getValueProps={(value: string | null | undefined) => ({ value: value ? dayjs(value) : null })}
          getValueFromEvent={(value: Dayjs | null) => value?.format("YYYY-MM-DDTHH:mm") ?? null}
          rules={[{ required: true, message: "请填写确认时间" }]}>
          <DatePicker format="YYYY-MM-DD HH:mm" showTime={{ format: "HH:mm" }} placeholder="请选择确认时间" />
        </Form.Item>
        <Form.Item className="quotation-review-wide" label="签单凭证" name="signing_file_id" validateTrigger="onChange" rules={[{ required: true, message: "请上传签单凭证" }]} extra="上传一份真实凭证：图片不超过 2MB，PDF、DOCX、XLSX 不超过 20MB。">
          <ControlledFileUpload projectId={quote.project_id} purpose="SIGNING" value={null} onChange={() => {}} disabled={mutation.pending} onPendingChange={setUploading} />
        </Form.Item>
      </fieldset>
    </>}
    <Form.Item label="处理原因" name="reason" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea rows={3} maxLength={1000} /></Form.Item>
    <Space wrap><Button type="primary" disabled={mutation.pending || uploading} loading={mutation.pending} onClick={() => void review("APPROVE")}>通过报价</Button><Button danger disabled={mutation.pending || uploading} onClick={() => void review("RETURN")}>退回报价</Button></Space>
    </Form>
  </section>;
}
