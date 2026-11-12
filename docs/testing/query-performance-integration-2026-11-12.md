# 查询性能与最新 main 本地集成（2026-11-12）

用户在四批改造完成后明确授权“提交然后合并”。本记录补充实施报告中此前未提交/未合并的状态。

- 性能提交：`1e8093aefd53016e78f1cf68a460f6117eddc2e1`，起点`44107a86ca77f3ac843321bbacd0296bfe55fd85`。
- 合并输入：最新main/固定开发分支`73b8da447e3b6e0571188b75cfe8c69e6dd50999`（客户必填、创建后不可修改的手工项目前缀）。
- 集成在原detached工作区完成，没有新增命名分支或嵌套工作树。本次也将该工作区起点已有的统一开票事项功能纳入main。
- 自动合并无冲突。独立审查比较AST确认save_customer保留main版本，客户列表保留性能注解。所有449条起点OpenAPI路径不变，CustomerCreate与main一致。
- 使用隔离设置执行`pnpm api-client:generate`，生成结果与自动合并结果完全一致。
- 修正main继承的一句提示文案，明确客户编码自动生成、项目前缀手填且创建后不可修改。未改变校验逻辑。
- 集成定向测试最初115项中74通过、41失败，全部失败根因是共享合成夹具`_submitted_application`尚未填写新必填前缀。仅为该夹具的两个客户补明确的REVIEW/APPLICATION前缀，不放宽正式API。受影响41项复跑全部通过。该定向范围115项由首轮74通过及修复后41通过组成，不声称同一次执行全部通过。
- 前端6文件65项通过，覆盖客户创建/权限、人员筛选元数据、开票事项/申请和项目财务路径；TypeScript通过。
- 末次`pnpm verify:static`通过；Django check无问题，迁移漂移检查无变化；相对最新main无模型或migration文件差异。无需执行业务数据库迁移。
- 4185合并前`/health/live`和`/health/ready`均200，数据库/缓存就绪。本任务不重启、切换服务，不推送或远程部署。main目录现有未跟踪草稿及develop目录本地缓存/计划均保留。

隔离测试证据：`scratch/perf-audit/integration-regressions.xml`、`integration-fixed.xml`、`integration-review.md`；前端和静态日志在工作区`scratch-perf-merge-*.log`。本记录不把原始开发报告中的完整基线失败重新标记为通过，也不声明远端CI或全量测试通过。

最终CAS核对发现固定开发工作区出现另一个会话的HIUI未提交改动，包含README等重叠文件。为保留活跃开发内容，本次只快进main；不stash、不覆盖、不移动codex/develop。其未跟踪文件和既有部署计划一并保留。
