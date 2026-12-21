import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { BankAccountField } from "../banking/BankAccountField";
import { cashApi, type CashEntry } from "../operations/cashApi";
import { useMutation, useResource } from "../projects/useResource";
import { allocationTotal, cashCents, cashInputCents, cashMoney } from "../operations/cashMoney";
import { newRequestKey } from "./validation";
import { settlementApi, type Invoice } from "./api";

type Values = { bank_account_id?: number; income_source?: number | "new"; cumulative_amount: string; received_on: string; payer: string; summary: string; allocations: { amount: string }[] };
const amountRules = [
  { required: true, message: "请填写累计金额，无回款填0" },
  {
    validator: (_: unknown, value: string) => {
      const text = value == null ? "" : String(value).trim();
      if (!text) return Promise.resolve();
      return cashInputCents(text) !== null
        ? Promise.resolve()
        : Promise.reject(new Error("请输入非负金额，不支持前导零，最多 12 位整数和 2 位小数"));
    },
  },
];

export function InvoiceReceiptEditor({ invoice, allowed, onChanged, onDenied }: { invoice: Invoice; allowed: boolean; onChanged: () => void; onDenied?: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<Values>();
  const [validation, setValidation] = useState("");
  const authority = useRef(allowed);
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const mutation = useMutation(onDenied);
  const cumulative = Form.useWatch("cumulative_amount", form) as string | undefined;
  const account = Form.useWatch("bank_account_id", form);
  const date = Form.useWatch("received_on", form);
  const selected = Form.useWatch("income_source", form);
  const income = useResource(useCallback(async (signal: AbortSignal) => {
    const rows: CashEntry[] = [];
    if (!open || !allowed || !account || !date) return rows;
    for (;;) {
      const page = await cashApi.entries({
        bank_account_id: account, date_from: date, date_to: date, direction: "income",
        unallocated_only: true, offset: rows.length, limit: 200,
      }, signal);
      rows.push(...page.items);
      if (!page.items.length || rows.length >= page.total || page.items.length < 200 || signal.aborted) break;
    }
    return rows.filter(row => !row.original_entry_id && !row.transfer_status && row.source_kind !== "LEGACY" && cashCents(row.unallocated_amount) !== null);
  }, [open, allowed, date, account]), { refreshOnPermissionsChanged: true });
  const selectedIncome = income.data?.find(row => row.id === selected);
  const amount = cashInputCents(cumulative);
  const previous = cashCents(invoice.received_amount);
  const delta = amount === null || previous === null || amount < previous ? null : amount - previous;
  const combinableIncomeRows = (income.data ?? []).filter(row => {
    const avail = cashCents(row.unallocated_amount);
    return avail !== null && avail > 0n;
  });
  const combinedAvailable = combinableIncomeRows.reduce((acc, row) => acc + (cashCents(row.unallocated_amount) ?? 0n), 0n);
  const hasSingleCandidate = delta !== null && delta > 0n && combinableIncomeRows.some(row => (cashCents(row.unallocated_amount) ?? 0n) >= delta);
  const hasCombinedCandidate = delta !== null && delta > 0n && !hasSingleCandidate && combinableIncomeRows.length > 1 && combinedAvailable >= delta;
  useLayoutEffect(() => { authority.current = allowed; return () => { authority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed) return null;
  return <><Button type="primary" onClick={() => {
    attempt.current = undefined;
    mutation.reset();
    setValidation("");
    form.resetFields();
    form.setFieldsValue({ cumulative_amount: invoice.received_amount ?? "", payer: "", summary: `发票 ${invoice.invoice_no} 回款`, allocations: invoice.allocations.map(line => ({ amount: line.received_amount ?? "" })) });
    setOpen(true);
  }}>登记回款</Button>
    <Modal title={`登记回款 · ${invoice.invoice_no}`} open={open && allowed} width={800} destroyOnHidden okText="保存回款" cancelText="取消" confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) { mutation.reset(); setOpen(false); } }} onOk={() => form.submit()}>

      {(mutation.error || validation) && <Alert type="error" showIcon title={validation || mutation.error?.message} />}
      <Form form={form} layout="vertical" onValuesChange={changed => {
        if ("received_on" in changed || "bank_account_id" in changed) form.setFieldValue("income_source", undefined);
      }} onFinish={values => {
        if (!authority.current) return;
        setValidation("");
        const current = cashCents(invoice.received_amount);
        const next = cashInputCents(values.cumulative_amount);
        const maximum = cashCents(invoice.amount);
        if (current === null || next === null || maximum === null) { setValidation("原回款金额尚未核实，请刷新后重试"); return; }
        if (next < current) { setValidation("本期仅支持累计回款增加；调减更正待后续功能开放"); return; }
        if (next > maximum) { setValidation("累计回款不能超过整票应收金额"); return; }
        const links: { receivable_id: number; amount: string }[] = [];
        for (const [index, line] of invoice.allocations.entries()) {
          const selected = cashInputCents(values.allocations?.[index]?.amount);
          const old = cashCents(line.received_amount);
          const ceiling = cashCents(line.amount);
          if (!line.receivable_id || selected === null || old === null || ceiling === null || selected < old || selected > ceiling) { setValidation("各验收累计回款须有效、不低于原金额且不超过本验收应收"); return; }
          if (selected > 0n) links.push({ receivable_id: line.receivable_id, amount: cashMoney(selected) });
        }
        const sum = allocationTotal(links.map(line => line.amount));
        if ((sum ?? 0n) !== next) { setValidation("各验收累计分配合计必须等于整票累计回款"); return; }
        const source = income.data?.find(row => row.id === values.income_source);
        if (typeof values.income_source === "number" && (!source || next === current || (cashCents(source.unallocated_amount) ?? 0n) < next - current)) {
          setValidation("请选择可分配金额足够的已有收入");
          return;
        }
        if (next > current && !values.income_source) {
          const need = next - current;
          const singleCandidate = income.data?.some(row => (cashCents(row.unallocated_amount) ?? 0n) >= need);
          const positiveRows = (income.data ?? []).filter(row => {
            const avail = cashCents(row.unallocated_amount);
            return avail !== null && avail > 0n;
          });
          const totalAvailable = positiveRows.reduce((acc, row) => acc + (cashCents(row.unallocated_amount) ?? 0n), 0n);
          const combinedCandidate = !singleCandidate && positiveRows.length > 1 && totalAvailable >= need;
          if (income.loading || income.error || !income.data || singleCandidate || combinedCandidate) {
            setValidation(
              combinedCandidate
                ? `同账户同日已有 ${positiveRows.length} 笔可组合分配收入（合计剩余 ${cashMoney(totalAvailable)} 元），请分次关联已有收入或选择「确认新增一笔收入」`
                : "请选择已有收入或确认新增一笔交易",
            );
            return;
          }
        }
        const selection = source ? { cash_entry_id: source.id, cash_entry_version: source.version } : {};
        const body = { ...selection, confirm_new_income: values.income_source === "new", ...(values.bank_account_id ? { bank_account_id: values.bank_account_id } : {}), version: invoice.version, cumulative_amount: cashMoney(next), received_on: values.received_on, payer: values.payer.trim(), summary: values.summary.trim(), allocations: links };
        const content = JSON.stringify(body);
        if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
        void mutation.run(() => settlementApi.registerInvoiceReceipt(invoice.id, { ...body, idempotency_key: attempt.current!.key }), () => {
          setOpen(false);
          window.dispatchEvent(new Event("cash-journal:changed"));
          onChanged();
        });
      }}>
        <Form.Item name="cumulative_amount" label="整票累计回款（元）" validateFirst rules={amountRules}><Input inputMode="decimal" disabled={mutation.pending} /></Form.Item>
        <Typography.Paragraph role="status">当前已收 {invoice.received_amount ?? "—"} 元；{selectedIncome ? "本次关联收入" : "本次新增收入"} {delta === null ? "—" : `${cashMoney(delta)} 元`}</Typography.Paragraph>
        <BankAccountField disabled={mutation.pending} />
        <Form.Item name="received_on" label="实际回款日期" rules={[{ required: true, message: "请选择实际回款日期" }]}><DateInput disabled={mutation.pending} /></Form.Item>
        {account && date && <Form.Item name="income_source" label="收入流水">
          <Select loading={income.loading} disabled={mutation.pending} allowClear showSearch optionFilterProp="label"
            options={[
              { value: "new", label: "确认新增一笔收入" },
              ...(income.data ?? []).map(row => ({
                value: row.id, label: ["#" + row.id, row.payer, row.summary, "可分配 " + row.unallocated_amount + " 元"].filter(Boolean).join(" · "),
                disabled: delta !== null && (cashCents(row.unallocated_amount) ?? 0n) < delta,
              })),
            ]}
            onChange={value => {
              const entry = income.data?.find(row => row.id === value);
              if (entry) form.setFieldsValue({ payer: entry.payer ?? "", summary: entry.summary ?? "" });
            }} />
        </Form.Item>}
        {hasCombinedCandidate && !selected && <Alert type="warning" showIcon title={`同账户同日已有 ${combinableIncomeRows.length} 笔未分配收入合计剩余 ${cashMoney(combinedAvailable)} 元，可覆盖本次回款 ${cashMoney(delta)} 元；建议分次登记并关联已有收入，或明确选择「确认新增一笔收入」`} />}
        {income.error && <Alert type="error" title={income.error.message} action={<Button onClick={income.reload}>重试</Button>} />}
        <Form.Item name="payer" label="付款人" rules={[{ required: true, whitespace: true, message: "请填写付款人" }]}><Input maxLength={200} disabled={mutation.pending || !!selectedIncome?.payer} /></Form.Item>
        <Form.Item name="summary" label="回款摘要" rules={[{ required: true, whitespace: true, message: "请填写回款摘要" }]}><Input maxLength={1000} disabled={mutation.pending || !!selectedIncome?.summary} /></Form.Item>
        <Typography.Title level={5}>各验收累计分配</Typography.Title>

        {invoice.allocations.map((line, index) => <Form.Item key={line.id} name={["allocations", index, "amount"]} label={`${line.project_name} · ${line.acceptance_no || line.batch_title}`} extra={`应收 ${line.amount} 元，原累计回款 ${line.received_amount ?? "—"} 元`} validateFirst rules={amountRules}><Input inputMode="decimal" disabled={mutation.pending} /></Form.Item>)}
      </Form>
    </Modal>
  </>;
}
