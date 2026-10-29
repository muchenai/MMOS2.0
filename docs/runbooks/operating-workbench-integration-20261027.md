# 经营工作台本地集成验证（2026-10-27）

## 集成范围

- 经营工作台 c60b047 + main 74e727f。
- 从 codex/unified-output-source 暂存区导出统一产出源补丁合入；原工作区和暂存区保留。
- 合并启动待办、经营待办的计数、权限过滤和目标链接。
- 新增 annotation 0087 空合并迁移，同时依赖 0086_operating_source_units 与 0082_output_sync_schema_attempts，不修改已有迁移。
- 重新生成 OpenAPI 和前端客户端。

## 验证

- 后端经营、财务、岗位成本、启动待办、统一产出源等组合：429 passed。
- 待办跨功能计数回归：4 passed。
- 前端输出、启动、待办及受影响项目/验收页：164 passed；经营组件专项通过。
- 经营工作台模拟接口 Playwright：3 passed。
- 静态检查、TypeScript、契约及生产构建通过；大 chunk 提示仍存在。
- 本地业务库备份恢复到随机临时库后完整迁移成功，Django check 和迁移漂移检查通过；临时库已删除。
- 不是完整远端 CI 或真实业务金额对账结果。

## 发布注意

当前运行代码来自其他工作树；发布时 server/worker/beat/frontend 必须切换同版。
私有 runtime_settings 原有 Beat 白名单需补 recover-operating-calculations 与 operating-friday-reminders，不能启动重复调度器。
业务库已按用户要求清空项目、需求、客户、财务账目，不得为验收擅自补造真实业务数据。
迁移和部署不自动给已有角色授予新增经营权限。
