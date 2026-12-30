import { useRef, useState } from "react";
import { Alert, Button, Form, Input, InputNumber, Select, Space } from "antd";
import { ApiError, type Schema } from "../projects/api";
import { pricingMethods, safeLink } from "../projects/fieldDefinitions";
import { useMutation } from "../projects/useResource";
import { quotationApi, type Quote } from "./api";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import {
  PIECEWORK, QUOTED_EFFICIENCY_ERROR, QUOTED_EFFICIENCY_LABEL, QUOTED_EFFICIENCY_PLACEHOLDER, QUOTED_EFFICIENCY_UNIT,
  formatQuotedEfficiency, isValidQuotedEfficiency, quotedEfficiencyInput,
} from "../../shared/presentation/quotedEfficiency";
import { QuotationPolicyNotice } from "../approval-routing/QuotationPolicyNotice";

type Values = Pick<Schema["QuotationCreate"], "pricing_method" | "unit_price" | "quoted_efficiency" | "project_plan" | "theoretical_output" | "profit_url">;
const priceError = "单价须为正数，最多六位小数、十二位整数";

export function QuotationForm({ context, onChanged, onDenied, onCancel }: { context: Schema["QuotationContext"]; onChanged: (quote: Quote) => void; onDenied: (error: Error) => void; onCancel?: () => void }) {
  const closureId = context.source.manual_closure_id;
  const previous = context.latest_quote;
  const initialPricing = previous ? previous.pricing_method || undefined : pricingMethods.find(method => method === context.source.requirement_pricing_method);
  const [form] = Form.useForm<Values>();
  const pricing = Form.useWatch("pricing_method", form) ?? initialPricing;
  const mutation = useMutation(onDenied);
  const [profitFileId, setProfitFileId] = useState<number | null>(previous?.profit_file_id ?? null);
  const [uploading, setUploading] = useState(false);
  const direct = context.capabilities.can_submit_directly;
  const revision7 = (context.flow_revision ?? 1) >= 7;
  // Updating a draft advances its version even if the following submit fails.
  const saved = useRef<Quote | null>(previous?.status === "DRAFT" ? previous : null);
  const submitting = useRef<{ content: string; version: number; key: string } | null>(null);
  const requirePricing = useRef(true);
  const request = useRef({ content: "", key: "" });
  const save = async (submit: boolean) => {
    if (mutation.pending || uploading) return;
    requirePricing.current = submit;
    let values: Values;
    try { values = await form.validateFields(); } catch { return; }
    const profitUrl = (values.profit_url || "").trim();
    // Hidden fields are absent from validateFields(); send an explicit null so a draft PATCH clears it.
    const quotedEfficiency = values.pricing_method === PIECEWORK ? quotedEfficiencyInput(values.quoted_efficiency) : null;
    const fields = { ...values, pricing_method: values.pricing_method ?? null, unit_price: values.unit_price == null ? null : String(values.unit_price), quoted_efficiency: quotedEfficiency, project_plan: values.project_plan || "", theoretical_output: values.theoretical_output || "", profit_url: profitUrl, profit_file_id: profitUrl ? null : profitFileId };
    const content = JSON.stringify({ fields, submit });
    void mutation.run(async () => {
      const submitSaved = async () => {
        const pending = submitting.current!;
        try {
          return await quotationApi.submit(saved.current!.quote_id, pending.version, pending.key);
        } catch (error) {
          // A validation rejection rolls back submission, so corrected inputs may retry.
          // Unknown/network outcomes must retain the exact original request.
          if (error instanceof ApiError && error.status === 422) submitting.current = null;
          throw error;
        }
      };
      if (request.current.content !== content) {
        // LAN HTTP does not expose randomUUID; getRandomValues is available there.
        const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
        request.current = { content, key };
      }
      if (!saved.current) return quotationApi.create({
        ...fields, project_id: context.project_id, submit, idempotency_key: request.current.key,
        ...(closureId ? { manual_closure_id: closureId } : {}),
      });
      if (submitting.current) {
        if (submitting.current.content !== content) throw new ApiError(409, "上次提交结果尚未确认，请重新打开报价页面核实");
        return submitSaved();
      }
      saved.current = await quotationApi.update(saved.current.quote_id, { ...fields, version: saved.current.version });
      if (!submit) return saved.current;
      submitting.current = { content, version: saved.current.version, key: request.current.key };
      return submitSaved();
    }, onChanged);
  };
  return <Form form={form} layout="vertical" disabled={mutation.pending || uploading} initialValues={{ pricing_method: initialPricing, unit_price: previous?.unit_price || undefined, quoted_efficiency: formatQuotedEfficiency(previous?.quoted_efficiency) ?? undefined, project_plan: previous?.project_plan || "", theoretical_output: previous?.theoretical_output || "", profit_url: previous?.profit_url || "" }}>
    <QuotationPolicyNotice policy={context.capabilities.submission_policy} />
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
    <div className="quotation-form-grid">
      <Form.Item name="pricing_method" label="计价方式" required rules={[{ validator: (_, value: unknown) => !requirePricing.current || value ? Promise.resolve() : Promise.reject(new Error("请选择计价方式")) }]}>
        <Select placeholder="必填" options={pricingMethods.map(value => ({ value, label: value }))} onChange={value => {
          // preserve={false} would restore the draft's initial value when the field unmounts.
          if (value !== PIECEWORK) form.setFieldValue("quoted_efficiency", "");
        }} />
      </Form.Item>
      <Form.Item name="unit_price" label="单价" required extra="CNY" rules={[{ validator: (_, value: unknown) => {
        if (value == null || value === "") return requirePricing.current ? Promise.reject(new Error("请填写单价")) : Promise.resolve();
        return /^(?:0|[1-9]\d{0,11})(?:\.\d{1,6})?$/.test(String(value)) && /[1-9]/.test(String(value)) ? Promise.resolve() : Promise.reject(new Error(priceError));
      } }]}><InputNumber stringMode controls={false} placeholder="必填" style={{ width: "100%" }} /></Form.Item>
      {pricing === PIECEWORK && <Form.Item name="quoted_efficiency" label={QUOTED_EFFICIENCY_LABEL} extra={QUOTED_EFFICIENCY_UNIT} rules={[{ validator: (_, value: unknown) => isValidQuotedEfficiency(value) ? Promise.resolve() : Promise.reject(new Error(QUOTED_EFFICIENCY_ERROR)) }]}><Input inputMode="decimal" maxLength={20} placeholder={QUOTED_EFFICIENCY_PLACEHOLDER} /></Form.Item>}
      <Form.Item className="quotation-form-wide" name="project_plan" label="项目计划"><Input.TextArea autoSize={{ minRows: 3, maxRows: 12 }} maxLength={20000} placeholder={revision7 ? "选填，填写项目执行计划" : "选填。有内容时，报价成功后需要手动开始执行"} /></Form.Item>
      <Form.Item name="theoretical_output" label="理论产值"><Input.TextArea autoSize={{ minRows: 1, maxRows: 8 }} maxLength={20000} placeholder="选填，填写描述" /></Form.Item>
      <Form.Item name="profit_url" label="理论利润测算表" rules={[{ validator: (_, value: string | undefined) => !value?.trim() || safeLink(value.trim()) ? Promise.resolve() : Promise.reject(new Error("请填写有效的 HTTP(S) 链接")) }]}><Input maxLength={2000} placeholder="选填，粘贴资料链接" onChange={(event) => { if (event.target.value.trim()) setProfitFileId(null); }} /></Form.Item>
      <Form.Item label="理论利润测算表附件" extra="附件与链接二选一，支持选择文件或粘贴截图"><ControlledFileUpload projectId={context.project_id} purpose="PROFIT" value={profitFileId} disabled={mutation.pending} defaultPasteTarget onPendingChange={setUploading} onChange={(fileId) => { setProfitFileId(fileId); if (fileId != null) form.setFieldValue("profit_url", ""); }} /></Form.Item>
    </div>
    {direct && !closureId && <Alert type="info" showIcon title={revision7 ? "确认报价后进入待启动" : "提交后报价自动通过"} style={{ marginBottom: 16 }} />}
    <Space wrap><Button type="primary" disabled={mutation.pending || uploading} loading={mutation.pending} onClick={() => void save(true)}>{closureId ? "提交补充报价" : "提交项目报价"}</Button><Button disabled={mutation.pending || uploading} onClick={() => void save(false)}>保存草稿</Button>{onCancel && <Button disabled={mutation.pending || uploading} onClick={onCancel}>取消编辑</Button>}</Space>
  </Form>;
}
