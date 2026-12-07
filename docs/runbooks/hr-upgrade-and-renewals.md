# 人事升级预检与续签接入

本页承接 2.8.1 第 22 项、2.8.0 岗位来源选项及 2.11 的发放和通知。需求原文位于 `C:/Users/Administrator/Desktop/开发文档/`。共享开发记录入口为 `C:/MMOS2.0/docs/project-progress.md`。

## 升级预检

`python manage.py hr_upgrade_precheck` 从当前默认数据库导出一致性快照。源库连接使用当前环境的 `.env`。在 Docker 内执行 PostgreSQL 工具时可指定 `--pg-container`，该容器应对应当前源库，工具连接容器内 5432 端口。

```powershell
python manage.py hr_upgrade_precheck --output C:/MMOS-private/hr-upgrade-20261128 --pg-container mmos12-local-postgres-1 --code-version '<完整提交号及未提交快照标识>' --confirmed-scope '本次已确认升级范围' --stop-after capture
python manage.py hr_upgrade_precheck --resume C:/MMOS-private/hr-upgrade-20261128 --pg-container mmos12-local-postgres-1 --code-version '<同一版本标识>' --confirmed-scope '同一升级范围' --stop-after restore
python manage.py hr_upgrade_precheck --resume C:/MMOS-private/hr-upgrade-20261128 --pg-container mmos12-local-postgres-1 --code-version '<同一版本标识>' --confirmed-scope '同一升级范围'
```

输出目录须为新目录。Windows 设置当前用户及 SYSTEM 的私有 ACL，其他系统使用 0700。数据库备份含敏感业务资料，应保留在受控目录。核对报告使用 HMAC 行摘要，保留人数、身份、状态、任职、合同、项目、产出、应发和权限的变化计数。来源与映射版本另行保存。HMAC 密钥随受控清单保存，仅比较报告可供常规审阅。

命令建立有运行标记的独立 `mmos_upgrade_<运行编号>` 数据库。迁移进程的默认连接指向该库，兼容历史迁移中省略数据库别名的写法。迁移进程关闭业务发送、回写和自动办理，并隔离 Broker。原始数据库保持原版本。

`manifest.json` 保留快照哈希、代码版本、确认范围、阶段及恢复记录。`before.json`、`after.json` 和 `comparison.json` 保存差异。新增权限或其他数据迁移也会出现在差异中，需要结合具体迁移解释后确认。历史缺项进入核对清单，日期缺失继续保留空值。命令完成后保留独立数据库及备份，供复核和回退方案核验。

实际升级应在审核差异后通过原发布流程执行。回退先停用新增扫描、发放和通知任务，保留续签决定、签署任务、通知及文件归档记录，再按备份和新增事实确定数据恢复范围。已确认的真实签署事实须一并保留。

## 岗位配置

关键岗位类型和奖金级别沿用本公司已有岗位来源值及 `HR_POSITION_SOURCE_OPTIONS` 中已核实的来源选项。配置对象包含 `key_position_type` 和 `bonus_level` 两个字符串数组。来源清单缺失时页面仍保留已有值，待来源核实后提供新增选项。岗位修改记录版本和审计，员工当前任职继续由任职办理服务维护。

## 续签配置

- `HR_CONTRACT_RENEWALS_ENABLED` 启用识别和维护调度。发放、通知分别使用 `HR_RENEWAL_ISSUANCE_ENABLED` 和 `FEISHU_RENEWAL_NOTIFICATIONS_ENABLED`。
- `FADADA_RENEWAL_COMPANY_ID` 绑定 MMOS 内重庆沐晨公司，飞书人员档案快照通过人员编号、来源记录、成功读取时间和映射摘要核验。
- `HR_RENEWAL_SALARY_UNIT` 经来源核实后填写 `元/天`。员工确认时读取“薪资”，校验页面或卡片展示的标准摘要，并保存本轮金额、单位和来源版本。
- `FADADA_RENEWAL_TEMPLATE_PAYLOADS` 以 `实习生协议`、`兼职劳务合同` 为键保存现成模板请求。变量支持 `person`、`materials`、`source`、`salary`、`renewal`、`config` 路径，沿已有适配器的 `${路径}` 或 `{{路径}}` 方式解析。未核实的控件 ID、公司与签署人映射、变量派生规则须完成原模板接入。缺失值会暂停发放并记录异常。
- `FADADA_RESULT_CONTRACT_NUMBER_PATH`、`FADADA_RESULT_SIGNING_COMPANY_PATH` 指向已核实的任务结果字段。实际签署单位依据真实返回值展示，合同归属保留本次公司映射。
- 通知使用 HR 应用凭据、允许租户与该应用自己的 `FeishuPersonMapping`。员工卡片回调入口为 `/api/v1/integrations/feishu/renewal/card`，使用 HR 事件验签和验证 Token。`MMOS_PUBLIC_BASE_URL` 用于待办跳转。
- 法大大沿既有回调入口处理续签任务，回调触发服务端重读，实际状态取供应商查验结果。

同一续签轮次仅保留一个发放请求。请求超时进入结果待核实，人事可用原任务编号恢复关联，服务端再次核对人员及业务标识。已知配置缺失、读取失败和归档失败可以重试。未知发送结果保持待核实，已知通知失败可通过详情的“重试通知”继续处理。

合同全部签署完成后立即保存真实完成事实，PDF 归档独立续办。人员合同台账可读取续签合同，字段与原件分别校验权限。人事在法大大办理撤销或终止后，MMOS 取得对应真实结果才更新为不续签。迟到结果保留为核对事项。

全职或特殊续签人工办理时，先在人员合同管理登记真实新合同并上传已签 PDF，再在续签详情关联该合同。原合同归属与本次实际签署单位分别展示。

### GRANULAR：实薪和员工收款资料怎么授权

| 经办人需要做什么 | 显式授权 | 实际返回或写入 |
|---|---|---|
| 看他人的实薪 | `hr.view_person_salary` | 查看已有实薪和单位；候选资料须已核实关联到该员工。员工确认本人薪资沿用原流程。 |
| 按签署结果手工登记实薪 | `hr.record_renewal_salary` | 仍需合同查看、办理和原件资格；仅登记者的完成响应、重试和详情均不回显他人金额。沿用合同已有快照不属于手填。 |
| 看员工收款账户摘要 | `hr.view_person_bank_summary` | 原有摘要只显示掩码；账号完整时最多露出末四位。没有资料和没有查看资格分别处理。 |
| 看已有的收款明文或银行卡原件 | `hr.view_person_bank_details` | 获取银行卡附件还须有同一员工的 `hr.view_person_material_attachments`；已建档资料的银行更正原值历史还须有材料审核、更正资格。 |

这些权限均与 `hr.view_people` 对**同一员工**取交集。明细权不自动开通摘要页，登记权不自动开通实薪读取，HR 权限也不开放岗位成本或公司账户台账。飞书人员来源的“晨星计划结算岗位成本”仍按原有岗位成本资格读取，不属于员工实薪。只有旧岗位成本或公司账户查看权的经办人，升级后将看不到相应员工资料。管理员应按实际职责核对原经办人并显式分配范围；迁移不创建或修改角色、绑定和人员授权。

续签 PDF 不能按字段裁剪：预览还须满足原件及其包含的敏感资料资格，下载另需导出权。不能用员工权限打开未建档人员的银行材料；本人提交、按专门更正权办理入职前更正仍走各自流程。已有结构化银行账户的内部同步会写数据，保留既有操作门槛；单授新摘要权不能触发同步。

## 验证范围

本地自动化采用合成身份、可丢弃测试库及模拟外部传输。PostgreSQL 升级演练独立记录实际迁移和中断恢复证据。企业模板、机器人投递、本人飞书卡片和真实签约仍需使用企业配置完成联调。共享记录分别保存开发自测、独立审查、企业联调和发布结果。
