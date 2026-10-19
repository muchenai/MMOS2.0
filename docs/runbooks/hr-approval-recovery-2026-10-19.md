# HR 审批接收恢复（2026-10-19）

## 范围与原问题

用户确认修复审批接收与展示；不启用人事自动生效、不重放历史、不修改飞书审批实例、人员或登录授权。

本次检查的业务库为 `enterprise_erp`。运行配置已经使用独立 HR 应用，但唯一同步配置仍属于登录/目录应用；监听进程缺失，`listen_feishu_approvals --check` 返回 `approval_observation_not_configured`，审批 Inbox 和展示投影均为空。

## 已实施

- 核验唯一允许租户、有效公司根节点及维护人的全量映射权限后，为 HR 应用新增同步配置 2（只读、INITIALIZING）；保留原配置 1 及其版本，不复制人员映射或扩大授权。
- 经既有审计服务记录 `feishu_sync.config_initialized`。两个配置均保持 `approval_enabled=false`、`writeback_enabled=false`，运行时保持 `FEISHU_APPROVAL_PROCESSING_ENABLED=false`。
- 使用 HR 应用凭据调用三项固定审批定义的订阅接口，均返回 `1390007`（已存在）。该响应不单独证明实时接收；实际接收证据见下文。
- 新增 `deploy/compose/compose.hr-approval.yaml`，复用已验证的公共后端镜像，不重启原后端和业务 Worker。独立启动监听器、展示 Worker、展示调度器，均配置 `unless-stopped`。
- 展示 Worker 只消费 `hr-approval-display` 队列；调度器每 60 秒只投递展示补读任务，补读仅保存安全展示投影，不产生 HR 执行证据。

## Celery 配置注意与本次纠正

当前 Celery 使用 `namespace=CELERY`。直接赋值 `app.conf.beat_schedule` 未覆盖 Django 的 `CELERY_BEAT_SCHEDULE`，初次新调度器短暂投递过一轮默认恢复任务。发现后立即停止该调度器，核对业务审计无新增操作、审批执行证据及审批驱动的人事异动均为 0。

修正为 `app.conf.update(CELERY_BEAT_SCHEDULE=...)` 和 `CELERY_TASK_ROUTES`，在启动前断言限定 schedule 和路由；之后重新创建本次专属展示服务。不要用全局 Beat 代替此展示调度器，也不要移除这些断言。

## 运行与回退

从仓库根目录运行，私有环境文件使用已有 `.data/mmos-public/runtime.env`，不要输出或提交其内容。

```powershell
docker compose -f deploy/compose/compose.hr-approval.yaml config --quiet
docker compose -f deploy/compose/compose.hr-approval.yaml up -d
docker compose -f deploy/compose/compose.hr-approval.yaml ps
```

可用 `MMOS_HR_RUNTIME_IMAGE` 明确指定已验收镜像。本次部署固定到现有后端镜像 ID，未重新构建业务镜像。默认标签只适用于本机已有镜像，迁移环境前应明确替换。

回退接收及展示调度时，仅停止这组服务；保留已收事件和配置，不删除、不反向释放观察事件：

```powershell
docker compose -f deploy/compose/compose.hr-approval.yaml stop
```

## 验收与剩余边界

- 配置预检通过，监听器真实输出 `feishu_ws_connected`。
- 13:24:48（北京时间）收到真实转正审批回执 1，随后收到回执 2，均为 PENDING / OBSERVED；未主动创建或审批测试单据。
- 13:29 两条展示投影均已 READ、无错误；管理员公开查询服务可读取两条审批记录。新专用 Worker 已实际执行展示扫描及补读，原 Worker 默认恢复任务计数未再增加，证明修正后未继续调度默认业务任务。展示补读按一分钟周期执行。
- HR 应用尚无独立人员映射，显示姓名/工号未匹配是独立边界；不能复用另一个应用的 open_id，不能按姓名或发起人猜测绑定。补齐映射需独立核验工号与公司，不自动批量导入或开通账号。
- 本次不补拉停机期间的历史审批，不执行任何人事状态变更。持续连接不替代每类真实事件的后续验收。
