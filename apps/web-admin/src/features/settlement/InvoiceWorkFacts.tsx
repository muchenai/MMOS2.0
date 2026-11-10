import { Descriptions, Tag, Typography } from "antd";
import { CheckOutlined, CopyOutlined } from "@ant-design/icons";
import type { Schema } from "../projects/api";
import "./invoiceWorkFacts.css";
import { canReadField, projectFinancialResponse } from "../../shared/finance/fieldAccess";
import { useProjectFinancialRead } from "../../shared/finance/projectFinancialContext";
import { companyLabel } from "../projects/customerContactDefinitions";
type Row = Schema["ProjectWorkItemOut"];
type Member = NonNullable<Row["members"]>[number];

function InvoiceFact({ label, value, missing = "待补充", suffix = "" }: { label: string; value?: string | null; missing?: string; suffix?: string }) {
  const actual = value?.trim();
  if (!actual || actual === "待补充" || actual === "待识别") return <Typography.Text type="secondary">{missing}</Typography.Text>;
  return <Typography.Text copyable={{ text: actual, tooltips: ["复制", "已复制"], icon: [<CopyOutlined key="copy" aria-label={`复制${label}`} />, <CheckOutlined key="copied" aria-label={`已复制${label}`} />] }}>{actual}{suffix}</Typography.Text>;
}

function zeroAmount(value?: string | null) {
  return value != null && /^0+(?:\.0+)?$/.test(value.trim());
}

export function InvoiceWorkFacts({ member: sourceMember }: { member: Member }) {
  const projectRead = useProjectFinancialRead();
  const member = projectRead ? sourceMember : projectFinancialResponse("invoice", sourceMember);
  const keys: Record<string, string> = { 发票流水号: "invoice_serial_number", 发票类型: "invoice_type", 是否含税: "is_tax_inclusive", 购买方名称: "customer_full_name", 购买方税号: "taxpayer_id", OCR备注: "ocr_remark", 开票项目名称: "invoice_project_name", 税收编码: "tax_classification_code", 数量: "quantity", 单价: "unit_price", 金额: "amount", 税率: "tax_rate" };
  const fact = (label: string, value?: string | null, suffix = "", missing?: string) => ({ key: label, label, children: <InvoiceFact label={label} value={value} suffix={suffix} missing={missing} /> });
  const completed = member.status === "COMPLETED";
  return <section className="invoice-work-facts" aria-label={`${member.project_name}开票资料`}>
    <div className="invoice-work-facts-heading">
      <div><Typography.Text strong>{member.project_name}</Typography.Text><div className="invoice-work-context">
        <span>项目编号：{member.project_code}</span><span>客户：{member.customer_name}</span>
        <span>系统验收编号：{member.acceptance_no}</span><span>PM：{member.pm_name || "待补充"}</span>
        <span>公司主体：{companyLabel(member.company_snapshot)}</span>
        {member.company_current_status === "INACTIVE" && <Tag color="warning">主体已停用</Tag>}
      </div></div>
      <Tag color={completed ? "green" : "orange"}>开票状态：{completed ? zeroAmount(member.current_target_amount) ? "无需开票" : "已开票" : "待开票"}</Tag>
    </div>
    <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={[
      fact("发票流水号", member.invoice_serial_number), fact("发票类型", member.invoice_type),
      fact("是否含税", member.is_tax_inclusive == null ? null : member.is_tax_inclusive ? "含税" : "不含税"), fact("购买方名称", member.customer_full_name),
      fact("购买方税号", member.taxpayer_id), fact("OCR备注", member.ocr_remark, "", "待识别"),
      fact("开票项目名称", member.invoice_project_name), fact("税收编码", member.tax_classification_code),
      fact("数量", member.quantity), fact("单价", member.unit_price),
      fact("金额", member.current_target_amount, " CNY"), fact("税率", member.tax_rate, "%"),
    ].filter(item => projectRead ? item.key === "金额" : canReadField(member.field_access, keys[item.key]))} />
    <Typography.Paragraph type="secondary" className="invoice-work-note">金额为本验收分项；数量和单价为整票口径。待补充、待识别表示尚无真实值。</Typography.Paragraph>
  </section>;
}
