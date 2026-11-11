import { reasonTextAreaProps } from "@mmos/ui";
import { Alert, Button, Form, Input, Space, Typography } from "antd";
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
  const mutation = useMutation(onDenied);
  if (!quote.capabilities.can_review) return null;
  const review = async (decision: "APPROVE" | "RETURN") => {
    if (mutation.pending) return;
    const reason = (form.getFieldValue("reason") || "").trim();
    if (decision === "RETURN" && !reason) { form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]); return; }
    const body: Review = { version: quote.version, decision, reason };
    await mutation.run(() => submitReview ? submitReview(body) : quotationApi.review(quote.quote_id, body), () => { refreshTodos(); onChanged(); });
  };
  return <section className="quotation-review-panel" aria-label="报价审核">
    <div className="quotation-review-title"><Typography.Title level={4}>报价审核</Typography.Title><Typography.Text type="secondary">核对报价材料后处理，本人提交的报价不可自审。</Typography.Text></div>
    <Form form={form} layout="vertical" disabled={mutation.pending} validateTrigger="onBlur">
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
    <Form.Item label="处理原因" name="reason" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea rows={3} {...reasonTextAreaProps} /></Form.Item>
    <Space wrap><Button type="primary" disabled={mutation.pending} loading={mutation.pending} onClick={() => void review("APPROVE")}>通过报价</Button><Button danger disabled={mutation.pending} onClick={() => void review("RETURN")}>退回报价</Button></Space>
    </Form>
  </section>;
}
