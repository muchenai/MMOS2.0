import type { CandidateDetail, LocalTrainingRow } from "./api";
import { formatDateTime } from "../../shared/presentation/dateTime";

export type TrainingRecord = LocalTrainingRow & Partial<Pick<CandidateDetail, "formal" | "has_onboarding" | "can_retry_training_link" | "training_flow" | "configured_training_days" | "project_training">>;

export function needsTrainingScopeVerification(
  row: Pick<LocalTrainingRow, "training_project_id" | "training_department_id"> & {
    source_issues?: string[];
  },
): boolean {
  return Boolean(
    row.source_issues?.includes("training_scope_unverified") ||
      (!row.training_project_id && !row.training_department_id),
  );
}

export function candidateTrainingPhase(row: TrainingRecord) {
  if (row.training_flow === "project_v1") {
    if (!row.project_training) {
      if (row.first_day_status === "岗前培训中放弃" || row.first_day_status?.startsWith("放弃到岗")) {
        return "已放弃培训";
      }
      return row.first_day_status === "培训中" ? "项目培训中" : "待签退";
    }
    return row.project_training.state === "training" ? row.project_training.overdue ? "逾期未评定" : "项目培训中" : "评定结果";
  }
  if (row.has_onboarding || row.onboarding_id || row.day_two_outcome || row.day_one_outcome === "eliminated") return "评定结果";
  if (row.day_one_passed || row.day_one_outcome === "passed") return "次日评定";
  return "首日评定";
}

const issues: Record<string, string> = {
  candidate_identity_conflict: "候选身份冲突",
  candidate_scope_changed: "来源项目或部门已变化，请由人事核对归属",
  candidate_source_record_unavailable: "暂未读到这条来源记录，已保留最近有效资料",
  candidate_source_unavailable: "候选人来源暂时无法读取",
  candidate_sync_source_unconfigured: "候选人来源配置待核对",
  candidate_sync_app_unconfigured: "候选人来源应用配置待核对",
  candidate_source_rejected: "飞书拒绝读取，请核对来源权限",
  candidate_source_record_invalid: "来源字段结构待核对",
  identity_unverified: "候选身份待核对",
  role_unverified: "应聘岗位待核对",
  personnel_type_unverified: "人员类型待核对",
  external_routing_pending: "兼职待外部分流",
  training_scope_unverified: "培训归属待核对",
  source_training_conflict: "来源的第一天状态与培训结果评定冲突",
  checked_out_project_changed: "来源项目已变化，本次培训继续使用签退时确认的项目",
  recruitment_number_missing: "招聘编号缺失",
  recruitment_number_duplicate: "招聘编号重复",
  recruitment_number_incomplete: "招聘编号待完整范围核验",
  linked_number_changed: "来源编号已变更，原办理关联待核对",
  number_inventory_pending: "旧员工编号占用范围待核验",
  number_capacity_exhausted: "员工编号可用序号已用完",
  legacy_number_unverified: "旧员工编号归属待核对",
  legacy_number_conflict: "来源旧号与已占用编号不一致",
  source_filter_mismatch: "来源返回记录与固定筛选条件不符",
  source_record_unavailable: "暂未读到已知来源记录",
  source_record_id_missing: "来源缺少稳定记录标识",
  source_record_invalid: "来源记录结构待核对",
  source_version_unavailable: "未取得来源修改时间，已保留最近有效资料",
  source_version_conflict: "同一来源版本出现不同资料，待核对",
  stale_observation: "已保留较新的来源资料",
  candidate_items_need_review: "本批有待核对事项",
  candidate_mapping_changed: "飞书字段或选项与映射不一致",
  candidate_configuration_changed: "正式来源配置已变化",
  candidate_permission_changed: "任务操作者权限已变化",
  candidate_processing_failed: "部分记录保存失败",
  candidate_attempts_exhausted: "已达到自动重试上限",
  candidate_pagination_invalid: "来源分页结果异常",
  candidate_pagination_duplicate: "来源分页返回重复记录",
  candidate_pagination_incomplete: "来源分页尚未读齐",
  candidate_pagination_changed: "来源分页期间记录总数发生变化",
  candidate_number_lookup_invalid: "招聘编号定向核验结果异常",
  candidate_number_lookup_incomplete: "招聘编号定向核验未读齐",
  contract_source_unavailable: "飞书来源暂时不可用",
  contract_source_rejected: "飞书拒绝读取，请核对来源权限或分页游标",
};

export function candidateIssue(code: string) {
  return issues[code] ?? "同步结果待核对";
}

export function formatSourceTime(value: string | null | undefined) {
  return formatDateTime(value);
}

export type CandidateTrainingSummary = Pick<
  CandidateDetail,
  | "training_flow"
  | "project_training"
  | "day_one_outcome"
  | "day_two_outcome"
  | "onboarding_link_issue"
  | "training_result"
  | "source_training_result"
> & Partial<Pick<CandidateDetail, "first_day_status">>;

export function candidateTrainingResult(row: CandidateTrainingSummary): string {
  if (row.training_flow === "project_v1") {
    const state = row.project_training?.state;
    if (state === "training") return "培训中";
    if (state === "passed") return "通过";
    if (state === "eliminated") return "淘汰";
    return row.first_day_status?.trim() || "待确定";
  }
  if (row.day_two_outcome === "passed" && row.onboarding_link_issue) {
    return "旧版通过 · 入职待核对（历史）";
  }
  if (row.day_one_outcome === "eliminated" && !row.day_two_outcome) {
    return "旧版首日淘汰（历史）";
  }
  if (row.day_two_outcome === "reserve") return "培训储备（历史）";
  if (row.day_two_outcome === "passed") return "旧版培训通过（历史）";
  if (row.day_two_outcome === "eliminated") return "旧版培训淘汰（历史）";
  if (row.training_result) {
    return (
      {
        通过: "旧版培训通过（历史）",
        淘汰: "旧版培训淘汰（历史）",
        培训储备: "培训储备（历史）",
      } as Record<string, string>
    )[row.training_result] ?? row.training_result;
  }
  if (row.source_training_result) {
    return `${row.source_training_result.includes("培训储备") ? "培训储备（历史来源）" : row.source_training_result} · 来源`;
  }
  return "待评定";
}
