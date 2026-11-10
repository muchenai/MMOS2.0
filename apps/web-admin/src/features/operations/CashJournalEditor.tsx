import { canEditField, editablePayload, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Form, Input, Modal, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { moneyRules, newRequestKey } from "../settlement/validation";
import { cashApi, type CashEntry } from "./cashApi";
import { CashBusinessAllocations } from "./CashBusinessAllocations";
import { cashAllocationInputs, type CashAllocationValues } from "./cashAllocationInputs";
import { allocationTotal, cashCents, cashMoney } from "./cashMoney";

type Values = { business_date: string; payer: string; summary: string; amount: string; remarks: string; allocations: CashAllocationValues[] };
type Props = { fieldAccess?: FieldAccessMap; direction?: "income" | "expense"; entry?: CashEntry; open: boolean; onClose: () => void; onSaved: () => void; canManage: boolean; onDenied?: (error: Error) => void };

/** An existing entry is immutable here; this form can only append business links. */
export function CashJournalEditor({ fieldAccess, direction: selectedDirection = "income", entry, open, onClose, onSaved, canManage, onDenied }: Props) {
  const [form] = Form.useForm<Values>();
  const mutation = useMutation(onDenied);
  const [validation, setValidation] = useState("");
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const authority = useRef(canManage);
  const direction = entry ? (cashCents(entry.income) ?? 0n) > 0n ? "income" : "expense" : selectedDirection;
  const amount = Form.useWatch("amount", form) as string | undefined;
  const allocations = Form.useWatch("allocations", form) as CashAllocationValues[] | undefined;
  const available = cashCents(entry ? entry.unallocated_amount : amount);
  const total = allocationTotal((allocations ?? []).map(line => line?.amount ?? ""));
  useLayoutEffect(() => { authority.current = canManage; return () => { authority.current = false; }; }, [canManage]);
  useEffect(() => {
    if (!open) return;
    const invalidate = () => {
      // Capability refresh preserves the parent view; revoke this draft before
      // an already-running form validation can finish with the previous grant.
      authority.current = false;
      attempt.current = undefined;
      form.resetFields();
      onClose();
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
  }, [form, open, onClose]);
  useEffect(() => {
    if (!open || !canManage) return;
    attempt.current = undefined;
    form.resetFields();
    form.setFieldsValue({ payer: "", summary: "", remarks: "", allocations: [{} as CashAllocationValues] });
  }, [open, entry?.id, form, canManage]);
  if (!canManage || (entry && !["MANUAL", "INVOICE_LEDGER"].includes(entry.source_kind ?? ""))) return null;
  const access = entry?.field_access ?? fieldAccess;
  const title = entry ? `追加业务关联 · 日记账 #${entry.id}` : direction === "income" ? "登记收入" : "登记支出";
  return <Modal
    title={title}
    open={open}
    centered
    width={760}
    destroyOnHidden
    okText={entry ? "保存追加关联" : "保存日记账"}
    cancelText="取消"
    confirmLoading={mutation.pending}
    cancelButtonProps={{ disabled: mutation.pending }}
    closable={!mutation.pending}
    onOk={() => form.submit()}
    onCancel={() => { if (!mutation.pending) onClose(); }}
    styles={{ body: { maxHeight: "65vh", overflowY: "auto", paddingRight: 8 } }}
  >
    {(mutation.error || validation) && <Alert type="error" showIcon title={validation || mutation.error?.message} style={{ marginBottom: 16 }} />}
    {entry && <Alert type="info" title={`可追加关联 ${entry.unallocated_amount ?? "待核对"} CNY`} description="追加只分配已有金额，实际收入、支出和余额不会再次增加。" style={{ marginBottom: 16 }} />}
    <Form form={form} layout="vertical" onFinish={values => {
      if (!authority.current) return;
      setValidation("");
      const budget = cashCents(entry ? entry.unallocated_amount : values.amount);
      const associated = allocationTotal((values.allocations ?? []).map(line => line.amount));
      if (budget === null || budget <= 0n || associated === null || associated <= 0n) { setValidation("请填写正数金额，并至少添加一条有效业务关联"); return; }
      if (associated > budget) { setValidation("关联金额合计不能超过本次可用金额"); return; }
      try {
        const links = cashAllocationInputs(values.allocations);
        if (new Set(values.allocations.map(line => line.target?.value)).size !== links.length) { setValidation("同一业务请合并为一条关联"); return; }
        const body = entry ? { version: entry.version, allocations: links } : { business_date: values.business_date, summary: values.summary.trim(), payer: values.payer.trim(), ...editablePayload(access, { [direction]: values.amount, remarks: values.remarks }), allocations: links };
        const content = JSON.stringify(body);
        if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
        const idempotency_key = attempt.current.key;
        void mutation.run(() => entry ? cashApi.append(entry.id, { version: entry.version, allocations: links, idempotency_key }) : cashApi.create({ business_date: values.business_date, summary: values.summary.trim(), payer: values.payer.trim(), ...editablePayload(access, { [direction]: values.amount, remarks: values.remarks }), allocations: links, idempotency_key }), () => { onSaved(); onClose(); });
      } catch (cause) { setValidation(cause instanceof Error ? cause.message : "关联业务无效"); }
    }}>
      {!entry && <>
        <Form.Item name="business_date" label="实际收付日期" rules={[{ required: true, message: "请选择实际收付日期" }]}><DateInput disabled={mutation.pending} /></Form.Item>
        <Form.Item name="summary" label="摘要" rules={[{ required: true, whitespace: true, message: "请填写摘要" }]}><Input maxLength={1000} disabled={mutation.pending} /></Form.Item>
        <Form.Item name="payer" label={direction === "income" ? "付款人" : "收款人"} rules={[{ required: true, whitespace: true, message: "请填写收付款人" }]}><Input maxLength={200} disabled={mutation.pending} /></Form.Item>
        <Form.Item name="amount" label={direction === "income" ? "本次实际收入（CNY）" : "本次实际支出（CNY）"} rules={moneyRules}><Input inputMode="decimal" disabled={mutation.pending} /></Form.Item>
      </>}
      <CashBusinessAllocations direction={direction} disabled={mutation.pending} onDenied={onDenied} />
      <Typography.Paragraph className="cash-allocation-total" role="status">本次关联：{total === null ? "待填写" : `${cashMoney(total)} CNY`}；保存后未关联：{available === null || total === null || total > available ? "待核对" : `${cashMoney(available - total)} CNY`}</Typography.Paragraph>
      {!entry && canEditField(access, "remarks") && <Form.Item name="remarks" label="备注"><Input.TextArea maxLength={10000} rows={3} disabled={mutation.pending} /></Form.Item>}
    </Form>
  </Modal>;
}
