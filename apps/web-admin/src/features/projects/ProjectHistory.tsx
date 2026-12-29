import { Alert, Collapse, Descriptions, Divider, Table, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import type { Schema } from "./api";
import { FieldDetails } from "./Fields";
import {
  display,
  progressFields,
  projectFields,
  requirementGroups,
} from "./fieldDefinitions";
import { parseRequirementSnapshot } from "./model/snapshot";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { personName } from "../../shared/presentation/personName";
import { rolePeople } from "./applicationFieldDefinitions";
import { HistoricalImportEvidence } from "./HistoricalImportEvidence";
import { QUOTED_EFFICIENCY_LABEL, formatQuotedEfficiency } from "../../shared/presentation/quotedEfficiency";

const labels: Record<string, string> = {
  pa_ids: "PA", qa_lead_ids: "QA 负责人", deputy_pm_id: "代理 PM", mentor_pm_id: "带教 PM",
  terminal: "终端", customer_manager: "客户经理", project_tag: "项目标签", risk_level: "风险等级",
  project_name: "项目名称",
  purpose: "用途",
  pm_id: "PM",
  parent_id: "所属主项目编号",
  status: "状态",
  project_code: "项目编号",
  requirement_id: "需求编号",
  business_type: "业务类型",
  confidentiality_level: "密级标记",
  started_on: "开始日期",
  ended_on: "结束日期",
  remarks: "备注",
  key_progress: "关键进展",
  management_document_url: "管理文档",
  quoted_efficiency: QUOTED_EFFICIENCY_LABEL,
};
// Six stored decimals are shown like the pages; a cleared value is an explicit 空.
const efficiencyChange = (value: unknown) => formatQuotedEfficiency(value as string | null) ?? "空";
const actions: Record<string, string> = {
  "project.created": "创建项目",
  "project.created_from_application": "立项生效",
  "project.historical_imported": "导入历史项目",
  "project.updated": "修改项目",
  "project.output_configured": "配置产出",
  "project.output_recovery": "恢复产出同步",
  "project.output_source_validation_failed": "产出来源校验失败",
  "project.output_membership_reconciled": "对账产出成员关系",
  "project.output_personnel_reconciled": "对账产出人员记录",
  "project.startup_link": "绑定项目资料",
  "project.quotation_workflow_upgraded": "升级报价流程",
  "project.member_permissions_updated": "更新项目成员权限",
  "project.members_ended": "结束项目成员关系",
  "project.resignation_members_ended": "离职自动结束在项",
  "project.external_member_inactivity_ended": "外部人员不活跃退出",
  "project.execution_recruitment_requested": "发起执行期招聘",
  "project.execution_recruitment_retry": "重试执行期招聘",
  "project.signing_reconciled": "同步项目签单状态",
  "project.reassigned": "改派 PM",
  "project.voided": "作废项目",
  "project.delivery": "项目阶段流转",
  "project.trial_result_recorded": "登记试标结果",
  "project.trial_result_corrected": "更正试标结果",
  "project.trial_retrospective_started": "开始试标复盘",
  "project.trial_retrospective_completed": "完成试标复盘",
  "settlement.invoice_created": "登记发票",
  "settlement.receipt_created": "登记回款",
  "settlement.receipt_allocated": "分配回款",
  "settlement.record_reversed": "冲销单据",
  "settlement.allocation_reversed": "冲销回款分配",
};
export function ProjectHistoryStatus({ value }: { value: string }) {
  return value === "TRIAL_FAILURE_REVIEW"
    ? <ValueTag label="外因确认（历史）" />
    : <EnumTag domain="project" value={value} />;
}

const roleKeys = new Set(["pa_ids", "qa_lead_ids", "deputy_pm_id", "mentor_pm_id"]);
function roleChange(values: Record<string, unknown>, key: string) {
  if (key === "pa_ids" || key === "qa_lead_ids") {
    const people = rolePeople(values, key === "pa_ids" ? "pa" : "qa_lead");
    return people.map(person => `${personName(person.name)}${person.employee_no ? ` · ${person.employee_no}` : ""}`).join("、") || "—";
  }
  return values[key] == null ? "—" : personName(values[key.replace(/_id$/, "_name")]);
}
function Changes({
  before: previous,
  after: next,
}: {
  before: Record<string, unknown>;
  after: Record<string, unknown>;
}) {
  const normalize = (values: Record<string, unknown>) => ({ ...values,
    ...("pa_id" in values && !("pa_ids" in values) ? { pa_ids: values.pa_id == null ? [] : [values.pa_id] } : {}),
    ...("qa_lead_id" in values && !("qa_lead_ids" in values) ? { qa_lead_ids: values.qa_lead_id == null ? [] : [values.qa_lead_id] } : {}),
  });
  const before: Record<string, unknown> = normalize(previous);
  const after: Record<string, unknown> = normalize(next);
  const keys = Array.from(
    new Set([...Object.keys(before), ...Object.keys(after)]),
  ).filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]) && key in labels);
  return (
    <>
      {keys.map((key) => (
        <div key={key}>
          {labels[key]}：
          {key === "status"
            ? <ProjectHistoryStatus value={String(before[key] ?? "")} />
            : roleKeys.has(key) ? roleChange(before, key)
            : key === "pm_id" ? personName(before.pm_name)
            : key === "quoted_efficiency" ? efficiencyChange(before[key])
            : display(before[key])}{" "}
          →{" "}
          {key === "status"
            ? <ProjectHistoryStatus value={String(after[key] ?? "")} />
            : roleKeys.has(key) ? roleChange(after, key)
            : key === "pm_id" ? personName(after.pm_name)
            : key === "quoted_efficiency" ? efficiencyChange(after[key])
            : display(after[key])}
        </div>
      ))}
    </>
  );
}
export function ProjectHistory({
  history,
  snapshotOnly = false,
  collapseSnapshot = false,
}: {
  history: Schema["ProjectHistory"];
  snapshotOnly?: boolean;
  collapseSnapshot?: boolean;
}) {
  const application = history.application;
  const requirement = application ? parseRequirementSnapshot(application.snapshot) : null;
  const snapshot = application ? (<>
      <Divider titlePlacement="left">创建申请快照</Divider>

      <Descriptions
        items={[
          {
            key: "time",
            label: "创建时间",
            children: formatDateTime(application.created_at),
          },
          {
            key: "actor",
            label: "创建人",
            children: personName(application.actor_name),
          },
          { key: "source", label: "来源", children: "ERP 网页" },
        ]}
      />
      <FieldDetails
        fields={[
          ...projectFields.filter(
            (field) =>
              !["business_type", "confidentiality_level"].includes(field.name),
          ),
          ...progressFields,
          { name: "pm_name", label: "原 PM" },
        ]}
        values={application.snapshot}
      />
      {application.snapshot.requires_trial != null ? <Descriptions size="small" items={[{key:"type",label:"项目类型",children:application.snapshot.project_type === "SUBPROJECT" ? "子项目" : "主项目"},{key:"trial",label:"试标",children:application.snapshot.requires_trial ? "需要试标" : "跳过试标"},{key:"quote",label:"报价",children:application.snapshot.quotation_timing === "BEFORE_START" ? "启动前报价" : "验收前补价"}]}/> : application.snapshot.project_type === "SUBPROJECT" ? <Alert type="info" title="子项目立项无需来源需求或试标" /> : requirement ? (
        <>
          <Typography.Title level={4}>
            原始需求（版本 {requirement.version}）
          </Typography.Title>
          <FieldDetails
            fields={[
              { name: "customer_id", label: "原客户编号" },
              ...requirementGroups.flatMap((group) => group.fields),
            ]}
            values={requirement}
          />
        </>
      ) : (
        <Alert
          type="warning"
          showIcon
          title="原始需求资料不完整"
          description="项目与操作历史仍可查看，请联系管理员检查历史数据。"
        />
      )}
    </>) : history.project_origin === "HISTORICAL_IMPORT" ? <HistoricalImportEvidence metadata={history.historical_import_metadata} /> : null;
  if (snapshotOnly) return snapshot;
  return (<>
      {!collapseSnapshot && snapshot}
      <Divider titlePlacement="left">状态流转</Divider>
      <Table
        rowKey="history_id"
        dataSource={[...history.statuses].sort((a, b) => b.changed_at.localeCompare(a.changed_at))}
        pagination={false}
        scroll={{ x: 650 }}
        columns={[
          {
            title: "时间",
            dataIndex: "changed_at",
            render: formatDateTime,
          },
          { title: "原状态", dataIndex: "from_status", render: (value: string) => <ProjectHistoryStatus value={value} /> },
          { title: "新状态", dataIndex: "to_status", render: (value: string) => <ProjectHistoryStatus value={value} /> },
          { title: "操作人", dataIndex: "changed_by_name", render: personName },
          { title: "原因", dataIndex: "reason" },
        ]}
      />
      <Divider titlePlacement="left">操作记录</Divider>
      <Table
        rowKey="id"
        dataSource={[...history.operations].sort((a, b) => b.created_at.localeCompare(a.created_at))}
        pagination={false}
        scroll={{ x: 650 }}
        columns={[
          {
            title: "时间",
            dataIndex: "created_at",
            render: formatDateTime,
          },
          {
            title: "操作",
            dataIndex: "action",
            render: (value: string) => actions[value] ?? value,
          },
          { title: "操作人", dataIndex: "actor_name", render: personName },
          {
            title: "变更内容",
            render: (_, row) => (
              <Changes before={row.before} after={row.after} />
            ),
          },
          { title: "原因", dataIndex: "reason" },
        ]}
      />
      {collapseSnapshot && snapshot && <Collapse items={[{ key: "snapshot", label: history.project_origin === "HISTORICAL_IMPORT" ? "历史导入来源" : "创建申请快照", children: snapshot }]} />}
    </>
  );
}
