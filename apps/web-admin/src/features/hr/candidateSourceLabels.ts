import type { CandidateDetail, LocalTrainingRow } from "./api";

export type TrainingRecord = LocalTrainingRow & Partial<Pick<CandidateDetail, "formal" | "has_onboarding" | "can_retry_training_link" | "training_flow" | "configured_training_days" | "project_training">>;

export function candidateTrainingPhase(row: TrainingRecord) {
  if (row.training_flow === "project_v1") {
    if (!row.project_training) return row.first_day_status === "岗前培训中放弃" ? "已放弃培训" : "待签退";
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

const sourceTime = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "short", timeStyle: "short", timeZone: "Asia/Shanghai",
});

export function formatSourceTime(value: string | null | undefined) {
  return value ? sourceTime.format(new Date(value)) : "—";
}
