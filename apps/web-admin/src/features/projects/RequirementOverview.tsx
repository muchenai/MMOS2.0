import { Descriptions, Space, Tabs, Typography } from "antd";
import type { Schema } from "./api";
import { display, safeLink } from "./fieldDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { DateTimeValue } from "../../shared/presentation/DataValue";

export function RequirementOverview({ row, readOnly }: { row: Schema["RequirementOut"]; readOnly: boolean }) {
  const claim = ["CLAIMING", "CLAIMED"].includes(row.status) ? row.claim : null;
  const descriptions = (fields: [string, unknown][]) => <Descriptions size="small" colon={false}
    column={{ xs: 1, sm: 2, lg: 3 }} items={fields.map(([label, value]) => ({
      key: label, label, children: display(value),
    }))} />;
  const prose = (text: string | undefined, rows = 5) => <Typography.Paragraph
    className="requirement-detail-prose" ellipsis={{ rows, expandable: true, symbol: "展开完整内容" }}>
    {text || "—"}
  </Typography.Paragraph>;
  const ruleLink = row.rule_document_url && safeLink(row.rule_document_url);
  return <>
    <section className="requirement-focus" aria-label="需求概况">
      <div className="requirement-focus-heading">
        <Space wrap>
          <EnumTag domain="requirement" value={row.status === "ACTIVE" ? "DRAFT" : row.status} />
          <EnumTag domain="businessType" value={row.business_type} />
          {row.confidentiality_level && <EnumTag domain="security" value={row.confidentiality_level} />}
        </Space>
        {ruleLink && <a href={row.rule_document_url} target="_blank" rel="noopener noreferrer">规则文档 ↗</a>}
      </div>
      <dl className="requirement-focus-facts">
        <div><dt>需求人数</dt><dd className="requirement-focus-headcount">{row.headcount == null ? "—" : `${row.headcount} 人`}</dd></div>
        <div><dt>需求截止时间</dt><dd><DateTimeValue value={row.expires_at} /></dd>
          {!row.expires_at && row.claim_deadline && <small>历史日期 {row.claim_deadline}（未启用自动下架）</small>}</div>
        <div><dt>计价方式</dt><dd>{display(row.pricing_method)}</dd></div>
      </dl>
      {claim && <section className="requirement-claim-strip" aria-label="承接信息">
        <h2>承接信息</h2>
        <Descriptions size="small" colon={false} column={{ xs: 1, sm: 2, lg: 3 }} items={[
          { key: "owner", label: "承接人", children: claim.claimant_name },
          { key: "status", label: "申请状态", children: <EnumTag domain="application" value={claim.application_status} /> },
          { key: "time", label: "承接时间", children: <DateTimeValue value={claim.claimed_at} /> },
        ]} />
      </section>}
    </section>
    <section className="requirement-detail-content" aria-label="需求资料">
      <Tabs defaultActiveKey="content" destroyOnHidden items={[
        { key: "content", label: "需求内容", children: <div className="requirement-tab-content">
          <section aria-label="人员要求">
            <h2>人员要求</h2>
            {prose(row.personnel_profile, 6)}
            {descriptions([["人员级别", row.personnel_level], ["接受兼职", row.accepts_part_time], ["语言要求", row.languages]])}
          </section>
          <section className="requirement-detail-secondary" aria-label="专业与工具要求">
            <h2>专业与工具要求</h2>
            <div className="requirement-capability-grid">
              <div><h3>领域知识</h3>{prose(row.domain_knowledge, 4)}</div>
              <div><h3>工具能力</h3>{prose(row.tool_capabilities, 4)}</div>
            </div>
            {descriptions([["业务标签", row.business_tags]])}
          </section>
        </div> },
        { key: "delivery", label: "资源与交付", children: <div className="requirement-tab-content">
          <section aria-label="资源排期">
            <h2>资源排期</h2>
            {descriptions([["期望城市", row.expected_city], ["资源开始日期", row.resource_start_date],
              ["资源结束日期", row.resource_end_date], ["每日工时要求", row.daily_hours]])}
          </section>
          <section className="requirement-detail-secondary" aria-label="交付目标与文档">
            <h2>交付目标与文档</h2>
            <div className="requirement-capability-grid">
              <div><h3>效率目标</h3>{prose(row.target_efficiency)}</div>
              <div><h3>准确率目标</h3>{prose(row.target_accuracy)}</div>
            </div>
            <div className="requirement-rule-link"><span>规则文档</span>{ruleLink
              ? <a href={row.rule_document_url} target="_blank" rel="noopener noreferrer">打开规则文档</a>
              : display(row.rule_document_url)}</div>
          </section>
        </div> },
        ...(!readOnly ? [{ key: "source", label: "原始需求", children: <div className="requirement-tab-content">
          <h2>原始需求文字</h2>
          <Typography.Paragraph type="secondary">保留创建时的客户原文，便于核对需求。</Typography.Paragraph>
          <p className="requirement-original-text">{row.source_text || "创建时未提供原始需求文字"}</p>
        </div> }] : []),
      ]} />
    </section>
  </>;
}
