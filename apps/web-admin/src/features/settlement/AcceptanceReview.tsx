import { useState } from "react";
import { Alert, Button, Form, Input, Modal, Space } from "antd";
import { useMutation } from "../projects/useResource";
import { refreshTodos } from "../todos/api";
import { settlementApi, type Acceptance } from "./api";

export function AcceptanceReview({ batch, onChanged, onDenied }: { batch: Acceptance; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<{ reason: string }>();
  const mutation = useMutation(onDenied);
  const review = (approve: boolean) => {
    if (!batch.can_review || !(approve ? batch.can_approve : batch.can_return)) return;
    const reason = (form.getFieldValue("reason") || "").trim();
    if (!approve && !reason) { form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]); return; }
    void mutation.run(() => settlementApi.review(batch.acceptance_id, { version: batch.version, approve, reason }), () => { setOpen(false); refreshTodos(); onChanged(); });
  };
  return <><Button type="link" onClick={() => { form.resetFields(); setOpen(true); }}>审核验收</Button>
    <Modal title="审核验收" open={open} footer={null} destroyOnHidden onCancel={() => !mutation.pending && setOpen(false)}>
      <p>{batch.title} · {batch.amount} CNY</p>
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" disabled={mutation.pending}><Form.Item name="reason" label="审核意见"><Input.TextArea showCount autoSize={{ minRows: 3, maxRows: 8 }} maxLength={1000} /></Form.Item></Form>
      <Space>{batch.can_approve && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => review(true)}>通过验收</Button>}{batch.can_return && <Button danger loading={mutation.pending} disabled={mutation.pending} onClick={() => review(false)}>退回验收</Button>}</Space>
    </Modal></>;
}
