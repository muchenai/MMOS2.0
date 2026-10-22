# lark-cli 调用关系及 MMOS 映射

## 证据范围

分析对象：本机 `@larksuite/cli` 1.0.71，原生 Windows amd64 exe。SHA-256：`92adcd4b26271f27699fd593a8bec9e2355308a594ebd2aa4a02e57d3ec8d4e5`。Go构建信息 `vcs.revision=708196040aee2ce527df63619f2090ee320d3a32`、`vcs.modified=false`，与官方v1.0.71 tag一致。

复用本次聊天上轮调查的 [REA证据](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/rea-evidence.json)、[本地隔离探测](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/runtime-probes.json)。REA Evidence ID：`ev_136e21d979e6b792ffadc825f0c2fdb1ba2797f38e78126efb9cee1f8d2396b5`。

REA完成的是目标身份/PE资源检查。原生函数分析缺Ghidra/IDA，Windows PTY捕获不支持；下列调用链来自**构建revision一致的公开源码静态阅读**。没有伪造REA调用图或重新重复失败操作。静态引用不能证明所有分支在本次运行中执行过；没有对官方exe做逐字节可复现构建。

## 1. 启动和装配

```text
npm lark-cli.ps1/cmd
  → scripts/run.js
  → execFileSync(bin/lark-cli.exe, argv)
  → main.main
  → cmd.Execute
      → BootstrapInvocationContext(argv)
      → buildInternal(context, invocation, options)
          → cmdutil.NewDefault
              → workspace选择
              → HttpClient
              → CredentialProvider
              → Config由凭据账号导出
              → LarkClient
          → 注册config/auth/profile/doctor/whoami/api/schema/skills等
          → RegisterServiceCommandsWithContext
          → RegisterShortcutsWithContext
          → strict-mode命令裁剪
          → 插件安装、命令策略裁剪、hooks
      → rootCmd.Execute
      → Shutdown hooks
      → handleRootError / 退出码
```

代码：[main.go](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/main.go)、[Execute](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/cmd/root.go:96)、[buildInternal](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/cmd/build.go:154)、[NewDefault](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/internal/cmdutil/factory_default.go:37)。

MMOS启发：命令装配、凭据、传输、结果输出分离；每次CLI调用创建上下文。部署profile在解析后固定，不让某一条命令暗中切换服务器或身份。

## 2. 三类调用入口

### Shortcut

```text
领域Shortcuts()声明
  → RegisterShortcutsWithContext
  → Shortcut.MountWithContext → mountDeclarative
  → Cobra RunE → runShortcut
      → resolveShortcutIdentity
      → Config
      → checkShortcutScopes
      → newRuntimeContext
      → 枚举/输入/自定义Validate
      → dry-run分支
      → high-risk-write检查--yes
      → s.Execute(runtimeContext)
          → 业务编排（可能多次API）
          → RuntimeContext.DoAPI / CallAPITyped / DoAPIJSONTyped
```

代码：[快捷命令注册](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/shortcuts/register.go:103)、[声明式挂载](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/shortcuts/common/runner.go:846)、[runShortcut](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/shortcuts/common/runner.go:905)。

### Typed service

```text
Registry/API Catalog
  → RegisterServiceCommandsFromCatalog
  → 动态构造service/resource/method及参数flags
  → RunE → serviceMethodRun
      → ResolveAs / CheckStrictMode / CheckIdentity
      → 参数组合校验、Config
      → user scope预检
      → buildServiceRequest
      → dry-run / high-risk确认
      → APIClient.DoAPI 或分页
      → HandleResponse
```

代码：[service命令](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/cmd/service/service.go:365)。MMOS应使用自己已登记的Ninja契约及CLI元数据，不能照抄飞书Catalog内容。

### Raw API

```text
api METHOD PATH
  → apiRun
  → ResolveAs / CheckStrictMode
  → buildAPIRequest
  → dry-run 或 APIClient.DoAPI
  → HandleResponse
```

代码：[apiRun](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/cmd/api/api.go:220)。该入口没有具体高风险命令的同一 `--yes` 门禁，整个命令风险注解为write。它仍需服务端有效token和资源权限。MMOS采用 `call registered-command-id`，让每个调用仍对应固定业务策略。

## 3. 传输和凭据汇合

```mermaid
flowchart TD
  A[Typed service / raw API] --> B[APIClient.DoAPI]
  S[Shortcut RuntimeContext.DoAPI] --> D[APIClient.DoSDKRequest]
  B --> D
  D --> E[resolveAccessToken]
  E --> F[CredentialProvider.ResolveToken]
  F --> G{已选凭据来源}
  G --> H[扩展Provider]
  G --> I[DefaultTokenProvider]
  I --> J[UAT存储与刷新锁 / TAT client_credentials]
  D --> K[按身份限定SupportedAccessTokenTypes]
  K --> L[SDK.Do]
  L --> M[CheckResponse / 分类错误 / 输出]
```

代码：[DoAPI](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/internal/client/client.go:316)、[DoSDKRequest](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/internal/client/client.go:121)、[ResolveToken](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/internal/credential/credential_provider.go:304)。

流式接口另走 DoStream，在自定义HTTP请求中设置Authorization；不能假定所有路径都经SDK.Do。MMOS也应让文件流与JSON传输共享认证和授权，但保留不同返回处理。

## 4. 策略装配中的额外发现

`buildInternal → applyUserPolicyPruning → Resolve → Engine.NewSet → EvaluateAll → BuildDeniedByPath → Apply`。

- 插件Restrict优先于本地YAML；有插件规则时不读取YAML。
- 多规则为OR；同规则deny优先，但不否决别的规则allow。
- **YAML-only策略加载/验证错误，在buildInternal调用方是告警后继续（fail-open）**；有插件策略时相应失败会安装拒绝guard。这是本轮追查装配关系时补充确认的细节。
- risk注解非法与规则文件非法是不同问题：前者在有效策略求值中会拒绝，后者可能导致根本不应用用户YAML策略。不能把两者概括成“所有策略错误一律拒绝”。

代码：[策略入口](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/cmd/platform_bootstrap.go:38)、[装配调用方](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/cmd/build.go)、[规则求值](D:/tmp/25期coding测评/AWYTNG/output/lark-cli-permissions/upstream-v1.0.71/internal/cmdpolicy/engine.go)。

MMOS强制权限在服务端：操作未登记、策略无效或身份上下文缺失应拒绝。客户端个人配置可以改善体验，但不成为企业权限边界。

## 5. 端到端映射示例

### lark-cli样式：一个快捷操作

`drive +delete → runShortcut → RequireConfirmation(exit10) → s.Execute → APIClient → 凭据 → 飞书API`。

本地已有假配置探测证据支持无--yes返回10；未实际删除远端资源。

### MMOS：查询项目

```text
mmos-cli project get --id 123
  → 本地manifest解析project.get
  → POST assistant/commands/project.get/invoke
  → CliBearer + IAM动态身份有效性
  → grant包含project:read
  → assistant.services固定registry
  → annotation.services公开CLI适配
  → project_detail(actor, 123)
  → project_for_actor / 当前对象范围
  → 原Project DTO + effective_actions
```

### MMOS：提交报价

```text
mmos-cli quotation submit --id 456 --data @submit.json
  → quotation.submit注册项与独立submit scope
  → QuotationSubmit校验version/idempotency_key
  → annotation.services.quotation_submit
  → 原业务锁、权限、版本与幂等
  → 原审批任务和业务审计
  → CLI执行结果引用与request ID
```

### MMOS：审批/冲销等敏感动作

`operation plan → ERP Session确认 → operation execute → 再鉴权及版本核对 → 领域公开服务 → 原审批/财务状态机`。

人工确认是一层委托执行约束，业务审批是否允许仍由现有领域服务判断。

以上MMOS链路是建议设计；现有Assistant尚未实现这些路由。
