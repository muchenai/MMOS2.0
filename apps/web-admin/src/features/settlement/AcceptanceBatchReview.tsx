import { useCallback, useRef, useState } from "react";
import { Alert, App, Button, Col, Divider, Form, Input, Modal, Row, Spin, type FormInstance } from "antd";
import { DateInput } from "@mmos/ui";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { ApiError, type Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { refreshTodos } from "../todos/api";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceTaxFields } from "./AcceptanceTax";
import { initialTaxFields, syncTaxFormOnChange, taxValues } from "./validation";

export type Reviewable = Acceptance & { review_todo_id: number };
type ReviewFields = Pick<Schema["AcceptanceBatchApprovalItem"], "period_start" | "period_end" | "tax_basis" | "tax_amount" | "reason">;
type Props = {
  rows: Reviewable[];
  onDenied: (error: Error) => void;
  onCancel: () => void;
  onChanged: () => void;
};

function candidate(row: Reviewable) {
  return { acceptance_id: row.acceptance_id, task_id: row.review_todo_id, version: row.version };
}

function label(row: Reviewable) {
  return `${row.project_name} · 第 ${row.sequence} 批 · ${row.is_final ? "最终验收" : "阶段验收"}`;
}

function ReviewRow({ row, register, copy, disabled }: {
  row: Reviewable;
  register: (form: FormInstance<ReviewFields> | null) => void;
  copy: (value: string) => void;
  disabled: boolean;
}) {
  const [form] = Form.useForm<ReviewFields>();
  return <Form form={form} ref={register} name={`batch-${row.acceptance_id}`} layout="vertical"
    disabled={disabled} initialValues={{ ...initialTaxFields(row), period_start: row.period_start, period_end: row.period_end, reason: "" }}
    onValuesChange={(changed, all) => syncTaxFormOnChange(form, changed, all, row.amount)}>
    <Row gutter={16}>
      <Col xs={24} sm={8}>
        <Form.Item name="period_start" label="开始日期"><DateInput allowClear={false} /></Form.Item>
      </Col>
      <Col xs={24} sm={8}>
        <Form.Item name="period_end" label="结束日期" dependencies={["period_start"]} rules={[{
          validator: (_, end) => end && end < form.getFieldValue("period_start")
            ? Promise.reject(new Error("结束日期不能早于开始日期")) : Promise.resolve(),
        }]}><DateInput allowClear={false} /></Form.Item>
      </Col>
      <Col xs={24} sm={8}>
        <Form.Item name="reason" label="审核意见" extra={
          <Button type="link" size="small" onClick={() => copy(form.getFieldValue("reason"))}>复制到全部</Button>
        }><Input maxLength={1000} /></Form.Item>
      </Col>
    </Row>
    <AcceptanceTaxFields required compact layout="row" amount={row.amount} />
  </Form>;
}

export function AcceptanceBatchReview({ rows, onDenied, onChanged, onCancel }: Props) {
  const { modal } = App.useApp();
  const [requestKey] = useState(createIdempotencyKey);
  const forms = useRef(new Map<number, FormInstance<ReviewFields>>());
  const mutation = useMutation(onDenied);
  const preview = useResource(useCallback((signal: AbortSignal) =>
    settlementApi.previewApproval({ items: rows.map(candidate) }, signal), [rows]));
  const results = new Map(preview.data?.items.map(item => [item.acceptance_id, item]));
  const ready = rows.filter(row => results.get(row.acceptance_id)?.status === "READY");
  const closing = preview.data?.projects_to_close ?? [];
  const copy = (reason: string) => forms.current.forEach(form => form.setFieldValue("reason", reason));
  const submit = async () => {
    if (mutation.pending || !ready.length) return;
    const checks = await Promise.allSettled(ready.map(async row => {
      const form = forms.current.get(row.acceptance_id);
      if (!form) throw new Error("审核表单不可用");
      const values = await form.validateFields();
      return { ...candidate(row), ...values, ...taxValues(values), tax_basis: values.tax_basis, reason: values.reason.trim() };
    }));
    const invalid = checks.findIndex(check => check.status === "rejected");
    if (invalid !== -1) {
      const form = forms.current.get(ready[invalid].acceptance_id);
      const first = form?.getFieldsError().find(field => field.errors.length);
      if (first) form?.scrollToField(first.name, { block: "center" });
      return;
    }
    const items = checks.flatMap(check => check.status === "fulfilled" ? [check.value] : []);
    void mutation.run(async () => {
      try {
        return await settlementApi.approveBatch({ items, idempotency_key: requestKey });
      } catch (error) {
        if (error instanceof ApiError && error.status === 422) {
          for (const field of error.validationFields) {
            const item = field.row == null ? undefined : items[field.row];
            const name = field.name;
            if (item && (name === "period_start" || name === "period_end" || name === "tax_basis" ||
              name === "tax_amount" || name === "reason")) {
              forms.current.get(item.acceptance_id)?.setFields([{ name, errors: [error.message] }]);
            }
          }
        }
        throw error;
      }
    }, response => {
      const finalResults = new Map(response.items.map(item => [item.acceptance_id, item]));
      const failed = rows.filter(row => finalResults.get(row.acceptance_id)?.status !== "APPROVED");
      modal.info({
        title: `通过 ${response.success_count} 条，异常 ${failed.length} 条`,
        okText: "关闭",
        styles: { body: { maxHeight: "68dvh", overflowY: "auto", overflowWrap: "anywhere" } },
        content: <>
          {response.closed_projects.length > 0 && <p>已结束项目（{response.closed_projects.length}）{response.closed_projects.map(p => p.project_name).join("、")}</p>}
          {rows.map(row => <p key={row.acceptance_id}>{label(row)} {(finalResults.get(row.acceptance_id) ?? results.get(row.acceptance_id))?.message}</p>)}
        </>,
      });
      refreshTodos();
      onChanged();
    });
  };
  return <Modal open width={920} title="批量通过验收" okText={`确认通过（${ready.length}）`} cancelText="取消"
    confirmLoading={mutation.pending} okButtonProps={{ disabled: !ready.length }} onOk={submit}
    onCancel={() => !mutation.pending && onCancel()} styles={{ body: { maxHeight: "68dvh", overflow: "auto" } }}>
    {preview.loading && <Spin />}
    {preview.error && <Alert type="error" title={preview.error.message} action={<Button onClick={preview.reload}>重试</Button>} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    {closing.length > 0 && <Alert type="warning" showIcon title={`将结束 ${closing.length} 个项目 ${closing.map(p => p.project_name).join("、")}`} />}
    {preview.data && rows.map(row => {
      const result = results.get(row.acceptance_id);
      return <section key={row.acceptance_id} aria-label={label(row)}>
        <Divider /><strong style={{ overflowWrap: "anywhere" }}>{label(row)}</strong>
        {result?.status === "READY" ? <>
          <p>数据量 {row.quantity_description} 申报金额 {row.amount} 元 {row.evidence_file_id && <FilePreviewLink fileId={row.evidence_file_id} label="查看截图" />}</p>
          <ReviewRow row={row} disabled={mutation.pending} copy={copy} register={form => {
            if (form) forms.current.set(row.acceptance_id, form);
            else forms.current.delete(row.acceptance_id);
          }} />
        </> : <Alert type="warning" title={result?.message} />}
      </section>;
    })}
  </Modal>;
}
