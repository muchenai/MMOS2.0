export const materialCheckLabels = {
  UNLINKED: "未关联资料",
  REVIEW: "关联待核对",
  SUBMITTED: "已提交",
  INCOMPLETE: "待本人补齐",
  COMPLETE: "齐全",
} as const;

export const materialMatchIssues: Record<string, string> = {
  missing_number: "招聘来源暂未提供编号",
  multiple_submissions: "同一编号收到多条提交",
  duplicate_offer_number: "多个 Offer 来源使用同一招聘编号",
  duplicate_recruitment_number: "多个候选人使用同一招聘编号",
  offer_source_unavailable: "Offer 已退出来源视图或发放人待核对",
  registered_binding_conflict: "已建档资料的原关联已保留，请按人事更正流程处理",
  candidate_conflict: "招聘编号与原候选关联不一致",
  prior_candidate_missing: "本次未找到原先关联的同号候选，已保留原关联",
  candidate_number_unverified: "原候选招聘编号的唯一性待核验，已保留原关联",
  onboarding_conflict: "入职清单关联待核对",
};
