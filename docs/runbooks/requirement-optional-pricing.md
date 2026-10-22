# 需求计价方式非必填（2026-10-19）

创建与编辑需求时允许计价方式留空；提交校验允许留空需求进入可承接状态。
填写时仍只接受包时、包天、包月、计件，历史非标准值仍需修改或清空。
已提交需求也能清空此字段。报价和子项目报价的必填规则保持原有业务要求。

接口此前已接受缺省值和空字符串，本次没有模型、路由或接口契约变更。
前端取消必填标记与校验并启用清空，空值按现有规则提交为空字符串。

## 发布

后端在现网 `mmos-public-backend:20261019-pmo-b3da07a` 上只覆盖 `catalog.py`，
已核对该文件基线与主线一致。发布前备份数据库，仅重建后端。

    docker build -f deploy/compose/Dockerfile.requirement-pricing-fix -t mmos-public-backend:20261019-requirement-pricing apps/erp-server/src/modules/annotation/use_cases
    docker compose -f deploy/compose/compose.public-tunnel.yaml up -d --no-deps backend

前端从与当前后端一致的 `b3da07a` 干净快照加入本次 `fieldDefinitions.ts` 修改，
使用 Node 22.22.2 构建，上传到新 release 后原子切换 `current`。
不将工作区其他未提交的前端改动打包发布。

后端回退镜像为 `mmos-public-backend:20261019-pmo-b3da07a`；前端回退为切换前记录的 release。

## 验证结果

- 前端 63 项 Vitest、ESLint、TypeScript 和生产构建通过。
- 后端 113 项回归、Ruff、Django check 与迁移漂移检查通过。
- 新前端 release 为 `/var/www/mmos-public/releases/20261019-optional-pricing`，
  前一版本为 `/var/www/mmos-public/releases/20261016120224`；保留旧静态资源以兼容已打开页面。
- 公网 readiness 的数据库与缓存均正常；已用真实登录会话确认创建表单的计价方式不再带必填标记。
- 页面检查未创建测试业务记录；空值创建、提交及已提交需求清空均由隔离测试库验证。

## 同日内网旧进程补充处理

15:03 的需求提交仍在内网 `8080` 的旧 Django 进程执行，审核日志将空计价方式记录为唯一缺失项。
该进程 14:07 启动，早于 14:39 的代码修改，且使用 `--noreload`；公网镜像虽已更新，
不能刷新内网进程加载的模块。这是运行实例遗漏更新，并非表单缓存或其他可选字段缺失。

核实监听进程确为本项目后，重启 `scratch/run-lan-backend.ps1`。
分别验证 `http://127.0.0.1:8080/health/ready`、
`http://192.168.90.16:4175/health/ready` 与公网 readiness；
Vite 只绑定配置的局域网地址，不能用 `127.0.0.1:4175` 判断它是否停机。

20 项计价相关回归通过；已在真实登录会话重新提交需求 `REQ-00000044`，
保持计价方式为空，状态从待补充变为可承接。未批量修改其他需求。

后续后端发布须同时核对公网容器、内网 `--noreload` 进程及其前端代理实际入口，
并确认启动时间晚于本次代码修改；只看镜像标签或磁盘源码不足以证明所有入口均已更新。
