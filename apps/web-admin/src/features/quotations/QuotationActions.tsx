import { Alert, Button, Form, Input, Space } from "antd";
import { useMutation } from "../projects/useResource";
import { quotationApi, type Quote } from "./api";
import { refreshTodos } from "../todos/api";

export function QuotationActions({ quote, onChanged, onDenied }: { quote: Quote; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm<{ reason: string }>();
  const mutation = useMutation(onDenied);
  if (!quote.capabilities.can_review) return null;
  const review = (decision: "APPROVE" | "RETURN") => {
    const reason = (form.getFieldValue("reason") || "").trim();
    if (decision === "RETURN" && !reason) { form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]); return; }
    void mutation.run(() => quotationApi.review(quote.quote_id, quote.version, decision, reason), () => { refreshTodos(); onChanged(); });
  };
  return <Form form={form} layout="vertical" disabled={mutation.pending}>
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
    <Form.Item label="处理原因" name="reason" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea rows={3} maxLength={1000} /></Form.Item>
    <Space><Button type="primary" disabled={mutation.pending} loading={mutation.pending} onClick={() => review("APPROVE")}>通过报价</Button><Button danger disabled={mutation.pending} onClick={() => review("RETURN")}>退回报价</Button></Space>
  </Form>;
}
