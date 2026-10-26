# 报价审核签单要求

## 使用方式

1. 客户管理员在「客户管理 → 管理客户」勾选「报价通过前必须完成签单确认」。该规则绑定客户主数据 ID，不因客户改名失效，不按名称推断。
2. PM 正常提交项目报价。具备当前项目报价审核权限且不是本次报价提交人的用户，从报价详情或待办中心审核。
3. 开启规则的客户，通过前填写「确认结果＝已确认」「确认时间（北京时间）」并上传一份签单凭证。AIDP 项目 ID、AIDP 子项目 ID 选填。未确认不能通过；退回只需填写原因。
4. 上传中的文件不能提交。文件必须通过现有真实内容校验，属于本项目、用途为 SIGNING、状态 READY，存储对象存在。图片、PDF 支持受控预览；所有支持的格式均可受控下载。
5. 审核通过后展示当轮签单信息。报价事件和业务审计保存字段快照，客户后续配置变化不改写已通过记录。历史已通过报价不补造签单资料。

## 权限与边界

- SIGNING 上传需要当前待审核报价的审核能力，不为审核人额外授予报价编辑权。
- 原有项目数据范围、禁止自审、乐观版本校验继续生效。待办和报价入口执行同一服务。
- 退回后新一轮报价不复制上一轮审核确认材料，避免复用过期签单依据。
- 本次只保存 ERP 内部签单确认，不调用飞书审批或客户外部签单 API，不启用飞书业务处理/回写。
- 本期每轮关联一份凭证；多个材料可整理成一份允许的 PDF。上传和业务审核分开，未关联的上传不等于审核成功。
- 真实 TOS 的可用性取决于当前存储配置；隔离自动化测试使用 Django 受控存储，不代表 TOS 外部服务已经验收。

## 本地部署

用户已明确允许本次跳过备份直接本地部署，因此本次不新建数据库备份。新增迁移只增加客户策略及报价审核字段，不删除表、字段或历史迁移，不回填已通过报价。

1. 核对主目录当前提交和未提交文件，保留其他工作；整合最新主线后重新生成 OpenAPI / TypeScript 客户端。
2. 在隔离 PostgreSQL 18 完成迁移、单元/集成和浏览器回归。数据库检查命令使用真实存在的隔离基础库；不要把不存在的基础库警告当成迁移历史验证通过。
3. 暂停 ERP 后端、Worker、Beat、审批长连接，保留 PostgreSQL / Redis；在代码切换完成后完整执行新增 Migration，检查 `check`、`makemigrations --check --dry-run`、`migrate --check`。
4. 核对现有字节客户记录：KH000002（在用）、KH000001（停用历史客户）。只对名称和编码均核实一致的这两条记录开启策略，使用客户公开服务并记录业务审计。不把环境特定客户数据写入通用迁移，不自动增加客户。
5. 重启上述开发服务，保持原权限模式、飞书审批处理和真实写回开关不变。4175 前端继续热加载。
6. 只读检查字节策略、已有报价状态和签单空值，检查 live / ready。不得在真实报价上模拟审核通过。

部署失败时先保持写服务停止并核对迁移状态；不要自动回滚 DROP 新字段，以免丢失部署后产生的签单信息。若需要恢复，使用经过核对的旧代码和单独评审的恢复步骤。

## 验证命令

后端目录：

```powershell
uv run ruff check .
uv run ruff format --check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest tests/test_quotation_signing.py tests/test_quotations.py tests/test_controlled_files.py tests/test_granular_retained_permissions.py -q
```

根目录（Node 22.22.2 / pnpm 10.27.0）：

```powershell
pnpm api-client:generate
pnpm lint
pnpm typecheck
pnpm test:web
pnpm build:web
pnpm contracts:check
pnpm test:e2e:project --mode GRANULAR quotation-workflow.spec.ts
pnpm test:e2e:project --mode LEGACY quotation-workflow.spec.ts
```

必须先设置专用测试数据库环境，不得把真实原库用于 Pytest / Playwright 写入。运行器会创建并清理其拥有的随机命名合成数据库。
