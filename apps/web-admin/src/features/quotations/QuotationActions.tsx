import { useState } from "react";
import { Alert, Button, Form, Input, Space, Typography } from "antd";
import { QuotationSigningFields } from "./QuotationSigningFields";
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
  const needsSigning = quote.requires_signing_confirmation && !(quote.signing_confirmation_result === "CONFIRMED" && quote.signing_confirmed_at && quote.signing_file_id);
  const review = async (decision: "APPROVE" | "RETURN") => {
    if (uploading || mutation.pending) return;
    const reason = (form.getFieldValue("reason") || "").trim();
    if (decision === "RETURN" && !reason) { form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]); return; }
    const body: Review = { version: quote.version, decision, reason };
    if (decision === "APPROVE" && needsSigning) {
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
    {needsSigning && <>
      <Alert showIcon type="info" title="该客户须完成签单确认后才能通过报价" description="AIDP 信息选填；确认结果、确认时间和签单凭证仅在通过时必填。" />
      <QuotationSigningFields projectId={quote.project_id} disabled={mutation.pending} onPendingChange={setUploading} />
    </>}
    <Form.Item label="处理原因" name="reason" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea showCount rows={3} maxLength={1000} /></Form.Item>
    <Space wrap><Button type="primary" disabled={mutation.pending || uploading} loading={mutation.pending} onClick={() => void review("APPROVE")}>通过报价</Button><Button danger disabled={mutation.pending || uploading} onClick={() => void review("RETURN")}>退回报价</Button></Space>
    </Form>
  </section>;
}
