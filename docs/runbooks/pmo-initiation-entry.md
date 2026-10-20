# PMO 从需求发起直接立项

PMO 的 `assign_application_pm=all`、`direct_create_project`、申请查看与编辑范围以及有效人员资格共同决定 PMO 发起入口；角色名称不能替代这些条件。

2026-10-19：直接立项不再要求当前任职部门等于 `ProjectAuthorizationPolicy.department`，也不要求存在该固定部门策略。授权仍由现有权限系统计算（支持人员、岗位、部门授权及显式拒绝），保留有效登录身份、当前任职、申请归属、数据范围和版本校验。部门变化若导致原部门授权失效，仍会失去相应权限；本次只是取消授权之外的固定部门硬限制。历史审计不改写，新的立项依据记录实际任职部门。

原先只有立项列表的专用按钮使用 PMO 接口。需求列表和详情仍调用普通 PM 承接接口，导致具备 PMO 权限的账号创建 `initiation_entry=PM` 草稿，只能提交审核。

立项列表对 PM 与 PMO 统一显示“发起项目立项申请”；需求列表与详情统一显示“发起立项申请”。具备指定 PM 权限时复用选择弹窗并固定当前需求，支持选择负责 PM；普通 PM 保留本人承接流程。

申请的操作资格由后端按实际发起人当前权限决定。具备完整 PMO 直接立项资格的本人，即使申请最初从通用 PM 承接接口创建，也显示“确认立项”，不显示“提交审核”；不具备资格的 PM 仍提交审批。直接立项保留身份、数据范围、必填信息、版本和人员资格校验。

现有申请不需要撤回重建，也不改写原入口标记或伪造审核记录；已提交的本人申请可按当前直接立项资格转换并取消原待办。普通 PM 及他人的申请不能借此绕过审核。子项目后续也按同一原则识别 PMO 并要求选择负责 PM，详见 [子项目立项修正](pmo-subproject-initiation.md)。

## 发布

前端从 `85cdedd` 干净快照加入本次入口运行时文件构建，不包含其他未提交页面修改。

后端镜像基于 `mmos-public-backend:20261019-requirement-pricing`，核对 applications.py 原始基线后仅覆盖该文件：

    docker build -f deploy/compose/Dockerfile.pmo-entry-fix -t mmos-public-backend:20261019-pmo-unified-entry apps/erp-server/src/modules/annotation/use_cases
    docker compose -f deploy/compose/compose.public-tunnel.yaml up -d --no-deps backend

同步重启内网 8080 的已核实 Django `--noreload` 进程。无需迁移数据库，也不自动撤回或重新创建真实业务申请。

公网前端发布到 `/var/www/mmos-public/releases/20261019-pmo-unified-entry`，保留旧哈希资源并原子切换 current。原始前端回退目标为 `/var/www/mmos-public/releases/20261019-hr-approval-pages`，后端回退镜像为 `mmos-public-backend:20261019-requirement-pricing`。

## 验证

- 77 项相关 Vitest、64 项后端 Pytest 通过；ESLint、TypeScript、生产构建、Ruff、Django check 与迁移漂移检查通过。
- LEGACY 与 GRANULAR 各 5 项真实 Session/HTTP Playwright 通过，覆盖普通 PM 提交审核、三个页面入口的 PMO 直接立项，以及通用 PM 承接接口创建的 PMO 草稿直接立项。
- 已核对真实截图账号的现有草稿 #52 返回 `can_direct_initiate=true`、`can_submit=false`，未修改草稿内容或代用户立项。
- 公网、内网后端及内网前端代理 readiness 均正常。
