import { useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Space } from "antd";
import { DateInput } from "@mmos/ui";
import { ApiError, type Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { canReadField } from "../../shared/finance/fieldAccess";
import { cashBalanceApi, type CashBalance, type OpeningPreview } from "./cashBalanceApi";
import { cashCents } from "./cashMoney";

export function CashOpeningDialog({ book, onCancel, onSaved, onDenied, onStale }: { book: CashBalance; onCancel: () => void; onSaved: () => void; onDenied: (error: Error) => void; onStale?: () => void }) {
  const [form] = Form.useForm<Schema["CashOpeningPreviewInput"]>();
  const [preview, setPreview] = useState<OpeningPreview>();
  const attempt = useRef<string | undefined>(undefined);
  const mutation = useMutation(onDenied);
  const correcting = book.opening_date != null;
  return <Modal title={correcting ? "更正期初余额" : "确认期初余额"} open centered width={680} footer={null} onCancel={() => { if (!mutation.pending) onCancel(); }} mask={{ closable: false }}>
    <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={{ opening_date: book.opening_date ?? undefined, opening_amount: book.opening_amount ?? undefined, reason: "", evidence_reference: "" }} onValuesChange={() => { setPreview(undefined); attempt.current = undefined; }} onFinish={values => void mutation.run(async () => {
      try { return await cashBalanceApi.previewOpening({ ...values, version: book.version }); }
      catch (error) { if (error instanceof ApiError && error.status === 409) onStale?.(); throw error; }
    }, value => { setPreview(value); attempt.current = createIdempotencyKey(); })}>
      <Form.Item name="opening_date" label="开账日期" extra="期初对应此日零点，即上一日结束时的公司资金总额。" rules={[{ required: true, message: "请选择开账日期" }]}><DateInput /></Form.Item>
      <Form.Item name="opening_amount" label="期初余额（元）" rules={[{ required: true, message: "请填写期初余额" }, { validator: async (_, value) => { if (cashCents(typeof value === "string" && value.startsWith("-") ? value.slice(1) : value) === null) throw new Error("请输入金额，最多两位小数"); } }]}><Input inputMode="decimal" /></Form.Item>
      <Form.Item name="evidence_reference" label="核对依据" rules={[{ required: true, whitespace: true, message: "请填写核对依据" }, { max: 1000 }]}><Input.TextArea rows={2} maxLength={1000} placeholder="已核对的余额汇总记录或凭证链接" /></Form.Item>
      <Form.Item name="reason" label={correcting ? "更正原因" : "说明"} rules={[{ required: correcting, whitespace: true, message: "请填写更正原因" }, { max: 1000 }]}><Input.TextArea rows={2} maxLength={1000} /></Form.Item>
      {preview && <Descriptions bordered column={1} size="small" className="cash-opening-preview" items={([
        ["opening_date", "开账日期"], ["opening_amount", "期初余额"], ["source_count", "开账后流水数"], ["source_income", "已记账流入"], ["source_expense", "已记账流出"], ["pending_count", "待核对流水"],
      ] as const).filter(([key]) => canReadField(preview.field_access, key)).map(([key, label]) => ({ key, label, children: String(preview[key] ?? "待核对") }))} />}
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message} style={{ marginBottom: 12 }} />}
      <Space wrap>
        <Button aria-label="预览余额影响" htmlType="submit" type={preview ? "default" : "primary"} loading={mutation.pending}>预览余额影响</Button>
        {preview && <Button aria-label="确认并保存" type="primary" loading={mutation.pending} onClick={() => void mutation.run(async () => {
          try { return await cashBalanceApi.confirmOpening({ preview_token: preview.preview_token, idempotency_key: attempt.current ?? (attempt.current = createIdempotencyKey()) }); }
          catch (error) { if (error instanceof ApiError && [409, 422].includes(error.status)) { setPreview(undefined); onStale?.(); } throw error; }
        }, onSaved)}>确认并保存</Button>}
        <Button onClick={onCancel} disabled={mutation.pending}>取消</Button>
      </Space>
    </Form>
  </Modal>;
}
