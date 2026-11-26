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

第一轮使用专门的 UAT 入职记录。局域网轮询不要求公网回调；回调接入需要另行提供公网 HTTPS 地址并验签。
