import { Tooltip } from "antd";
import type { Project } from "../api";
import { projectStageItems } from "../projectStages";
import { useProjectHistory } from "../useProjectHistory";
import { ResourceState } from "../ResourceState";

const labels: Record<string, string> = { initiation: "立项申请", execution: "项目运行", settlement: "开票与回款", closure: "项目结束" };
const shortLabels: Record<string, string> = { initiation: "立项", execution: "运行", settlement: "开票回款", closure: "结束" };

export function ProjectCompactStages({ project, navigate, onDenied }: { project: Project; navigate: (path: string) => void; onDenied: (error: Error) => void }) {
  const history = useProjectHistory(project.project_id, onDenied, project.can_view_history);
  const stages = projectStageItems(project, history.data?.statuses).filter(item => item.key !== "trial" || project.requires_trial !== false);
  return <div className="pd-compact-stages">
    <nav className="pd-stage-flow" aria-label="项目状态节点">{stages.map(item => {
      const label = labels[item.key] ?? item.label;
      const member = project.member_actions ?? [];
      const denied = (item.key === "settlement" && !member.includes("project_read") && !project.can_view_settlement_summary && !project.can_view_settlement_invoice && !project.can_view_settlement_receipt && !project.can_view_settlement_receivable)
        || (item.key === "acceptance" && !project.can_view_acceptance && !member.includes("acceptance_read") && !member.includes("acceptance"))
        || (item.key === "quotation" && project.member_only_read && !member.includes("quote"))
        || (item.key === "initiation" && !project.can_view_history)
        || (item.key === "trial" && !project.can_view_trial);
      const scopedQuote = project.member_only_read && item.key === "quotation";
      const href = scopedQuote ? `/projects/${project.project_id}/finance` : item.href;
      const inapplicable = item.stateLabel === "不适用";
      const missingTrial = item.key === "trial" && project.trial_status === null;
      const caption = item.key === "trial" && !denied && !inapplicable && project.trial_status === "SUCCEEDED"
        ? item.stateLabel : shortLabels[item.key] ?? item.label;
      const description = `${label}：${inapplicable ? item.stateLabel : denied ? "无查看权限" : item.stateLabel}`;
      return <div className={`pd-stage pd-stage--${item.tone}`} key={item.key}>
        <Tooltip title={description} trigger={["hover", "focus"]}>
          {denied || inapplicable || missingTrial ? <span className="pd-stage-body" aria-label={description} tabIndex={0}><i aria-hidden /><span>{caption}</span></span>
            : <button type="button" aria-label={description} onClick={() => navigate(href)}><i aria-hidden /><span>{caption}</span></button>}
        </Tooltip>
      </div>;
    })}</nav>
    {history.error && <ResourceState error={history.error} reload={history.reload} />}
  </div>;
}
