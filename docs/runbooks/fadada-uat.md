# 法大大 FASC 5.1 UAT 联调

本运行手册对应 `fadada` 分支中的真实 Provider。它只适用于法大大 UAT，不包含生产密钥。

## 前置条件

在 [法大大 UAT 工作台](https://uat-cloud.fadada.com/work) 完成个人和测试企业认证，创建 FASC API 2 应用并提交上线审核。应用状态必须为“已上线”，然后从应用详情取得：

- `AppId`
- `AppSecret`
- `openCorpId`

创建并发布签署模板。模板必须包含已经固定的文档、企业方和员工方参与方，以及参与方与填充/签署控件的关系。模板发布后记录 `signTemplateId`、每个参与方的 `actorId`、每个文档的 `docId`、每个控件的 `fieldId`。

企业方的 `actorOpenId` 使用法大大 `openCorpId`。员工方第一轮可以使用一个 UAT 测试账号的 `accountName`，或使用法大大个人 `openUserId`。飞书 `open_id` 不能直接填入法大大参与方字段。

## 私有运行时配置

将以下值写入局域网部署机的私有 `.env`，不要写入 Git，也不要把 `AppSecret` 发到聊天中：

```dotenv
FADADA_ONBOARDING_PROVIDER_FACTORY=modules.integration.adapters.fadada_provider.FadadaOnboardingProvider
FADADA_SERVICE_URL=https://uat-api.fadada.com/api/v5
FADADA_APP_ID=replace-with-uat-app-id
FADADA_APP_SECRET=replace-with-uat-app-secret
FADADA_OPEN_CORP_ID=replace-with-uat-open-corp-id
FADADA_OWNER_OPEN_ID=
FADADA_SIGN_TEMPLATE_ID=replace-with-template-id
FADADA_ONBOARDING_TEMPLATE_PAYLOADS={"劳动合同":{"signTemplateId":"replace-fulltime-template-id","actors":[...]},"实习生协议":{"signTemplateId":"replace-student-intern-template-id","actors":[...]},"兼职劳务合同":{"signTemplateId":"replace-former-intern-template-id","actors":[...]}}
FADADA_RESULT_CONTRACT_NUMBER_PATH=
FADADA_REQUEST_TIMEOUT_SECONDS=15
FADADA_DOWNLOAD_MAX_BYTES=52428800
FADADA_ONBOARDING_TEMPLATE_PAYLOAD={"initiator":{"idType":"corp","openId":"{{config.openCorpId}}"},"signTaskSubject":"MMOS入职合同-{{person.name}}","actors":[{"actor":{"actorId":"用人单位","actorName":"测试企业","actorType":"corp","actorOpenId":"{{config.openCorpId}}","permissions":["sign"]},"signFields":[{"fieldDocId":"replace-doc-id","fieldId":"replace-company-seal-field-id"}]},{"actor":{"actorId":"劳动者","actorName":"{{person.name}}","actorType":"person","accountName":"{{person.phone}}","permissions":["fill","sign"]},"fillFields":[{"fieldDocId":"replace-doc-id","fieldId":"replace-name-field-id","fieldValue":"{{person.name}}"}],"signFields":[{"fieldDocId":"replace-doc-id","fieldId":"replace-employee-sign-field-id"}]}]}
```

`FADADA_ONBOARDING_TEMPLATE_PAYLOAD` 是法大大 `create-with-template` 的 payload 片段。Provider 会自动补齐或覆盖以下字段：

```json
{
  "initiator": {"idType": "corp", "openId": "FADADA_OPEN_CORP_ID"},
  "autoStart": true,
  "autoFinish": true,
  "autoFillFinalize": true,
  "transReferenceId": "MMOS 合同 reference"
}
```

`transReferenceId` 由 MMOS 每次发起时生成，不能固定写在环境变量里。`FADADA_RESULT_CONTRACT_NUMBER_PATH` 默认留空；法大大任务详情没有统一的合同编号字段，只有在公司确认某个返回字段就是合同编号后才填写，例如 `businessCode`。

模板查询必须显式带 `ownerId`（`{"idType":"corp","openId":"<openCorpId>"}`）。不传时 `/sign-template/get-list` 返回 `totalCount=0`、`/sign-template/get-detail` 返回 `211403 签署模板不存在`——即使模板已发布且状态为 `valid`。这不是模板缺失，也不是数据不同步，不需要开工单。`check_fadada_chain --template-id <id>` 已内置该过滤。员工参与方的 `accountName` 取入职材料里的 `phone`，材料未填手机号时合同会停在 waiting。

## 局域网启动与检查

API、Celery Worker 和 Celery Beat 必须使用同一份私有配置。部署前先检查配置是否被 Compose 注入，输出时不要打印 `AppSecret`：

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml config
docker compose --env-file .env -f deploy/compose/compose.yaml up -d --build erp-server celery-worker celery-beat
```

开启 Provider 后，Beat 每 5 分钟执行一次直接合同跟进任务。正常路径是：

```text
MMOS 入职办理
→ /sign-task/create-with-template
→ 法大大 UAT 完成填写和签署
→ /sign-task/get-detail 查询 task_finished
→ /sign-task/owner/get-download-url
→ 下载并校验 PDF
→ Django default_storage 归档
→ EmploymentContract 和 Person 写回
```

第一轮使用专门的 UAT 入职记录。

## 签署事件回调（可选加速）

轮询是兜底路径，回调只是把“签完了”这件事提前告诉系统：

```text
POST /api/v1/integrations/fadada/sign-task-events
```

- 保存通知地址时，法大大发送带签名的 `notifyUrlVerify` 表单。验签通过且 `bizContent` 中的 `code` 为字符串 `10000`、不含任务号时，返回 HTTP 200 和 `success`，不查合同、不投递任务。
- 正式应用配置 `FADADA_APP_ID` 和 `FADADA_APP_SECRET` 后，校验请求和业务通知都需要 FASC v5.1 签名。业务通知从已验签的 `bizContent` 对象读取任务号。
- 命中合同后发布一次 `followup_only` 跟进任务，由 worker 重新调用 `/sign-task/get-detail` 拿权威状态；**回调本身从不写合同状态**，伪造或重放最多造成一次多余的查询。
- 配置 `FADADA_CALLBACK_TOKEN` 后，包括地址校验在内的请求还必须带 `X-FADADA-Callback-Token` 或表单字段 `token`。仅旧式业务通知在未配置应用密钥且未提供 FASC 头时可单独使用令牌。
- 成功响应为 `{"code":"100000","msg":"success"}`。验签或令牌不符返回 401，业务内容格式错误或校验包混入任务号返回 400。

需要在公网 HTTPS 暴露该路径时，用反向代理只放行这一个路径，不要顺带暴露 `/api/v1/hr/`。不接回调也可以，Beat 每 300 秒扫一次在途任务。

## 终止后的重新发起

法大大任务被拒签、撤回或过期后，合同进入 `needs_review` 且入职单标记 `direct_contract_status=failed`（同时生成异常待办、发飞书通知）。重新发起需要显式动作：

```text
POST /api/v1/hr/onboarding-contract-samples/{onboarding_id}/relaunch
{"reason": "员工拒签，已电话确认后重发"}
```

- 只有 `provider_terminal=true` 的合同可以被重发；在途或未知状态必须先走 `verify-retry` / `recover-task` 核对，避免同一人开出第二条有效任务。
- 重发把合同置为 `retry_ready`，清空 `task_id` 与本轮结果字段，保留旧任务号在 `terminal_retry` 里供追溯；旧任务之后的回调或轮询结果无法再改写新任务。
- 重复点击幂等：第二次调用直接返回 `true`，不会产生第二个签署任务。
