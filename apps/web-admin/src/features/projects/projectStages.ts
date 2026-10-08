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
};

export function hasTrialDetail(status: Project["status"]) {
  return ["TRIAL", "TRIAL_SUCCEEDED", "TRIAL_FAILED", "RETROSPECTIVE", "QUOTING", "WAITING_QUOTE", "ENDED"].includes(status);
}

export function projectStageItems(project: Pick<Project, "project_id" | "status">): StageProgressItem[] {
  const { project_id: id, status } = project;
  return projectStages.map(({ key, label }): StageProgressItem => {
    let tone: StageProgressItem["tone"] = "pending";
    let stateLabel = "未开始或暂无完成记录";
    // A persisted project proves initiation. Never infer all earlier stages from an index.
    if (key === "initiation") { tone = "complete"; stateLabel = "已立项"; }
    if (key === statusStage[status] && key !== "initiation") { tone = "active"; stateLabel = "进行中"; }
    if (key === "trial") {
      if (status === "WAITING_TRIAL") { tone = "pending"; stateLabel = "待试标"; }
      // The trial service transitions a successful result to QUOTING.
      if (["TRIAL_SUCCEEDED", "QUOTING", "WAITING_QUOTE"].includes(status)) { tone = "complete"; stateLabel = "已完成"; }
      if (["TRIAL_FAILED", "RETROSPECTIVE", "ENDED"].includes(status)) {
        tone = "error"; stateLabel = status === "RETROSPECTIVE" ? "试标失败，复盘中" : "试标失败";
        if (status === "ENDED") stateLabel = "试标失败，复盘已完成";
      }
    }
    if (key === "closure" && status === "CLOSED") { tone = "complete"; stateLabel = "已结项"; }
    return { key, label, tone, stateLabel,
      href: key === "quotation" ? `/quotations/${id}` : key === "acceptance" ? `/projects/${id}/acceptances` : key === "settlement" ? `/projects/${id}/finance` : key === "trial" && hasTrialDetail(status) ? `/trials/${id}` : key === "initiation" ? `/projects/${id}/history` : `/projects/${id}`,
    };
  });
}
