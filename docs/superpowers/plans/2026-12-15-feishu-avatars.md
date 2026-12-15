# 飞书工作头像实施与验收

目标是让已核验的同事在首次登录前即可展示头像。依照已确认的方案，授权和绑定后补缺，成功登录时更新本人，历史补齐由管理员一次性执行，不增加定时任务。

## 取图与保存

- [x] 在 `apps/erp-server/tests/test_feishu_avatars.py` 验证未登录、跨应用、无权限、错误图片和重复执行。运行 `uv run pytest tests/test_feishu_avatars.py`。
- [x] 在 `integration/feishu/avatar_client.py` 按应用和租户分组读取通讯录，每批最多 50 人。核对工号、工作账号和状态后下载 240 像素缩略图。
- [x] 在 `integration/use_cases/avatars.py` 按身份摘要查找私有文件，校验图片，更新成功后替换旧图。失败只重试失败项，日志不含头像地址。
- [x] 在 IAM 开通、SSO 和飞书映射确认后通过 `transaction.on_commit` 投递。命令 `uv run python manage.py backfill_feishu_avatars` 默认只统计在职人员，`--apply` 补缺，`--person-id 数字 --refresh --apply` 单人刷新。重跑时跳过已补齐的头像。

## 展示和权限

- [x] 会话、人员主库、详情和人员选择接口返回可选的站内头像地址。读取时再检查本人或人员可见范围。执行 `pnpm api-client:generate`。
- [x] 用 `packages/ui` 的共用组件展示头像，图片不可用时显示姓名首字。验证用户菜单、个人中心、主库、详情和人员选择器。
- [x] 运行相关 pytest、Django check、迁移漂移检查、Vitest、静态检查、类型检查和前端构建。浏览器测试使用合成数据，存储测试使用隔离文件目录。

## 后续上线时的检查

本次仅完成代码和本地验证。未执行生产迁移、批量下载或存储写入。

1. 发布时按项目流程应用迁移（含 `integration.0067_feishu_avatar`），确认应用和 Celery 工作进程都使用新代码、同一套私有文件存储及对应的飞书应用配置。
2. 在后端环境运行 `python manage.py backfill_feishu_avatars` 预览。输出中的 `employed` 是在职内部人员数，`eligible` 是映射可核验人数，`missing` 是缺头像人数，`skipped` 是缺少可靠映射或存在身份冲突的人数。预览不请求飞书，不写入文件。
3. 确认执行范围后，用 `python manage.py backfill_feishu_avatars --apply` 仅补缺。任务按批处理，失败项最多重试两次，最终仍失败时命令会返回非零退出码。修复异常后可重跑，再次预览核对剩余人数。
4. 单人手动刷新使用 `python manage.py backfill_feishu_avatars --person-id <系统人员ID> --refresh --apply`。没有启用全员定时任务。登录后若任务未完成，页面仅在第 3 秒、第 20 秒复查当前会话，更新完成、退出或登录失效即停止。
5. 头像是受当前网页会话和人员可见范围约束的私有图片。抽查本人、未登录过的在职员工、权限外人员、身份冲突、图片不可用和撤权后的旧地址。头像不可用时显示姓名首字。CLI 令牌单独不能读取图片。
