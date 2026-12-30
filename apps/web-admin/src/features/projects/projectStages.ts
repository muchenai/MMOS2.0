import type { StageProgressItem } from "@mmos/ui";
import type { Project } from "./api";

export const projectStages = [
  { key: "initiation", label: "立项" },
  { key: "trial", label: "试标" },
  { key: "quotation", label: "报价" },
  { key: "execution", label: "执行" },
  { key: "acceptance", label: "验收" },
  { key: "settlement", label: "结算" },
  { key: "closure", label: "结项" },
] as const;
export type ProjectStageKey = typeof projectStages[number]["key"];

export const statusStage: Partial<Record<Project["status"], ProjectStageKey>> = {
  WAITING_TRIAL: "trial", TRIAL: "trial", TRIAL_SUCCEEDED: "trial",
  TRIAL_FAILED: "trial", RETROSPECTIVE: "trial", ENDED: "trial", QUOTING: "quotation", WAITING_QUOTE: "quotation",
  ESTABLISHED: "initiation", OPERATING: "execution", PAUSED: "execution", DELIVERY_COMPLETED: "acceptance", ACCEPTING: "acceptance",
  SETTLING: "settlement", CLOSED: "closure",
  WAITING_START: "execution", STAGE_DELIVERED: "execution", FINAL_DELIVERED: "execution",
};

export function hasTrialDetail(status: Project["status"]) {
  return ["TRIAL", "TRIAL_SUCCEEDED", "TRIAL_FAILED", "RETROSPECTIVE", "QUOTING", "WAITING_QUOTE", "ENDED"].includes(status);
}

type StageProject = Pick<Project, "project_id" | "status"> & Partial<Pick<Project, "pending_deferred_price" | "requires_trial" | "quotation_timing" | "quotation_summary" | "can_view_trial" | "trial_status" | "project_type" | "non_applicable_stages" | "project_origin">>;
function stageItemsForStatus(project: StageProject): StageProgressItem[] {
  const { project_id: id, status } = project;
  return projectStages.map(({ key, label }): StageProgressItem => {
    let tone: StageProgressItem["tone"] = "pending";
    let stateLabel = "未开始或暂无完成记录";
    if (project.project_origin === "HISTORICAL_IMPORT" && ["initiation", "trial", "quotation"].includes(key)) return { key, label, tone: "pending", stateLabel: "历史资料未提供", href: `/projects/${id}/stages/${key}` };
    if (key === "trial" && (project.requires_trial === false || project.non_applicable_stages?.includes("TRIAL"))) return { key, label, tone: "inapplicable", stateLabel: "不适用", href: `/projects/${id}` };
    if (project.project_type === "SUBPROJECT" && key === "quotation" && project.non_applicable_stages?.includes("QUOTATION_REVIEW")) return { key, label, tone: "complete", stateLabel: "随立项确认", href: `/quotations/${id}` };
    // A persisted project proves initiation. Never infer all earlier stages from an index.
    if (key === "initiation") { tone = "complete"; stateLabel = "已立项"; }
    if (key === statusStage[status] && key !== "initiation") { tone = "active"; stateLabel = "进行中"; }
    if (key === "trial") {
      if (status === "WAITING_TRIAL") { tone = "pending"; stateLabel = "待试标"; }
      // The trial service transitions a successful result to QUOTING.
      if (["TRIAL_SUCCEEDED", "QUOTING", "WAITING_QUOTE"].includes(status)) { tone = "complete"; stateLabel = "已完成"; }
      if (["TRIAL_FAILED", "RETROSPECTIVE", "ENDED"].includes(status)) {
        tone = "error"; stateLabel = status === "RETROSPECTIVE" ? "试标失败，复盘中" : "试标失败";
        if (status === "ENDED") stateLabel = "试标失败已结束";
      }
    }
    if (key === "closure" && status === "CLOSED") { tone = "complete"; stateLabel = "项目结束"; }
    if (key === "quotation" && status === "ESTABLISHED") { tone = "complete"; stateLabel = "已完成"; }
    if (key === "execution" && status === "PAUSED") { tone = "paused"; stateLabel = "已暂停"; }
    if (key === "quotation" && status === "WAITING_START") { tone = "complete"; stateLabel = "已完成"; }
    if (key === "quotation" && project.quotation_timing === "DEFERRED_BEFORE_ACCEPTANCE" && ["WAITING_START", "OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED"].includes(status)) {
      const complete = project.pending_deferred_price === false || Boolean(project.quotation_summary?.quote_id);
      tone = complete ? "complete" : "active";
      stateLabel = complete ? "已完成" : "待补报价";
    }
    if (key === "execution" && status === "WAITING_START") { tone = "waiting-start"; stateLabel = "待启动"; }
    if (key === "execution" && ["STAGE_DELIVERED", "FINAL_DELIVERED"].includes(status)) { tone = "complete"; stateLabel = status === "STAGE_DELIVERED" ? "阶段交付" : "最终交付"; }
    if (key === "execution" && ["ACCEPTING", "DELIVERY_COMPLETED", "SETTLING"].includes(status)) { tone = "complete"; stateLabel = "已完成"; }
    if (key === "acceptance" && ["DELIVERY_COMPLETED", "SETTLING"].includes(status)) { tone = "complete"; stateLabel = "已完成"; }
    return { key, label, tone, stateLabel,
      href: key === "quotation" ? `/quotations/${id}` : key === "acceptance" ? `/projects/${id}/acceptances` : key === "settlement" ? `/projects/${id}/finance` : key === "trial" && project.can_view_trial !== false && (hasTrialDetail(status) || (status === "CLOSED" && project.can_view_trial)) ? `/trials/${id}` : key === "trial" ? `/projects/${id}/stages/trial` : key === "initiation" ? `/projects/${id}/history` : `/projects/${id}`,
    };
  });
}

type StageHistory = { history_id: number; from_status: string; to_status: string };

/** Preserve explicit milestones, never infer completion from the position of a stage. */
export function projectStageItems(project: StageProject, history: readonly StageHistory[] = []): StageProgressItem[] {
  const evidence = new Map<string, StageProgressItem>();
  for (const row of [...history].sort((a, b) => a.history_id - b.history_id)) {
    for (const status of [row.from_status, row.to_status]) {
      for (const item of stageItemsForStatus({ ...project, status: status as Project["status"] })) {
        if (["complete", "error", "active", "paused", "waiting-start"].includes(item.tone)) evidence.set(item.key, item);
      }
    }
    if (["QUOTING", "WAITING_QUOTE"].includes(row.from_status) && row.to_status === "OPERATING") {
      evidence.set("quotation", { key: "quotation", label: "报价", tone: "complete", stateLabel: "已完成", href: `/quotations/${project.project_id}` });
    }
    if (["SETTLING", "DELIVERY_COMPLETED"].includes(row.from_status) && row.to_status === "CLOSED") {
      evidence.set("settlement", { key: "settlement", label: "结算", tone: "complete", stateLabel: "已完成", href: `/projects/${project.project_id}/finance` });
    }
    if (row.from_status === "CLOSED" && row.to_status === "DELIVERY_COMPLETED") {
      evidence.delete("settlement");
      evidence.delete("closure");
    }
  }
  return stageItemsForStatus(project).map(item => {
    if (item.key === "trial" && item.tone !== "inapplicable") {
      const overview = `/projects/${project.project_id}/stages/trial`;
      if (project.can_view_trial === false)
        return { ...item, tone: "pending", stateLabel: "无查看权限", href: overview };
      // A real trial takes precedence over milestones inferred from project history.
      const href = `/trials/${project.project_id}`;
      switch (project.trial_status) {
        case "SUCCEEDED":
          return { ...item, tone: "complete", stateLabel: "试标成功", href };
        case "FAILED":
          return { ...item, tone: "error", stateLabel: project.status === "ENDED" ? "试标失败已结束" : "试标失败", href };
        case "RETROSPECTIVE":
          return { ...item, tone: "error", stateLabel: "试标失败，复盘中", href };
        case "IN_PROGRESS":
          return { ...item, tone: "active", stateLabel: "进行中", href };
        case null:
          return { ...item, tone: "pending", stateLabel: project.status === "WAITING_TRIAL" ? "待试标" : "暂无试标记录", href: overview };
      }
    }
    const previous = evidence.get(item.key);
    return item.tone === "pending" && previous && ["complete", "error"].includes(previous.tone) ? previous : item;
  });
}
