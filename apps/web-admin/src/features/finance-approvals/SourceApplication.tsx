import { Descriptions, type DescriptionsProps } from "antd";
import type { Schema } from "../projects/api";
import { canReadField } from "../../shared/finance/fieldAccess";
import { financeTable } from "../../shared/finance/FinanceTable";
import { conclusionLabels } from "./presentation";

const Table = financeTable("finance_approval");
// payment_date is the date the applicant filled in on the Feishu form, not the actual bank payment date.
const labels = { serial_number: "飞书审批单号", reason: "申请事由", requested_amount: "申请金额", source_status: "飞书审批状态", reverted: "是否撤销", payment_date: "申请单付款日期" };
type Key = keyof typeof labels;

function display(key: Key, value: unknown) {
  if (value == null) return "未提供";
  if (key === "reverted") return value === true ? "已撤销" : "未撤销";
  // Feishu reports English states such as APPROVED; unknown custom states stay as received.
  if (key === "source_status") return conclusionLabels[String(value)] ?? String(value);
  return String(value);
}

/** Only the registered application facts are renderable. Arbitrary widgets have no UI path. */
export function SourceApplication({ application, sticky, column = 1, extra = [] }: {
  application: Partial<Schema["FinanceApprovalApplication"]>;
  sticky?: boolean;
  column?: DescriptionsProps["column"];
  /** Already-authorized facts shown alongside the application, such as a differing payment reason. */
  extra?: NonNullable<DescriptionsProps["items"]>;
}) {
  const items = [
    ...Object.entries(labels).filter(([key]) => canReadField(application.field_access, key)).map(([key, label]) => ({ key, label, children: display(key as Key, application[key as Key]) })),
    ...extra,
  ];
  return <section aria-label="原申请登记字段">
    {!!items.length && <Descriptions bordered column={column} size="small" items={items} />}
    {/* Scroll on narrow screens instead of breaking amounts and codes mid-word. */}
    {!!application.payment_details?.length && <Table sticky={sticky} rowKey="displayKey" size="small" pagination={false} scroll={{ x: 600 }} dataSource={application.payment_details.map((row, index) => ({ ...row, displayKey: index }))} columns={[
      { title: "行号", dataIndex: "source_line_no", width: 72 }, { title: "项目名称", dataIndex: "project_name" }, { title: "项目编号", dataIndex: "project_code" },
      { title: "付款事由", dataIndex: "reason" }, { title: "金额（CNY）", align: "right", render: (_, row) => canReadField(row.field_access, "payment_amount") ? row.amount : "无权限" },
    ]} />}
  </section>;
}
