import { Collapse, Descriptions, Empty, Space, Tabs, Typography } from "antd";
import type { Schema } from "./api";
import { safeLink } from "./fieldDefinitions";
import { DateTimeValue } from "../../shared/presentation/DataValue";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { personName } from "../../shared/presentation/personName";

const material = (url: string) => url && safeLink(url)
  ? <Typography.Link href={url} target="_blank" rel="noopener noreferrer">查看复盘资料</Typography.Link> : url || "—";

const actionLabels: Record<string, string> = {
  REGISTERED: "失败登记", APPROVED: "确认外因", RETURNED: "驳回外因",
  RESUBMITTED: "补证重提", WITHDRAWN: "撤回登记", REVIEWED: "补交复盘",
  EXTERNAL_CLOSED: "外因流程调整，试标结束",
};

function failureItems(row: Schema["TrialOut"] | Schema["TrialResultRevisionOut"]) {
  if (!row.failure_flow) return [];
  return [
    { key: "category", label: "原因分组", children: row.failure_category === "EXTERNAL_NO_REVIEW" ? "外部原因" : "内部原因" },
    { key: "description", label: "补充说明", children: row.failure_description || "—" },
    ...(row.confirmation_round ? [{ key: "round", label: "确认轮次", children: row.confirmation_round }] : []),
    ...(row.evidence_text ? [{ key: "evidence", label: "佐证说明", children: row.evidence_text }] : []),
    ...(row.evidence_url && safeLink(row.evidence_url) ? [{ key: "evidenceUrl", label: "佐证链接", children:
      <Typography.Link href={row.evidence_url} target="_blank" rel="noopener noreferrer">查看佐证</Typography.Link> }] : []),
  ];
}

export function TrialOverview({ trial }: { trial: Schema["TrialOut"] }) {
  const external = trial.failure_category === "EXTERNAL_NO_REVIEW";
  const completedLabel = external ? "试标结束时间" : "复盘完成时间";
  return <>
    <section className="stage-detail-summary" aria-label="试标概况">
      <Space wrap><span>项目状态</span><EnumTag domain="project" value={trial.project_status} /></Space>
      <dl className="stage-detail-facts">
        <div><dt>当前结果</dt><dd><EnumTag domain="trialResult" value={trial.result} /></dd></div>
        <div><dt>开始时间</dt><dd><DateTimeValue value={trial.started_at} /></dd></div>
        <div><dt>首次登记时间</dt><dd><DateTimeValue value={trial.first_result_at} /></dd></div>
      </dl>
    </section>
    <section className="stage-detail-tabs" aria-label="试标资料">
      <Tabs defaultActiveKey={trial.result === "FAILURE" ? "review" : "overview"} destroyOnHidden items={[
        { key: "overview", label: "试标信息", children: <section className="stage-detail-section">
          <h2>试标记录</h2>
          <Descriptions size="small" colon={false} column={{ xs: 1, sm: 2, lg: 3 }} items={[
            { key: "project_code", label: "项目编号", children: trial.project_code || "—" },
            { key: "project_name", label: "项目名称", children: trial.project_name || "—" },
            { key: "completed", label: completedLabel, children: <DateTimeValue value={trial.retrospective_completed_at} /> },
          ]} />
        </section> },
        { key: "review", label: "失败复盘", children: <section className="stage-detail-section">
          {trial.result !== "FAILURE" && !trial.failure_reason && !trial.retrospective_content
            ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无失败复盘内容" />
            : <>
              <h2>失败原因</h2><p className="stage-detail-prose">{trial.failure_reason || "—"}</p>
              {(trial.flow_revision !== 7 || trial.retrospective_content) && <><h2>失败复盘内容</h2><p className="stage-detail-prose">{trial.retrospective_content || "—"}</p></>}
              <Descriptions size="small" colon={false} column={{ xs: 1, sm: 2 }} items={[
                ...(trial.flow_revision === 7 ? [{ key: "responsibility", label: "责任方", children: trial.responsibility || "待补充" }] : []),
                ...failureItems(trial),
                ...(external ? [] : [{ key: "material", label: "复盘资料", children: material(trial.material_url) }]),
                { key: "completed", label: completedLabel, children: <DateTimeValue value={trial.retrospective_completed_at} /> },
              ]} />
            </>}
          {(trial.lessons_learned || trial.improvement_actions) && <Collapse ghost items={[{
            key: "legacy", label: "历史经验与改进", children: <Descriptions column={1} items={[
              { key: "lessons", label: "经验教训", children: <span className="stage-detail-prose">{trial.lessons_learned || "—"}</span> },
              { key: "actions", label: "改进措施", children: <span className="stage-detail-prose">{trial.improvement_actions || "—"}</span> },
            ]} />,
          }]} />}
        </section> },
        { key: "history", label: `结果历史（${trial.revisions.length}）`, children: <section className="stage-detail-section">
          {!trial.revisions.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无结果修订记录" /> :
            <Collapse defaultActiveKey={[String(trial.revisions.at(-1)?.revision)]} items={trial.revisions.map(revision => ({
              key: String(revision.revision), label: actionLabels[revision.action] ?? (revision.is_correction ? "更正" : trial.flow_revision === 7 && revision.revision > 1 ? "资料补全" : "首次登记"),
              extra: <EnumTag domain="trialResult" value={revision.result} />,
              children: <Descriptions size="small" colon={false} column={1} items={[
                { key: "actor", label: "登记人", children: personName(revision.recorded_by_name) },
                { key: "time", label: "登记时间", children: <DateTimeValue value={revision.recorded_at} /> },
                { key: "reason", label: "登记原因", children: revision.reason || "—" },
                { key: "failure", label: "失败原因", children: revision.failure_reason || "—" },
                ...(trial.flow_revision === 7 ? [{ key: "responsibility", label: "责任方", children: revision.responsibility || "待补充" }] : []),
                ...failureItems(revision),
                { key: "lessons", label: "经验教训", children: revision.lessons_learned || "—" },
                { key: "actions", label: "改进措施", children: revision.improvement_actions || "—" },
                { key: "material", label: "复盘资料", children: material(revision.material_url) },
              ]} />,
            }))} />}
        </section> },
      ]} />
    </section>
  </>;
}
