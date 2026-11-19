# 人员调配服务器部署计划

> 使用 subagent-driven-development 完成兼容整合及独立审查，主任务执行服务器操作。用户已授权部署到 192.168.109.52。

**目标：**在现有局域网版本 27e616df 上加入 f95de4ca 的人员调配功能，保留服务器现有功能、配置与数据。

**架构：**独立工作区整合两个固定提交，创建新的构建目录和镜像。沿用服务器实际 Compose 服务、环境与挂载；不覆盖密钥，不启用新公网入口，不导入合成数据。

**技术栈：**现有 React/TypeScript、Django/Python、PostgreSQL 18、Redis 8、Docker Compose。

## 1. 整合和验证

- [ ] 解决 access.py 的 no_key/include_members 参数及 AppRoutes.tsx、breadcrumbs.ts、router.ts 入口冲突，保留双方功能。
- [ ] 新增无数据库操作的合并迁移，依赖 annotation.0156_recheck_cross_project_hours 和 annotation.0144_project_member_permission_revision；不修改既有迁移。
- [ ] 检查自动合并的权限、公开服务、产出与通知调用边界；权限有未确认业务差异时暂停询问。
- [ ] 运行后端相关 pytest、Ruff、Django check、迁移漂移；重生成 API 契约；运行前端相关测试、类型检查、ESLint 和构建。
- [ ] 独立审查整合增量，固定部署源码及构建摘要。

## 2. 服务器准备和迁移演练

- [ ] 核实实际 Compose、后台服务及公网服务的数据连接，仅输出非敏感配置摘要。
- [ ] 在 /home/mc/mmos/builds 下新建本次目录，上传源码/前端构建并核对 SHA-256；基于当前镜像构建同版本运行镜像。
- [ ] 保留当前 Compose、版本、运行配置和数据库备份（受限权限）；在隔离 PostgreSQL 18 实际恢复并执行完整迁移、check、迁移漂移和只读人员预检。
- [ ] 确认磁盘余量及任务状态，确定所有写入者均已覆盖后再切换。

## 3. 切换和验证

- [ ] 停止入口、生产者和业务 worker，保留数据库和 Redis；最终备份并核验恢复/迁移。
- [ ] 完整执行新迁移图，再启动同版本局域网 API、前端及既有后台服务；不新增外部业务通知操作。
- [ ] 验证 health/ready、runtime-version、匿名权限拒绝、后台任务、迁移状态和页面资源；失败则保持维护并定位，不自动覆盖数据库。
- [ ] 保存部署报告和回退边界，报告实际目录、版本、入口和验证结果。
