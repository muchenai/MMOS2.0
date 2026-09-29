# MMOS 品牌与发行包更名设计

## 文档信息

- 状态：方案已口头确认，文档待用户审阅
- 日期：2026-09-29
- 基线：`main` 的 `fc3ebc1`；隔离分支 `codex/mmos-rebrand`
- 范围：当前仓库的用户可见品牌、API 文档标题、现行 README、npm 工作区包名与 Python 发行包名

## 背景与目标

当前管理端页面、API 文档和发行包仍以 Enterprise ERP 命名；用户已确认将产品名称统一为 **MMOS**，包括技术包名。仓库已有 MMOS 视觉复用记录（ADR-0005），但本次只是当前 ERP 实现的命名调整，不把另一个 MMOS 原型的运行时、数据或密钥并入本仓库。

目标是：登录与认证后界面、浏览器标签、API 文档、当前项目说明都展示 MMOS；本仓库私有 npm 包改用 `@mmos/*`，Python 发行包改用 `mmos-server`；全量依赖解析、脚本、CI、生成契约和测试仍能运行。此更名不改变业务数据、权限、路由或外部系统连接。

## 方案选择

1. **一次性更名私有工作区包（采用）**：同步修改包声明、引用、锁文件和调用脚本。现有 npm 包均标为 `private`、通过 `workspace:*` 引用，仓库内未发现必须维持旧包名的发布消费者。
2. 先建旧名兼容别名再渐进切换：适用于已有外部包消费者的项目；当前会产生两套包名和构建路径，增加维护成本。
3. 连数据库、容器、Python 模块和外部路径一起更名：需要部署与数据迁移，风险与纯品牌需求不相称。用户已明确本次保留这些运行标识。

## 命名映射与改动范围

| 现有标识 | 新标识 | 用途 |
| --- | --- | --- |
| `Enterprise ERP` | `MMOS` | 登录页、侧栏品牌、浏览器标题、Logo 替代文字、现行 README 标题 |
| `Enterprise ERP API` | `MMOS API` | Django Ninja 文档与导出的 OpenAPI `info.title` |
| `enterprise-erp` | `mmos` | 根 npm 工作区包名、README 示例根目录名 |
| `@enterprise-erp/*` | `@mmos/*` | `web-admin`、`ui`、`api-client`、`config`、`e2e` 的 npm 包名、imports、依赖、脚本和 CI 过滤器 |
| `enterprise-erp-server` | `mmos-server` | `apps/erp-server/pyproject.toml` 的 Python 发行包名及 `uv.lock` 项目记录 |

React 页面品牌采用一个应用级常量，供登录页与认证后侧栏复用；`index.html` 的静态标题写为 MMOS，并用测试防止漂移。共享 `AppShell` 继续通过 `title` 接收名称，不在 `packages/ui` 内硬编码产品名；没有 Logo 时的折叠态也不再固定显示“ERP”，而从传入标题派生。现有 Logo 图形继续使用，不另行生成或改动。登录页的图像替代文字与可见标题一致。已有通用“ERP”业务术语不做全局替换。

API 更名只修改 Ninja 文档标题；使用现有导出命令更新 `contracts/openapi/schema.json`，按工程规则执行 `pnpm api-client:generate` 并检查生成客户端。接口路径、operationId、请求响应和鉴权逻辑不变；不需要 Migration。

包名更改同步覆盖根与子 `package.json`、TS 导入、`pnpm-lock.yaml`、前端／E2E／契约脚本、CI、包说明，以及 Python `pyproject.toml` 与 `uv.lock`。使用包管理器重算锁文件，不手改第三方依赖版本。把当前 `AGENTS.md` 的项目规则标题改为 MMOS；不追改历史 ADR、已批准的旧设计文档或历史提交。

## 保持兼容的运行标识

本次**不修改** `erp_server` Python 模块与 Django settings 路径、数据库名和用户名 `enterprise_erp`、测试数据库派生名、Compose 项目名与镜像名、Celery 应用标识、TOS 对象前缀、API URL、环境变量名称或业务表名。这些标识可能关联已有部署和数据；将来若要迁移，须独立设计备份、切换与回滚流程。README 可说明旧数据库名仍是兼容性的运行默认值，而非当前产品名称。

此前尚未合并的 `codex/global-breadcrumbs` 分支仍可能保留旧品牌字符串。本次不擅自合并或重写该分支；未来集成时必须以 MMOS 为最终品牌并复核面包屑。当前 `main` 的未提交修改保持原状，本次设计与后续实现均在隔离分支完成，不混入那些修改。

## 验证与交付

1. 更名前基线：隔离分支安装依赖后，`pnpm test:web` 已通过 28 个文件、155 个测试；测试环境仍打印 CSS 解析警告。更名后复跑并如实记录完整套件结果。
2. 前端：`pnpm install --frozen-lockfile`、ESLint、TypeScript、Vitest、生产构建；登录页、认证后品牌、浏览器标题和退出返回路径增加或更新断言，关键 UI 流程做 Playwright 验证。
3. 后端与契约：Ruff、`pytest`、`manage.py check`、Migration 漂移检查、`pnpm api-client:generate`、`pnpm contracts:check`；断言 OpenAPI 标题为 `MMOS API`，其余 API 合约无意外变化。
4. 包解析：验证 `@mmos/*` 工作区依赖和 `mmos-server` 安装元数据；搜索旧名称，逐项核对仅存在于本设计明确保留的运行标识与历史文档中。
5. 交付仍保留隔离分支与工作区；不自动推送、合并、迁移数据库或重启本地 4175 服务。若要应用到带未提交修改的 `main`，须先做冲突检查并由用户决定集成方式。

## 风险与假设

- 本设计假设当前私有 npm 包没有仓库外消费者；若发现外部依赖，需改为兼容别名或协调迁移后再更名。
- npm／Python 发行包更名会影响基于包名的安装命令和缓存；CI 与 README 必须同步，锁文件必须保持可复现。
- 文案和包名不同步会造成 UI、OpenAPI 和构建命令不一致；验收时分别检查，不以全文机械替换代替范围判断。
- 当前主工作区有其他未提交 UI 工作，隔离分支不包含这些修改；在合并回主工作区后的组合状态仍需重新验证。
