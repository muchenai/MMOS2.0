import { canEditField, editablePayload, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Form, Input, Modal, Select, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { moneyRules, newRequestKey } from "../settlement/validation";
import { cashApi, type CashEntry } from "./cashApi";
import { CashBusinessAllocations } from "./CashBusinessAllocations";
import { cashAllocationInputs, type CashAllocationValues } from "./cashAllocationInputs";
import { allocationTotal, cashCents, cashMoney } from "./cashMoney";
import { formatCashDisplay } from "./cashDisplay";
import { cashPurposes, type CashPurpose } from "./cashPurposes";
import { BankAccountField } from "../banking/BankAccountField";

type Values = { reason: string; bank_account_id?: number; business_date: string; payer: string; summary: string; amount: string; remarks: string; allocations: CashAllocationValues[]; purpose: CashPurpose; evidence_reference: string; transaction_reference: string; reference_scope: string };
type Props = { allocation?: CashEntry["allocations"][number]; unlink?: boolean; approvalContext?: { id: number; label: string }; fieldAccess?: FieldAccessMap; direction?: "income" | "expense"; entry?: CashEntry; open: boolean; onClose: () => void; onSaved: () => void; canManage: boolean; canAllocate?: boolean; onDenied?: (error: Error) => void };

/** Existing cash facts stay immutable while allocations use versioned commands. */
export function CashJournalEditor({ allocation, unlink = false, approvalContext, fieldAccess, direction: selectedDirection = "income", entry, open, onClose, onSaved, canManage, canAllocate = true, onDenied }: Props) {
  const [form] = Form.useForm<Values>();
  const mutation = useMutation(onDenied);
  const [validation, setValidation] = useState("");
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const authority = useRef(canManage);
  const direction = entry ? (cashCents(entry.income) ?? 0n) > 0n ? "income" : "expense" : selectedDirection;
  const access = entry?.field_access ?? fieldAccess;
  const canLink = canAllocate && canEditField(access, "allocation_amount") && canEditField(access, direction === "income" ? "receivable_id" : "finance_approval_id");
  const canMisc = canEditField(access, "purpose") && canEditField(access, "evidence_reference");
  const defaultPurpose: CashPurpose = canLink ? "BUSINESS" : direction === "income" ? "OTHER_INCOME" : "OTHER_EXPENSE";
  const purpose = (Form.useWatch("purpose", form) as CashPurpose | undefined) ?? defaultPurpose;
  const isBusiness = !!entry || purpose === "BUSINESS";
  const amount = Form.useWatch("amount", form) as string | undefined;
  const allocations = Form.useWatch("allocations", form) as CashAllocationValues[] | undefined;
  const available = entry ? (cashCents(entry.unallocated_amount) ?? 0n) + (allocation ? cashCents(allocation.amount) ?? 0n : 0n) : cashCents(amount);
  const total = allocationTotal((allocations ?? []).map(line => line?.amount ?? ""));
  const sessionKey = open ? `${entry?.id ?? "new"}:${direction}:${allocation?.id ?? ""}:${unlink ? "u" : ""}` : "";
  const [lastSession, setLastSession] = useState(sessionKey);
  if (lastSession !== sessionKey) {
    setLastSession(sessionKey);
    if (validation) setValidation("");
  }
  const { reset: resetMutation } = mutation;
  useLayoutEffect(() => { authority.current = canManage; return () => { authority.current = false; }; }, [canManage]);
  useEffect(() => {
    if (!open) return;
    const invalidate = () => {
      // Capability refresh preserves the parent view; revoke this draft before
      // an already-running form validation can finish with the previous grant.
      authority.current = false;
      attempt.current = undefined;
      resetMutation();
      setValidation("");
      form.resetFields();
      onClose();
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
  }, [form, open, onClose, resetMutation]);
  useEffect(() => {
    if (!open || !canManage) return;
    attempt.current = undefined;
    resetMutation();
    form.resetFields();
    form.setFieldsValue({ payer: "", summary: "", remarks: "", purpose: defaultPurpose, evidence_reference: "", transaction_reference: "", reference_scope: "", allocations: canLink ? [allocation ? { target: { value: `FINANCE_APPROVAL:${allocation.finance_approval_id}`, label: allocation.business?.label ?? "财务审批" }, amount: allocation.amount ?? "" } : approvalContext && direction === "expense" ? { target: { value: `FINANCE_APPROVAL:${approvalContext.id}`, label: approvalContext.label }, amount: "" } : {} as CashAllocationValues] : [] });
  }, [open, entry?.id, form, canManage, defaultPurpose, canLink, allocation, approvalContext, direction, resetMutation]);
  if (!canManage || (entry && !["MANUAL", "INVOICE_LEDGER", "BANK_IMPORT"].includes(entry.source_kind ?? ""))) return null;
  const title = allocation ? unlink ? "解除关联" : "修改关联" : entry ? `追加业务关联 · 日记账 #${entry.id}` : direction === "income" ? "登记收入" : "登记支出";
  return <Modal
    title={title}
    open={open}
    centered
    width={760}
    destroyOnHidden
    okText={allocation ? unlink ? "解除关联" : "保存修改" : entry ? "保存追加关联" : "保存日记账"}
    cancelText="取消"
    confirmLoading={mutation.pending}
    cancelButtonProps={{ disabled: mutation.pending }}
    closable={!mutation.pending}
    onOk={() => form.submit()}
    onCancel={() => { if (!mutation.pending) { resetMutation(); setValidation(""); onClose(); } }}
    styles={{ body: { maxHeight: "65vh", overflowY: "auto", paddingRight: 8 } }}
  >
    {(mutation.error || validation) && <Alert type="error" showIcon title={validation || mutation.error?.message} style={{ marginBottom: 16 }} />}
    {entry && !allocation && <Alert type="info" title={`可追加关联 ${formatCashDisplay(entry.unallocated_amount)} 元`} description="仅分配已有金额" style={{ marginBottom: 16 }} />}
    <Form form={form} layout="vertical" onFinish={values => {
      if (!authority.current) return;
      setValidation("");
      if (entry && allocation && unlink) {
        const body = { version: entry.version, reason: values.reason.trim() };
        const content = JSON.stringify(body);
        if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
        void mutation.run(() => cashApi.unlink(entry.id, allocation.id, { ...body, idempotency_key: attempt.current!.key }), () => { onSaved(); onClose(); });
        return;
      }
      const budget = entry ? (cashCents(entry.unallocated_amount) ?? 0n) + (allocation ? cashCents(allocation.amount) ?? 0n : 0n) : cashCents(values.amount);
      const business = !!entry || (values.purpose ?? defaultPurpose) === "BUSINESS";
      const rows = business ? values.allocations ?? [] : [];
      const associated = business ? allocationTotal(rows.map(line => line.amount)) : 0n;
      if (budget === null || budget <= 0n || associated === null || (business && associated <= 0n)) { setValidation("请填写正数金额，并至少添加一条有效业务关联"); return; }
      if (associated > budget) { setValidation("关联金额合计不能超过本次可用金额"); return; }
      try {
        const links = business ? cashAllocationInputs(rows) : [];
        if (new Set(rows.map(line => line.target?.value)).size !== links.length) { setValidation("同一业务请合并为一条关联"); return; }
        const reference = values.transaction_reference?.trim();
        const extra = {
          ...(values.bank_account_id ? { bank_account_id: values.bank_account_id } : {}),
          ...editablePayload(access, {
            ...(business ? {} : { purpose: values.purpose ?? defaultPurpose }),
            ...(values.evidence_reference ? { evidence_reference: values.evidence_reference.trim() } : {}),
            ...(reference ? { transaction_reference: reference, reference_scope: values.reference_scope.trim() } : {}),
          }),
        };
        if (entry && allocation) {
          const target = links[0];
          if (links.length !== 1 || !target?.finance_approval_id) { setValidation("请选择一条审批"); return; }
          const body = { version: entry.version, finance_approval_id: target.finance_approval_id, amount: target.amount, reason: values.reason.trim() };
          const content = JSON.stringify(body);
          if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
          void mutation.run(() => cashApi.change(entry.id, allocation.id, { ...body, idempotency_key: attempt.current!.key }), () => { onSaved(); onClose(); });
          return;
        }
        const body = entry ? { version: entry.version, allocations: links } : { business_date: values.business_date, summary: values.summary.trim(), payer: values.payer.trim(), ...editablePayload(access, { [direction]: values.amount, remarks: values.remarks }), allocations: links, ...extra };
        const content = JSON.stringify(body);
        if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
        const idempotency_key = attempt.current.key;
        void mutation.run(() => entry ? cashApi.append(entry.id, { version: entry.version, allocations: links, idempotency_key }) : cashApi.create({ business_date: values.business_date, summary: values.summary.trim(), payer: values.payer.trim(), ...editablePayload(access, { [direction]: values.amount, remarks: values.remarks }), allocations: links, ...extra, idempotency_key }), () => { onSaved(); onClose(); });
      } catch (cause) { setValidation(cause instanceof Error ? cause.message : "关联业务无效"); }
    }}>
      {allocation && <Form.Item name="reason" label="更正原因" rules={[{ required: true, whitespace: true, message: "请填写更正原因" }]}><Input.TextArea maxLength={1000} disabled={mutation.pending} /></Form.Item>}
      {!entry && <>
        <BankAccountField disabled={mutation.pending} />
        {canMisc && <Form.Item name="purpose" label="资金用途" rules={[{ required: true }]}><Select disabled={mutation.pending} options={cashPurposes.filter(item => (item.direction === "both" || item.direction === direction) && (item.value !== "BUSINESS" || canLink)).map(item => ({ value: item.value, label: item.label }))} onChange={() => { form.setFieldValue("allocations", []); setValidation(""); }} /></Form.Item>}
        <Form.Item name="business_date" label="实际收付日期" rules={[{ required: true, message: "请选择实际收付日期" }]}><DateInput disabled={mutation.pending} /></Form.Item>
        <Form.Item name="summary" label="摘要" rules={[{ required: true, whitespace: true, message: "请填写摘要" }]}><Input placeholder="请输入摘要" maxLength={1000} disabled={mutation.pending} /></Form.Item>
        <Form.Item name="payer" label={direction === "income" ? "付款人" : "收款人"} rules={[{ required: true, whitespace: true, message: "请填写收付款方" }]}><Input placeholder={direction === "income" ? "请输入付款人" : "请输入收款人"} maxLength={200} disabled={mutation.pending} /></Form.Item>
        <Form.Item name="amount" label={direction === "income" ? "本次实际收入（元）" : "本次实际支出（元）"} validateFirst rules={moneyRules}><Input placeholder={direction === "income" ? "请输入收入金额" : "请输入支出金额"} inputMode="decimal" disabled={mutation.pending} /></Form.Item>
      </>}
      {isBusiness && !unlink && <CashBusinessAllocations maxRows={allocation ? 1 : undefined} direction={direction} disabled={mutation.pending} onDenied={onDenied} />}
      {isBusiness && !unlink && <Typography.Paragraph className="cash-allocation-total" role="status">本次关联：{total === null ? "待填写" : `${formatCashDisplay(cashMoney(total))} 元`}；保存后未关联：{available === null || total === null || total > available ? "—" : `${formatCashDisplay(cashMoney(available - total))} 元`}</Typography.Paragraph>}
      {!entry && canEditField(access, "evidence_reference") && <Form.Item name="evidence_reference" label="收付依据" rules={[{ required: !isBusiness, whitespace: true, message: "请填写实际收付依据" }]}><Input.TextArea placeholder="请输入收付依据" maxLength={1000} rows={2} disabled={mutation.pending} /></Form.Item>}
      {!entry && canEditField(access, "transaction_reference") && canEditField(access, "reference_scope") && <>
        <Form.Item name="transaction_reference" label="交易凭证号"><Input maxLength={128} disabled={mutation.pending} /></Form.Item>
        <Form.Item name="reference_scope" label="凭证来源" dependencies={["transaction_reference"]} rules={[({ getFieldValue }) => ({
          required: Boolean(getFieldValue("transaction_reference")?.trim()),
          transform: (value?: string) => value?.trim(),
          message: "请填写交易凭证的来源",
        })]}><Input maxLength={100} placeholder="例如银行回单或支付平台名称" disabled={mutation.pending} /></Form.Item>
      </>}
      {!entry && canEditField(access, "remarks") && <Form.Item name="remarks" label="备注"><Input.TextArea maxLength={10000} rows={3} disabled={mutation.pending} /></Form.Item>}
    </Form>
  </Modal>;
}
