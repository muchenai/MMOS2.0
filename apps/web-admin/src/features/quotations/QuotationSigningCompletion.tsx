import { useRef, useState } from "react";
import { Alert, Button, Form } from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { QuotationSigningFields } from "./QuotationSigningFields";
import { quotationApi, type Quote } from "./api";

export function QuotationSigningCompletion({ quote, onChanged, onDenied }: {
  quote: Quote; onChanged: () => void; onDenied: (error: Error) => void;
}) {
  const [form] = Form.useForm<Schema["QuotationSigningConfirm"]>();
  const [uploading, setUploading] = useState(false);
  const mutation = useMutation(onDenied);
  const request = useRef({ content: "", key: "" });
  if (!quote.capabilities.can_confirm_signing) return null;
  const save = async () => {
    if (uploading || mutation.pending) return;
    let values: Schema["QuotationSigningConfirm"];
    try { values = await form.validateFields(); } catch { return; }
    const body = { ...values, version: quote.version,
      signing_confirmed_at: `${values.signing_confirmed_at}:00+08:00` };
    const content = JSON.stringify(body);
    if (request.current.content !== content) request.current = {
      content, key: Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join(""),
    };
    await mutation.run(() => quotationApi.confirmSigning(quote.quote_id, {
      ...body, idempotency_key: request.current.key,
    }), onChanged);
  };
  return <section className="stage-detail-section" aria-label="补充签单">
    <h2>补充签单</h2>
    <Alert type="info" showIcon title="此入口仅用于补齐历史报价的签单资料；新报价须在提交时一并填写签单信息。" />
    <Form form={form} layout="vertical" disabled={uploading || mutation.pending}>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      <QuotationSigningFields projectId={quote.project_id} disabled={uploading || mutation.pending} onPendingChange={setUploading} />
      <Button type="primary" loading={mutation.pending} disabled={uploading || mutation.pending} onClick={() => void save()}>保存签单确认</Button>
    </Form>
  </section>;
}
