# TOS 文件存储与历史迁移

适用于已部署显式文件位置模型及迁移0038的环境。实际迁移由操作员在冻结版本、备份和整合审查完成后执行。全过程保留本地原件，迁移命令没有删除操作。

## 共享私有配置

将以下结构保存到仓库外的受限 JSON 文件。值由操作员填写，凭据不得进入 Git、终端输出、报告或前端。

```json
{
  "version": "operator-approved-version",
  "TOS_ENABLED": false,
  "TOS_ENDPOINT": "https://tos-region.example",
  "TOS_REGION": "operator-region",
  "TOS_BUCKET_NAME": "operator-bucket",
  "TOS_ACCESS_KEY": "private-access-key",
  "TOS_SECRET_KEY": "private-secret-key",
  "TOS_KEY_PREFIX": "operator-approved-prefix"
}
```

共享 JSON 配置优先于环境变量中的对应设置。初始阶段在 JSON 内使用 `TOS_ENABLED=false`，让默认写入继续使用 LOCAL，同时为迁移提供独立的 TOS 目标。显式配置文件缺失、格式错误或未知字段会使加载失败。修改环境变量无法覆盖文件内的 `TOS_ENABLED`。

Endpoint 和 Region 应与桶所在区域一致。JSON 还支持可选 `TOS_SECURITY_TOKEN`、`TOS_CUSTOM_DOMAIN` 和60至3600秒的 `TOS_SIGNED_URL_EXPIRE_SECONDS`。临时凭据需要同时配置安全令牌。开发环境也可以仅通过同名 `TOS_*` 环境变量配置，且不指定 `TOS_CONFIG_FILE`。业务下载与预览入口执行当前权限核验。

容器必须挂载这份文件，并把 `TOS_CONFIG_FILE` 指向容器内路径。可在仓库外维护私有 Compose override，例如给实际存在的服务添加以下片段，并按实际服务名调整。

```yaml
services:
  project-worker:
    environment:
      TOS_CONFIG_FILE: /runtime/tos-settings.json
      LEGACY_MEDIA_ROOT: /app/media
    volumes:
      - type: bind
        source: ${PRIVATE_TOS_CONFIG}
        target: /runtime/tos-settings.json
        read_only: true
      - type: bind
        source: ${PRIVATE_LEGACY_MEDIA}
        target: /app/media
        read_only: true
  project-beat:
    environment:
      TOS_CONFIG_FILE: /runtime/tos-settings.json
      LEGACY_MEDIA_ROOT: /app/media
    volumes:
      - type: bind
        source: ${PRIVATE_TOS_CONFIG}
        target: /runtime/tos-settings.json
        read_only: true
```

这个片段展示切换到 TOS 写入后的只读历史挂载。默认 LOCAL 写入阶段仍需可写 media。Web 和所有实际读写文件的 Worker 使用同一配置版本与目的地，后台任务的默认存储设置也应保持一致。通用 project Beat 模板没有 media 挂载，若阶段性检查或任务仍需读取 LOCAL 文件，在私有 override 中补充只读挂载。仅在 TOS 使用且没有 LOCAL 依赖的环境可以省去 media 挂载。

提醒观察进程目前不读取业务存储文件，保留其独立启动及项目应用凭据隔离，不向它强加文件消费进程的启动条件。所有进程仍需可写的受限临时目录用于临时解析。可用 Django `FILE_UPLOAD_TEMP_DIR` 指定临时目录，临时目录与历史 media 分开。

## 迁移前核对

1. 使用同一冻结代码版本构建 Web、Worker 和 Beat，确认实际容器及服务清单。备份数据库并记录当前配置。执行完整迁移图，保留其他功能开关的既有状态。
2. 暂停相关文件写入和激励同步生产者，再生成最新盘点。历史数量仅用于参考。
3. 确认真实操作员仍为 active superuser，且未被禁止交互访问。命令使用其现有 ID，不创建临时管理员或授予权限。
4. 确认桶、区域和前缀属于本次操作员批准范围。仅由授权根操作员完成真实 TOS 隔离探针，不改变桶权限或其他前缀。
5. 确认 `LEGACY_MEDIA_ROOT or MEDIA_ROOT` 指向真实历史文件根目录。所有阶段从同一执行环境运行，例如统一使用容器内 `/app/media`。批次冻结根目录指纹，主机路径和容器路径变化会被拒绝。

## 执行顺序

以下参数均使用操作员确认的实际值，输出清单保存在私有位置。

```text
python manage.py migrate_business_files inventory --actor ACTOR_ID
python manage.py migrate_business_files register-local --actor ACTOR_ID --batch BATCH_UUID
python manage.py migrate_business_files status --actor ACTOR_ID --batch BATCH_UUID
python manage.py migrate_business_files run --actor ACTOR_ID --batch BATCH_UUID --limit 100
python manage.py migrate_business_files status --actor ACTOR_ID --batch BATCH_UUID
```

`inventory` 只写迁移台账和审计。它检查本地大小及完整 SHA256，覆盖 FileObject 和 ProjectIncentiveAttachment，包括历史附件。任何已登记键都会从未登记文件集合排除，包括上传预留、清理失败和清理墓碑。符号链接、junction/reparse 路径及无法核验的文件会被阻断。

`register-local` 再次验证本地内容，在短事务内核对注册记录并把确认的 LEGACY 位置登记为 LOCAL，同时推进台账指纹。未解析的 LEGACY 文件必须在切换默认后端前处理。单纯切换全局默认存储会改变 LEGACY 的解释，因此需要先完成此阶段。

`run` 按原始相对键复制已登记文件，读取远端完整内容校验大小及 SHA256，然后短事务发布实际存储位置。文件 ID、原始 storage_key 和业务关联保留。每次最多处理100项，可反复运行。显式 LOCAL 文件始终从历史根目录读取，显式 TOS 文件始终从记录的桶、区域及前缀读取。读取失败按该位置报错。

未登记的常见业务文件写入独立私有子前缀。

```text
legacy-unregistered/<相对路径的SHA256>/<内容SHA256><小写扩展名>
```

相同路径及内容在重复盘点间复用目标键。未知类型及程序、日志、数据库、临时运行文件保持 BLOCKED，交由操作员核对。已登记的合法二进制文件可以没有扩展名，仍按注册信息迁移。未登记文件只产生管理员迁移记录，不创建普通业务文件记录或下载授权。

## 重试和冲突

```text
python manage.py migrate_business_files run --actor ACTOR_ID --batch BATCH_UUID --item ITEM_UUID
```

- `FAILED` 项可修复原因后重试。目标已有相同内容时接受完整读回校验，内容不同则保留冲突对象并停止该项发布。
- `COPYING` 使用15分钟租约。进程中断后可在租约过期时恢复。旧执行者失去租约后无法发布。
- `BLOCKED` 表示盘点证据不足或类型、路径不安全。核对并解决原因后新建盘点，保留旧台账作为证据。
- `EXCLUDED` 表示已登记但尚未 READY 的预留对象，需结合原上传或激励同步状态处理。它们不会进入未登记归档。
- `source_changed` 或 `registered_metadata_changed` 要求重新核对源文件与注册信息。迁移不会用新内容覆盖原审批证据。
- `file_storage_profile_changed` 或 `source_profile_changed` 表示配置与批次冻结信息不符。先确认运行环境和目的地。配置版本变化也会导致目标快照不匹配。
- 外部失败只记录安全错误码。命令错误不打印厂商响应、带签名 URL 或凭据。失败项仍按原注册位置读取。
- 权限失败时核对应用身份、临时凭据有效期及已批准目标前缀的权限。签名相关故障还需核对服务器时钟、Endpoint/Region 和有效期。

激励同步在上传前持久化私有附件预留，按原有 job lease 发布。失败或中断后的字节保留在可追踪键上，后续相同内容重试复用该键。最终事务确认前保留既有可见元数据，缓存复用会读取锁内最新位置，避免覆盖迁移结果。

LOCAL 预留和清理失败对象仍属于本地依赖。将历史挂载改为只读或移除前，先处理这些已排除项的恢复与清理需求。已清理的 FileObject 墓碑保留映射，计数时与尚有本地依赖的对象区分。

## 切换与验证

迁移清单完成后，由操作员将共享 JSON 内的写入选择切换为 TOS，按同一冻结版本重新加载全部文件消费进程。继续保留原件和只读历史挂载。检查 TOS 配置版本、目的地指纹及实际后端一致，并核实未解析 LEGACY 计数为0。

```text
python deploy/project-jobs/runtime_checks.py manifest
python deploy/project-jobs/runtime_checks.py check-storage
python deploy/project-jobs/runtime_checks.py check
```

`check-storage` 仅检查文件消费进程的有效存储配置、数据库注册状态、本地读取依赖和临时目录，不要求项目应用凭据。`check` 继续执行原有 IAM、数据库及 Redis 检查。数据库 schema 缺失会导致检查失败，无法伪装成零文件。TOS 模式需要清除 keyed LEGACY 依赖，LOCAL 模式保留既有 LEGACY 兼容性。

最终验收包含授权下载/预览、项目产出后台读取、成本导入原件与提交内容、激励附件敏感权限、故障时位置读取、逐项内容校验及全进程配置一致性。真实验证由根操作员执行。本工具不自动清理本地原件、冲突对象或迁移复制对象。

回退继续使用支持显式位置的代码与全部历史目的地读取权限。新增 TOS 文件仍由记录位置解析。仅在操作员明确批准、确认所有读取依赖已迁走后，另行处理历史挂载。
