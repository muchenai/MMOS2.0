# 子项目按 PMO / PM 当前权限立项

子项目与普通立项使用相同的权限原则：具备有效 PMO 直接立项及指定 PM 资格的本人选择项目 PM 后，确认立项并确认初始报价；普通 PM 固定为本人，提交后由其他合格 PMO 审核。

## 修正范围

- 通用 `/applications/subprojects/new` 自动读取后端能力，PMO 必须选择 PM，不能因未使用旧 PMO 专用 URL 而误走审核流程。
- 从主项目详情发起时保留固定主项目；PMO 可在授权范围内为其他 PM 创建，普通 PM 仍限本人负责的主项目。
- 旧 PM 标记或无标记的本人子项目草稿按当前权限显示 PM 选择和直接确认；保留原始发起人、来源及父项目，不要求撤回重建。
- 旧的本人待审申请可点击“转为直接立项”，按现有负责 PM、资料与报价立项，同时取消原审核任务。若要修改待审申请的 PM，仍需先撤回再编辑。
- PM 不能通过伪造 PM ID 或入口字段越权。保存和确认分别校验有效人员、当前权限、负责 PM 的数据范围、版本、继承快照、项目名称及正数报价；重复保存和重复确认保持幂等。

未新增 API 字段、路由或数据库变更。

## 发布基线

后端基于当前 `mmos-public-backend:20261019-project-groups`，核对三个目标文件与 `6d15618` 基线一致后，只覆盖 applications.py、subproject_applications.py、subproject_reviews.py。保留现有建群配置及功能。

    docker build -f deploy/compose/Dockerfile.pmo-subproject-fix -t mmos-public-backend:20261019-pmo-subproject apps/erp-server/src/modules/annotation/use_cases

前端以当前公网 `20261019-project-groups` 的已发布源码快照为基线；已比对该快照 index.html 与服务器文件 SHA256 一致，只加入 SubprojectApplication.tsx 与 ProjectDetail.tsx 修改，避免覆盖其他正在开发的页面。

目标前端 release：`/var/www/mmos-public/releases/20261019-pmo-subproject`。
回退前端：`/var/www/mmos-public/releases/20261019-project-groups`。
回退后端：`mmos-public-backend:20261019-project-groups`。

发布后同时核对公网容器和内网 8080 的 `--noreload` 进程；保留旧哈希静态资源并原子切换 current。

## 验证结果

- 184 项后端 Pytest、46 项相关 Vitest 通过；Ruff、格式检查、Django check、迁移漂移、ESLint、TypeScript 与发布快照生产构建通过。
- LEGACY 与 GRANULAR 各 6 项真实 HTTP / Session Playwright 通过，覆盖通用与项目详情入口的 PMO 选 PM 并直接确认、普通 PM 本人申请及审核、撤权后的界面与写接口拦截。
- 后端测试还覆盖旧草稿修改负责 PM、待审申请转为直接立项并取消原待办、重复保存和确认的幂等性，不伪造审核动作。
- 已只读核实真实 PMO 待审子项目申请 #33 可转为直接立项，父项目继承版本有效；未代用户立项或取消真实待办。
- 公网、内网 API 与前端代理 readiness 正常。内网进程启动时间晚于本次源文件修改。
- 验证期间本机重启导致进程中断，已恢复服务并重跑未完成检查；中断测试库与合成员工会话按 runner 所有权标记核验后清理，未修改业务库记录。
