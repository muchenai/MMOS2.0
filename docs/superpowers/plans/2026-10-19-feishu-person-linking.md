# 人员飞书关联工作台 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让授权管理员在人员详情或人员列表核验并建立通讯录/HR 应用映射，独立展示登录状态，安全刷新审批姓名与工号。

**Architecture:** integration 持有预检、批次、映射和飞书读取；IAM 提供最小登录状态查询；HR 人员事实只读。所有对外入口经 services，异步任务经提交后投递，按人小事务处理，旧人员映射入口不得成为核验旁路。

**Tech Stack:** React 19、TypeScript、Vite、Ant Design；Python 3.13、Django 5.2 LTS、Django Ninja、PostgreSQL 18、Redis、Celery；Pytest、Vitest、Playwright。

**Spec:** `docs/superpowers/specs/2026-10-19-feishu-person-linking-design.md`

## Global Constraints

- 每批最多 100 人；预检 10 分钟有效；最多 3 次瞬时故障重试。
- 不实现人员资料覆盖、工号更正、已有绑定替换/删除、账号自动开户、登录停用、权限授予或人事审批自动生效。
- 本地人员 ID 不变；同租户稳定 user_id 与准确工号核验，各应用 open_id 分别读取；姓名不作匹配兜底。
- 不新增默认授权；不改变旧目录导入 `current_configs` 的登录应用范围。
- 不使用真实 8 人做测试；不改业务库、不重启服务、不合并或推送，发布另行确认。
- 保留当前主目录中出勤 UI、部署配置、运行记录与 CLI 文档的未提交改动。
- 不改写历史迁移；OpenAPI 与 API Client 同步生成。
- CLI 仅可辅助诊断；产品运行时不依赖本机 CLI 或它的默认应用身份。

## 环境与文件分工

执行前使用 using-git-worktrees：先检查已附属工作区及 `git worktree list`，有合适干净工作区则复用，否则取得隔离工作区同意后通过原生工作区工具从已确认规格提交创建。不要复用仍有其他任务工作的分支。

后端路径前缀 `apps/erp-server/src/modules/`：

| 文件 | 职责 |
|---|---|
| `iam/use_cases/person_login_status.py`、`person_identity_anchor.py` | 批量只读登录状态；当前登录应用的可信稳定身份锚点（内部只读） |
| `integration/models/person_identity_links.py` | 批次、逐人项、执行租约、核验回执 |
| `integration/dto/person_identity_links.py` | 请求/响应 DTO、profile 与状态枚举 |
| `integration/use_cases/person_link_access.py` | 范围交集、专用配置、状态/列表查询 |
| `integration/use_cases/person_link_preview.py` | 预检请求、候选读取和冲突分类 |
| `integration/use_cases/person_link_execution.py` | 确认、重核验、逐人幂等写入 |
| `integration/use_cases/person_link_refresh.py` | 有界审批展示刷新及状态 |
| `integration/use_cases/person_link_recovery.py` | 预检/执行租约的有界自动看护投递；不依赖全局 Beat |
| `integration/person_link_api.py` | Ninja 路由，不承载业务逻辑 |
| `integration/use_cases/directory_mappings.py` | 复用持久化、不留下旧写入旁路 |
| `integration/services.py`、`tasks.py` | 公开入口及可重试任务 |
| `audit/services.py` | 新动作和最小安全审计字段 |

前端创建 `features/person-links/`，内部包含 `api.ts`、`types.ts`、`PersonIdentityPanel.tsx`、`PersonLinkPreview.tsx`、`PersonLinkBatch.tsx`、`PersonLinkHistory.tsx`、`person-links.css` 及对应测试。接入 `hr/PersonDetailPage.tsx`、现有 `projects/BusinessPages.tsx` 的人员列表，以及 `organization-sync/MappingEditor.tsx` 的人员分支。共享展示组件若被多个模块复用，抽到 `packages/ui/src/` 而不是复制。

## Task 1：权限边界与独立状态查询

**Files:** 新增 `iam/use_cases/person_login_status.py`、`integration/use_cases/person_link_access.py`；修改两模块 `services.py`；测试 `apps/erp-server/tests/test_person_link_access.py`。

**Interfaces:**

```python
# IAM public service
def person_login_states(actor, person_ids: list[int]) -> dict[int, str]:
    # NOT_PROVISIONED / ENABLED / DISABLED / CONFLICT / RESTRICTED
    ...

# integration public services
def person_link_status(actor, person_id: int) -> dict: ...
def person_link_people(actor, *, q='', login_state='', hr_state='', offset=0, limit=20) -> dict: ...
# response: {count, items}; each item: person_id, name, employee_no,
# company_id, links:{login:{state,verified_at,reason},hr:{...}},
# login_access, can_preview, can_confirm
```

以上签名中的省略号仅表示接口声明，最终实现不得保留空实现。

- [ ] 建立测试工厂：复用 `tests/granular_helpers.py` 的 `create_ready_actor`、`grant_operation`、`attach_company_fixture`；创建同公司/异公司 Person、login/hr 两配置、未登录员工、禁用 LoginGrant。fixtures 返回真实 ORM 对象，不 mock 授权函数。
- [ ] 写失败测试，证明 HR 映射不能被误当成登录授权；无映射管理权限时不返回原始外部 ID；按范围过滤后 count 等于可见人数。

```python
def test_hr_mapping_does_not_enable_login(link_case):
    from modules.integration import services
    row = services.person_link_status(link_case.reader, link_case.hr_only_person.pk)
    assert row['links']['hr']['state'] == 'LINKED'
    assert row['login_access'] == 'NOT_PROVISIONED'

def test_scope_precedes_pagination(link_case):
    from modules.integration import services
    result = services.person_link_people(link_case.scoped_reader, limit=1)
    assert result['count'] == 1
    assert result['items'][0]['person_id'] == link_case.visible_person.pk
```

- [ ] 在隔离 PG18 环境运行 `uv run pytest tests/test_person_link_access.py -q`，确认因缺少新服务失败。
- [ ] 实现 SQL 范围交集：人员读取+集成读取；写入口再取管理映射+编辑人员范围。未知对象返回 404，无权登录信息返回 RESTRICTED，拒绝受限集成主体。复用 `business_authorization_summary`，不接受前端授权快照。
- [ ] 专用 selector 按 profile 解析服务器 `business_app('hr')`/`login_app()`、允许租户及唯一有效公司；不得扩大 `current_configs()`。最小状态以 mapping 和 IAM 查询结果计算；未曾可靠核验的旧映射显示待核实，不伪造最近核验时间。
- [ ] 运行测试及查询数量测试（1 人对 20 人不得线性查询）；提交 `feat: expose scoped person identity status`。

## Task 2：持久预检与真实身份核验

**Files:** 新增 integration 模型、DTO、`person_link_preview.py`；修改模型导出、公开服务及 tasks；追加 Django migration；测试 `test_person_link_preview.py`。

**Interfaces:**

```python
def create_person_link_preview(actor, *, person_ids, profiles, idempotency_key) -> dict: ...
def read_person_link_preview(batch_id: int) -> None: ...
def person_link_preview_detail(actor, batch_id: int) -> dict: ...
def person_link_preview_items(actor, batch_id: int, *, offset=0, limit=20) -> dict: ...
```

请求严格拒绝空集合、重复 person_id、超过 100 人、重复/未知 profile、跨公司选中集合；幂等摘要包括规范化人员集合、profiles、actor/company。相同键不同内容返回 409。

- [ ] 写真实数据库失败测试：没有账号但有公司工号者可预检；不同应用返回不同 open_id 仍为同人；缺工号、重复工号、工号变化、姓名不符、跨租户和读取失败分别分类；并发请求相同键只建一个批次。

```python
def test_two_apps_use_distinct_open_ids(link_case, contact_transport):
    from modules.integration import services
    batch = services.create_person_link_preview(link_case.admin,
        person_ids=[link_case.unlinked_person.pk], profiles=['login','hr'],
        idempotency_key='preview-two-apps')
    services.read_person_link_preview(batch['id'])
    item = services.person_link_preview_items(link_case.admin, batch['id'])['items'][0]
    assert item['classification'] == 'READY'
    assert item['profiles']['login']['classification'] == 'READY'
    assert item['profiles']['hr']['classification'] == 'READY'
```

`contact_transport` 用 `httpx.MockTransport` 模拟官方响应，按 app 凭据区分两应用并断言 user_id；不替换业务核验函数。

- [ ] 运行 `uv run pytest tests/test_person_link_preview.py -q` 观察失败。
- [ ] 建两个模型：批次字段 actor/company/profiles、status、version、expires_at、idempotency_key/request_digest、授权及配置版本；逐人项字段 batch/person、旧值摘要、每应用候选、classification、error_code、执行状态、attempt/lease_until/lease_token、展示刷新状态。候选 JSON 使用严格 DTO，只保留姓名/工号/稳定 ID/应用/租户/部门标签/账号状态，不存原始响应。
- [ ] 状态：批次 READING/READY/CONFIRMED/RUNNING/SUCCEEDED/PARTIAL/FAILED/EXPIRED；项 READY/UNCHANGED/BLOCKED、执行 PENDING/RUNNING/APPLIED/UNCHANGED/FAILED。数据库约束 actor+idempotency_key、batch+person 和有限重试计数；migration 名称由当前 graph 生成，不预设序号、不改旧迁移。
- [ ] 稳定身份优先来自同租户现有映射或 IAM 公开提供的已核实关联；缺失时从对应应用完整分页目录按准确工号匹配。每个应用只读一次目录供整批使用；复用已有结构化快照时校验 app/tenant/完整性/10 分钟时效，否则重新读取。应用范围变化、分页不全或超时返回读取错误而非未找到。
- [ ] `transaction.on_commit` 投递 `read_person_link_preview_task(batch_id)`；拒绝无授权网络读取。IO 在锁外，回写时锁批次并验证租约/版本，批次预览不保存映射。存储到期时间并提供过期状态，不清除历史结果审计。
- [ ] 跑迁移漂移及测试；提交 `feat: preview verified Feishu person links`。

## Task 3：确认、按人事务和安全审计

**Files:** 新增 `person_link_execution.py`；修改 `directory_mappings.py`、services、tasks、audit；测试 `test_person_link_execution.py`。

**Interfaces:**

```python
def confirm_person_link_preview(actor, batch_id, *, version, item_ids, idempotency_key) -> dict: ...
def execute_person_link_batch(batch_id: int) -> None: ...
def person_link_history(actor, person_id: int, *, offset=0, limit=20) -> dict: ...
```

- [ ] 写失败测试：成功项只新增目标映射；姓名/工号变动使预检过期；撤权后零写入；重复确认只建一次审计；第二应用冲突使同一人的第一应用也回滚；其他人员仍可成功。

```python
def test_confirm_does_not_provision_login(link_case, ready_batch):
    from modules.iam.models import User, LoginGrant, UserPersonLink
    from modules.integration import services
    before = (User.objects.count(), LoginGrant.objects.count(), UserPersonLink.objects.count())
    services.confirm_person_link_preview(link_case.admin, ready_batch.pk,
        version=ready_batch.version, item_ids=list(ready_batch.items.values_list('pk',flat=True)),
        idempotency_key='confirm-once')
    services.execute_person_link_batch(ready_batch.pk)
    assert (User.objects.count(), LoginGrant.objects.count(), UserPersonLink.objects.count()) == before
```

- [ ] 跑 `uv run pytest tests/test_person_link_execution.py -q` 确认失败。
- [ ] 确认重做权限、时效与 item 归属检查；不得把失败/其他批次项混入请求。业务回执幂等而不是直接重复调用 save。每人执行前重新读飞书候选，获取结构锁后按 config ID 排序锁配置、人员和映射，复核预检摘要、授权版本、工号/公司及已有绑定。
- [ ] 同人两应用原子提交。已存在且完全一致则 UNCHANGED；任何 open_id/user_id/union_id、工号、公司、租户冲突均阻断。不调用 HR 保存人员，不写 IAM 模型。
- [ ] 抽取 integration 内部共用映射持久化 helper；对外不暴露“跳过验证”参数。每条新映射版本推进写回批次 expected config version，在批次锁内识别自身推进；外部修改仍使后续项失效。
- [ ] 注册 `person_identity_link.previewed/confirmed/applied/failed` 动作及固定摘要字段（batch/item/person/profile/config/version/result/error_code），用现有映射审计记录身份摘要；不记录完整候选或 Token。关联记录查询先校验对象权限，再分页。
- [ ] 任务有限重试、数据库租约和 `acks_late` 防重；不增加全局 Beat。已有批次页可执行受控恢复：只重投租约到期且未超过 3 次的项；必须重核权限和身份。永久冲突不重试，提交后投递失败留状态并可恢复。
- [ ] 跑执行、并发、原有 `test_sync_mappings.py` 和 `test_hr_app_migration.py`；提交 `feat: confirm person links with atomic audited writes`。

## Task 4：展示刷新与旧入口收口

**Files:** 新增 `person_link_refresh.py`；修改审批展示元数据服务、`directory_mappings.py`、人员映射 DTO、tasks/services；测试 `test_person_link_refresh.py` 与 `test_sync_mappings.py`。

**Interfaces:**

```python
def refresh_person_link_approvals(item_id: int) -> None: ...
# MappingInput adds preview_item_id and preview_version for persons only.
# Existing directory import internal caller uses verified source receipt,
# not an optional boolean bypass accepted from HTTP.
```

- [ ] 写失败测试：绑定后已有未匹配审批姓名/工号出现；与该人无关审批不变；刷新失败不撤销映射；ApprovalEvidence、PersonnelChange 数量不变；旧 PUT 无有效核验依据必须拒绝。

```python
def test_refresh_never_executes_hr_change(linked_item, observed_approval):
    from modules.integration import services
    from modules.integration.models import ApprovalEvidence
    from modules.hr.models import PersonnelChange
    before = (ApprovalEvidence.objects.count(), PersonnelChange.objects.count())
    services.refresh_person_link_approvals(linked_item.pk)
    assert (ApprovalEvidence.objects.count(), PersonnelChange.objects.count()) == before
```

- [ ] 跑对应测试观察失败；明确兼容的目录导入路径也需保持既有来源完整性、工号/身份和权限校验，不接受客户端伪造 source receipt。
- [ ] 从当前应用已接收的最新审批事件中有界查询候选：已关联旧展示按人员索引；未匹配项按每页 20 条只读取得审批明确主体，与已核验身份相等后才调用展示 enrichment。仅检查本系统已接收的事件，不查询整个租户的历史审批，不调用审批执行/回放服务。批次保存游标和检查版本，任务最多 3 次重试，可分页续作。
- [ ] 使用 `transaction.on_commit` 投递刷新，结果区分 PENDING/SUCCEEDED/FAILED；一次读取资料可在 integration 内复用给 enrichment，避免两次读取不同版本。对无关项不写展示结果；主体含糊不以发起人兜底。
- [ ] 保留原有观察调度和 HR 处理开关状态；更新旧人员映射编辑 UI 使用新预检确认流程，旧 DTO/API 与生成契约同时更新。部门/职位映射不受影响。
- [ ] 跑 `test_hr_display.py`、审批展示/主体及映射回归；提交 `feat: refresh linked approval display without HR side effects`。

## Task 5：HTTP 契约与异常防泄露

**Files:** 新增 `integration/person_link_api.py`；修改 `integration/api.py`、DTO；测试 `test_person_link_api.py`；生成 `contracts/openapi/schema.json`、`packages/api-client`。

- [ ] 写真实 Django Client 失败测试，覆盖已确认规格的七组路由、202 异步响应、400/422 非法输入、401/403/404、409 过期与重复确认。复用真实 Session 与权限 fixtures，不 mock 路由处理器。

```python
def test_api_rejects_cross_person_confirmation(link_http_case):
    response = link_http_case.reader.post(
        '/api/v1/integrations/feishu/person-links/previews/1/confirm',
        data={'version':1,'item_ids':[999],'idempotency_key':'foreign'},
        content_type='application/json')
    assert response.status_code in (403,404)
    assert 'open_id' not in response.content.decode()
```

- [ ] 运行 `uv run pytest tests/test_person_link_api.py -q`，确认缺少路由导致失败。
- [ ] 实现 DTO 严格校验及薄路由，调用 Task 1–4 公共服务；列表 offset>=0、limit 1..100，响应只含授权范围字段。预览请求不接受任意 app_id/tenant_key/open_id，profile 必须为 login/hr。
- [ ] `pnpm api-client:generate` 后 `pnpm contracts:check`；检查生成差异无无关 API 变化；提交 `feat: expose verified person linking APIs`。

## Task 6：人员详情与批量操作界面

**Files:** 新建前端 `features/person-links/` 文件及测试；修改 `hr/PersonDetailPage.tsx`、`projects/BusinessPages.tsx`、`organization-sync/MappingEditor.tsx`；共用基础展示位于 `packages/ui`。

**Interfaces:**

```tsx
type PersonIdentityPanelProps = {personId:number; capabilities:Capabilities};
type PersonLinkPreviewProps = {personIds:number[]; onClose:()=>void; onApplied:()=>void};
// PersonLinkBatch: {batchId:number; onApplied:()=>void};
// PersonLinkHistory: {personId:number};
```

- [ ] 使用 frontend-design 与 ui-ux-pro-max，沿用 MMOS 当前样式。先写 Vitest：HR 已关联但登录未开通、错误类别禁选、超过 100 人阻断、旧技术入口转入预检、执行中禁止重复确认。

```tsx
it('does not offer login provisioning while linking HR identity', async () => {
  render(<PersonIdentityPanel personId={12} capabilities={readAndMapCapabilities} />);
  expect(await screen.findByText('人事审批身份')).toBeVisible();
  expect(screen.getByText('未开通')).toBeVisible();
  expect(screen.queryByRole('button', {name:'开通登录'})).not.toBeInTheDocument();
});
```

测试 fixtures 使用生成 Schema 的完整最小 DTO；仅 mock API 边界，不 mock 关联组件或权限判断。

- [ ] 跑 `pnpm --filter @mmos/web-admin exec vitest run src/features/person-links`，确认初始失败。
- [ ] api.ts 只使用生成客户端；状态三行纵向排列，技术信息折叠；左右对照窄屏变上下，长名称自然换行，读写按钮按 capabilities 和服务端 can_* 共同控制。
- [ ] 人员列表保留原字段与操作，加入关联状态筛选和显式勾选；筛选涉及新状态时使用 integration 范围列表，列表旧排序/分页及人员详情跳转保持一致，不让普通 HR 只读用户被新 integration 权限挡住整个原人员列表。无集成权限者隐藏新筛选与选择操作。
- [ ] 单人和批量共用预检组件，默认勾选缺失 profiles，展示“仅关联身份，不开通登录”。轮询只对进行中批次启用，确认后刷新状态/列表/审批。所有 401/403/404 与 PERMISSIONS_CHANGED_EVENT 清理候选、已选人员、批次、弹窗，忽略迟到响应。
- [ ] 测试取消、键盘选择、分页、部分失败、重新预检、核验无变更与账号状态 RESTRICTED；跑 ESLint、TypeScript、Vitest；提交 `feat: add person identity linking workspace`。

2026-10-19 最终评审裁定：Task 6 中将 UNCHANGED 当作不可选项的解释已废止。READY 与无异常的 UNCHANGED 均可由用户显式选择，不能自动勾选；BLOCKED 始终禁选。UNCHANGED 标为「核验无变更」，仅选择此类项时按钮为「确认核验」。执行仍校验完整权限、范围、来源和新鲜度，只增加核验回执/操作记录并更新最近核验时间；不修改映射 ID、版本或映射审计。技术候选 DTO 必须按每个人的最新 manage_mapping 范围投影，不能只依赖前端 capabilities。

## Task 7：隔离验收与交付

**Files:** 新增 `tests/e2e/specs/person-identity-linking.spec.ts`；扩展独立 integration 实流测试；新增 `docs/runbooks/feishu-person-linking.md`。

- [ ] 准备独立 PostgreSQL 18 与 Redis 测试实例；测试脚本启动前强制验证 host/port/database 白名单，拒绝 5432 业务库。不读取业务 Session、不使用实际 8 人。
- [ ] Playwright 合成接口页面验证 1440px 与 390px 的状态、长姓名、可/不可选结果、批量部分成功、权限撤销、无权限技术字段；真实 PG18 API 验证从预检到确认到已有审批匹配，外部飞书由可追踪固定响应适配器模拟。

```ts
await expect(page.getByText('人事审批身份')).toBeVisible();
await page.getByRole('button', {name:'核验并关联'}).click();
await expect(page.getByText('仅关联身份，不开通登录')).toBeVisible();
await expect(page.getByRole('button', {name:'确认关联'})).toBeEnabled();
await page.screenshot({path:testInfo.outputPath('person-link-preview.png')});
```

- [ ] 验证 before/after 指纹：Person、User、LoginGrant、UserPersonLink、权限/角色、既有 HR 异动和审批证据不变；映射、批次、逐人项、允许的审计与展示投影是唯一允许变化的对象。
- [ ] 验证 migration 正向/空库全图、原有映射 ID 保留；无自动权限授权。完整跑 `uv run ruff check .`、`uv run ruff format --check .`、`uv run python manage.py check`、`uv run python manage.py makemigrations --check --dry-run`、相关 pytest；前端 lint/typecheck/Vitest/build、contracts:check 和 Playwright。
- [ ] 请求代码审查并修正权限越界、旧入口旁路、并发与失败恢复问题；未通过的测试不能用跳过或放宽断言掩盖。报告实际测试数量，不把重叠测试累加为全量。
- [ ] 写运行手册：权限最小集、应用可见范围限制、配置检查、异常含义、账号授权独立、批次恢复、展示刷新失败处理、发布备份与回退注意事项。提交 `test: verify person identity linking lifecycle`。
- [ ] 交付本地代码、提交列表、测试证据与真实运行截图；明确未迁移业务库、未发布、未对实际人员新建关联。用户另行确认后才能做真实预检与发布。

## 自检覆盖与执行交接

规格覆盖：状态/权限 Task 1；应用身份和目录边界 Task 2；确认/审计/幂等/恢复 Task 3；审批副作用和旧入口 Task 4；路由/契约 Task 5；单人/批量/异常 UI Task 6；隔离实流及发布边界 Task 7。

本计划按完整功能串行可执行，不需新建对话。可选择子代理逐任务实现并两阶段审查，或当前会话按任务分批实施。两种方式都先验证隔离环境基线，均不触碰当前业务库和服务。
