---
name: mmos-hr-onboarding
description: Query and manage MMOS candidates, newcomer training, checkout records, onboarding cases, and onboarding materials.
---

# mmos-hr-onboarding — 候选人、新人培训、签退、入职办理与材料收集

使用 `mmos-cli schema --domain hr --search onboarding` 或 `--search candidate` / `--search training` 检索具体命令定义。

## 快捷命令

- `mmos-cli hr +onboarding-today [--day YYYY-MM-DD]`：并行聚合入职台账首页、当日到场候选人与签退记录。

## 业务流程与命令

1. **候选人与项目培训**
   - 只读：`hr candidate list/get/arrivals`、`hr project candidates`、`hr candidate project-training get`、`hr training-policy list/get`、`hr training-checkout list`、`hr candidate training list/scope-options`
   - 受限附件下载（需授权 `hr:candidate:attachment:read`）：`hr candidate attachment download --candidate-id ID --field resume_attachment --key SHA256 --output PATH`
   - 普通写：`hr training-policy save`、`hr candidate project-assessment submit`、`hr candidate training-calendar retry`、`hr candidate training-writeback retry`、`hr training-checkout resolve`、`hr candidate training action/scope assign/materials-link`
   - 高危 Session 确认：`hr.candidate.training.history-correction`
2. **入职个案与准备**
   - 只读：`hr onboarding list/page/registration-options/handoffs`、`hr onboarding anomalies list`、`hr onboarding preparation get/options`、`hr onboarding work-location get`
   - 普通写：`hr onboarding preparation save`、`hr onboarding work-location save`、`hr onboarding anomalies refresh/recheck/resolve`
   - 异步建号（返回退出码 `11`）：`hr onboarding company-account request`
   - 高危 Session 确认：`hr.onboarding.register`、`hr.onboarding.exit`、`hr.onboarding.registration.retry`、`hr.onboarding.work-location.apply`
3. **入职材料与更正**
   - 公开 Offer 源列表：`hr onboarding-material offer-sources list`（`hr:onboarding-material:read`）
   - 敏感材料与更正历史（**需授权受限 scope** `hr:onboarding-material:sensitive:read`）：`hr onboarding-material submissions list`、`hr onboarding-material get`、`contact/education/profile/attachment-corrections list`
   - 附件更正上传（multipart）：`hr onboarding-material attachment-corrections create --intake-id ID --field identity_file --expected-version N --reason "..." --request-id UUID --file PATH --idempotency-key KEY`
   - 注意：系统已刻意排除 6 个免登录公开签退入口及 3 个本地模拟端点（`simulate`、`contract-launch`、`contract-receipt`）。
