# 后端测试优化验证记录（2026-10-27）

## 范围与版本

- 独立工作区：`backend-test-preflight/Intelligent Business Analysis Platform`。
- 基础提交：`74e727fc0c91d1efe07d98530157e8f6cb6d03ef`，本次工具修改尚未提交。
- 没有修改业务模型、接口、数据库迁移和业务测试断言；没有修改或停止其他工作区的进程。
- 没有合并、推送、部署，也没有把本次专项结果标作主线程的完整回归结果。

## 已实现

1. `scripts/test_gate/backend.py`：检查实际 Django/Celery 设置、受保护测试库、PostgreSQL 18
   和建库权限、三个 Redis 存储；缺失配置在连接测试服务前失败，诊断不输出凭据。
2. `scripts/test_gate/runner.py`：复用现有实时 collection / LPT 文件分片，默认 2 并发，
   支持 1～4 并发。新建本轮独有的 PostgreSQL/Redis，分片之间隔离数据库和 Redis DB。
   拒绝远端 Docker；清理必须匹配完整容器 ID 与本轮所有权标签。退出码、JUnit 节点全集、
   HEAD 和工具指纹共同校验；未知、遗漏、重复或失败不允许报成功。
3. `scripts/test_gate/timings.py`：记录 setup/call/teardown 时间，输出最慢阶段和执行进展。
4. `scripts/test-backend.py`、`package.json`：增加并行入口与只读预检；原提交前串行入口
   保留对未提交后端代码的支持，增加相同预检及慢测试输出。
5. `.github/workflows/baseline.yml`：在既有完整后端验证前加入同一预检，不减少 CI 检查。
6. `scripts/static_checks.py` 与 `scripts/tests/*`：将执行入口纳入统一检查，新增安全测试。

完整使用说明见 [测试门禁](test-gate.md#隔离执行与环境预检)。

## 真实验证

命令：

```powershell
pnpm test:backend --jobs 2 --file tests/test_health.py --file tests/test_person_link_execution.py
```

第一次成功验证：46/4899 项专项全部通过；人员关联分片 107.05 秒，健康检查分片 4.27 秒。
本轮服务与测试流程共 173.79 秒（旧版计时尚不含 collection）；清理成功。

随后使用上述两个不重叠 XML 作为历史耗时复验：46 项全部通过，清理成功。
报告：`scratch/test-results/backend-f352a186af53/summary.json`。

| 阶段 | 实测秒数 |
|---|---:|
| 收集与规划 | 11.12 |
| 服务准备与预检 | 7.52 |
| Django 检查与空库迁移 | 51.08 |
| 双分片测试（墙钟时间） | 108.77 |
| 清理 | 1.52 |
| 整体 | 180.12 |

人员关联模块 40 项、健康检查 6 项；完整升级与 `manage.py check`、迁移漂移检查通过。
工具安全测试 40 项通过（包含真实 Pytest 阶段报告、真实缺失配置预检，以及本地 Docker
上下文检查）。统一静态检查覆盖后端、工具、E2E Python 和前端 ESLint。

首轮阶段记录显示人员关联第一个用例 setup 42.07 秒；这包含首次测试库初始化，不能解释为
该业务函数执行了 42 秒。此前 99 分钟的全量运行与此次专项不能直接比较。

## 尚未验证或未改动

- 未重复运行 4899 项全量或做同版本串行/并行 A/B，因此没有承诺全量加速比例。
- 未进行 GitHub 远端 CI 验证；CI 仍运行完整串行后端回归。
- 未跳过、合并或重写迁移测试；没有扩大有状态权限夹具的共享范围。
- 下一阶段应在固定提交上运行完整分片回归，再用 phase 报告定位迁移/夹具优化，不能只按
  单项 JUnit 总时间就删减历史数据与授权保留测试。
