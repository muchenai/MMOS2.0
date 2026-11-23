# 飞书人事审批真实目录、字段与开发约束



更新时间：2026-11-18T11:58:45.930516+08:00。角色：技术负责人。验证方式：HR 应用真实只读接口；本记录是接入设计依据，不是功能验收结论。



## 已核实结果



- 两项新权限在 11:39 复核已生效，应用当前生效权限共 18 项；实例和审批任务查询均已真实成功。

- 已定位并读取七类 ACTIVE 原生审批定义，共 94 个控件节点；包含组、子项和说明文字，不等于 94 项必填输入。

- 12:08 用户打开飞书客户端后，已只读定位“主库个人信息变更申请/提交”：界面内部 definitionId 为 7703454132003802044。八类目录均已定位，但只有七类完成机器人字段读取。
- 最后一类仍缺正式 Approval Code。用界面数字 ID 进行一次只读查验，GET 定义接口返回 HTTP 400 / 1390002（approval code not found），不能把内部数字 ID 填入代码配置冒充 Approval Code。此结果不构成新的权限缺失证据。

- 查找仅保留定义名称、编号及字段元数据，没有保存员工填写的内容、审批意见或凭证。未发起或处理真实审批。



| 截图对应分类 | Approval Code | 节点数 | 关键结构 / 风险 |

| --- | --- | --- | --- |

| 外出申请-橙晨科技 | 621A5787-C678-4F7C-8F1E-419AC0CA2C26 | 8 | outGroup；按飞书类型选项和单位规则提交；旧模板仅保留历史只读 |

| 主库个人信息变更申请/提交 | 界面已定位；正式 Code 待取得 | — | 已确认五类变更及人事复核；完整字段仍待机器人读取 |

| 出差申请 | 983AE0B1-8BD9-47D8-85CA-C9CE7C8CA119 | 11 | fieldList 行程；六项国家/省/市外部选项待核对 |

| 薪资变动审批 | 0E7CBCF2-DDE3-4E99-BF95-0349160D0920 | 16 | 3 项多维表格引用；工资及附件独立权限；人员控件允许多选 |

| 岗位变动申请 | BAAD6E8C-6B51-4F1A-A32D-A91499D2AC4F | 27 | 7 项多维表格引用；5 个业务分支，不能只按调岗处理 |

| 转正申请 | 0A06E29E-2F0D-4BB0-9C5C-95308D9AAF32 | 20 | 5 项多维表格引用；包含薪资字段 |

| 居家办公申请 | DB1DF768-960A-4931-8AD7-9B33C330B5CC | 9 | outGroup；历史名称为“出差/居家办公申请”，当前含居家和因公外出选项 |

| 离职申请 | 852C591F-D3AB-44A3-B5ED-411136B5E9C7 | 3 | 3 项普通控件；最后工作日与离职生效日分开 |



## 对设计的具体修正



1. 注册表以租户、应用和 Approval Code 标识审批来源，名称只用于显示。保留历史名称；已发现同编号历史名称与当前名称不同，不用名称创建重复类型。

2. 出差申请的实际定义是 textarea + fieldList，行程内含 dateInterval、预定项目、国家/省/市和单程/往返，未出现 tripGroup。不能仅根据“出差”二字认定接口不支持；当前风险是六个选项配置含 externalData，必须取得受支持的选项来源与值，不能自行编造地区选项。

3. 外出与居家均使用 outGroup，组中的类型、单位和时长不是任意普通单选。现有外出“因公外出”按小时；居家定义也含“因公外出”选项。按定义编号区分页面与来源，是否限制居家页面只允许居家类型需业务确认，不能静默删掉真实选项。

4. 薪资变动读取到变动前/后的基础薪资、管理补贴、能力补贴六项 CNY 金额，以及生效日期、调薪说明和依据附件。工作号 contact 的 multi=true；多人是否共用一套金额、如何拆人和应用，必须确认，不能自动把同一工资写给所有人。

5. 转正、岗位变动、薪资变动都有多维表格引用元数据。官方创建接口不支持 mutableGroup，展开成普通子项不证明能原样发起。先验证受支持方案，再启用相应提交按钮。说明 text 作为展示元数据处理，不能当可写入控件提交。

6. 现有 approval_client.py 显式使用 nested_mutable_group=false，读取与创建的控件约束不同。父组白名单的静态疑点仅在嵌套返回路径上成立；本轮未通过真实实例复现，不能据定义元数据直接宣布当前正常读取存在丢字段缺陷。

7. 查询接口的 user_id 字段与 open_id 不能混用。本轮按 open_id 复用列表返回 user_id 得到 99992351，改为明确 user_id 类型后成功；接入须显式标注 ID 类型，不能因请求参数选择 open_id 就假定所有响应字段已转换。



## 下一轮建议范围



| 小任务 | 作用与边界 | 验收证据 |

| --- | --- | --- |

| A0b 目录与字段登记 | 登记七类真实编号、结构哈希、静态选项、待确认项，最后一类已定位页面，但正式 Code/字段未取得，保持未接入状态 | 逐类与真实定义核对，不用模拟字段填空；定义变更提示重新核验 |

| A1a 分类和只读入口 | 八类菜单按权限显示，七类接到真实来源，详情按人员范围和敏感字段裁剪；保留旧路由历史兼容 | 有记录、空记录、未接入、读取失败四种状态；普通人事/PMO/本人范围与附件验证 |

| A0c 单类发起可行性 | 优先外出申请，验证 outGroup、真实选项、时区、图片文件码和错误语义；受控测试身份与时间范围确认后再真实提交 | 本地请求构造和官方预览仅算可行性；真实测试单与事件回读另记，不把权限生效算功能通过 |



上述可将 A0b 与 A1a 作为相关小批交付；A0c 独立验证外部写入。人员资料、调薪、生效退出不与这批打包。模块、接口、事务/幂等、重试、审计和回退继续遵循主设计；本轮不新建业务模型、不更改审批模板。



## 七类字段清单



required 为定义原值，受显示条件、节点权限和组语义约束，不代表所有用户此刻都必须填写。完整选项与条件见 JSON 证据；表中不含真实员工值。



### 外出申请



定义：`621A5787-C678-4F7C-8F1E-419AC0CA2C26`；当前状态：ACTIVE。旧定义 `F6171FB8-444A-48F9-9064-691D17B25975` 仅用于历史只读。



| 字段 ID | 飞书名称 | 类型 | required 原值 | 结构路径 |

| --- | --- | --- | --- | --- |

| widgetOutGroup | 外出控件组 | outGroup | False | form/0 |

| widgetOutGroupType | 外出类型 | radioV2 | True | form/0/value/0 |

| widgetOutGroupUnit | 外出单位 | radioV2 | True | form/0/value/1 |

| widgetOutGroupStartTime | 开始时间 | date | True | form/0/value/2 |

| widgetOutGroupEndTime | 结束时间 | date | True | form/0/value/3 |

| widgetOutGroupInterval | 时长 | radioV2 | True | form/0/value/4 |

| widgetOutGroupReason | 外出事由 | textarea | True | form/0/value/5 |

| widgetOutGroupImage | 外出拍照 | image | False | form/0/value/6 |



### 出差申请



定义：`983AE0B1-8BD9-47D8-85CA-C9CE7C8CA119`；当前状态：ACTIVE。



| 字段 ID | 飞书名称 | 类型 | required 原值 | 结构路径 |

| --- | --- | --- | --- | --- |

| widget17927620321 | 出差事由 | textarea | True | form/0 |

| widget17927620322 | 出差行程 | fieldList | True | form/1 |

| widget17927620323 | DateInterval | dateInterval | True | form/1/children/0 |

| widget17927620324 | 需要预定的产线 | checkboxV2 | True | form/1/children/1 |

| widget17927620325 | 出发国家 | radioV2 | True | form/1/children/2 |

| widget17927620326 | 出发省份 | checkboxV2 | True | form/1/children/3 |

| widget17927620327 | 出发城市 | checkboxV2 | True | form/1/children/4 |

| widget17927620328 | 目的国家 | radioV2 | True | form/1/children/5 |

| widget17927620329 | 目的省份 | checkboxV2 | True | form/1/children/6 |

| widget179276203210 | 目的城市 | checkboxV2 | True | form/1/children/7 |

| widget179276203211 | 单程/往返 | radioV2 | True | form/1/children/8 |



### 薪资变动审批



定义：`0E7CBCF2-DDE3-4E99-BF95-0349160D0920`；当前状态：ACTIVE。



| 字段 ID | 飞书名称 | 类型 | required 原值 | 结构路径 |

| --- | --- | --- | --- | --- |

| widget17900748195310001 | 工作号 | contact | True | form/0 |

| widget17900748195320001 | 职位 | radioV2 | True | form/1 |

| widget17900748195320002 | 工作地点 | radioV2 | True | form/2 |

| widget17900750428980001 | 变动薪资类型 | radioV2 | True | form/3 |

| widget17901284618470001 | 申请说明 | textarea | True | form/4 |

| widget17930113460110001 | 薪资变动依据 | attachmentV2 | True | form/5 |

| widget17901290579580001 | 说明 1 | text | True | form/6 |

| widget17901284891220001 | 变动前基础薪资（转正后） | amount | True | form/7 |

| widget17901284902180001 | 变动前管理补贴（转正后） | amount | True | form/8 |

| widget17901284918020001 | 变动前能力补贴（转正后） | amount | True | form/9 |

| widget17901290882940001 | 说明 2 | text | True | form/10 |

| widget17901287302480001 | 变动后基础薪资（转正后） | amount | True | form/11 |

| widget17901287309010001 | 变动后管理补贴（转正后） | amount | True | form/12 |

| widget17901287315170001 | 变动后能力补贴（转正后） | amount | True | form/13 |

| widget17901289707270001 | 薪资变更生效日期 | date | True | form/14 |

| widget17901289312300001 | 人事调薪说明 | textarea | True | form/15 |



### 岗位变动申请



定义：`BAAD6E8C-6B51-4F1A-A32D-A91499D2AC4F`；当前状态：ACTIVE。



| 字段 ID | 飞书名称 | 类型 | required 原值 | 结构路径 |

| --- | --- | --- | --- | --- |

| widget17890225706680001 | -副本-副本 | text | True | form/0 |

| widget17890243254280001 | 工作号 | contact | True | form/1 |

| widget17890243254270001 | 所在部门 | checkboxV2 | True | form/2 |

| widget17890243254310001 | 职位 | radioV2 | True | form/3 |

| widget17891401240660001 | 工作地点 | radioV2 | True | form/4 |

| widget17891184048470001 | 说明 2 | text | True | form/5 |

| widget17890161568090001 | 申请类型 | radioV2 | True | form/6 |

| widget17890163421450001 | 工作地点变更 | radioV2 | True | form/7 |

| widget17917966018810001 | 变更后工作地点 | radioV2 | True | form/8 |

| widget17929861552220001 | 变更职场生效日期 | date | True | form/9 |

| widget17929862694760001 | 当前项目经理 | contact | True | form/10 |

| widget17890226156690001 | 说明 5 | text | True | form/11 |

| widget17919739620450001 | 说明 1 | text | True | form/12 |

| widget17890217505770002 | 职位 | radioV2 | True | form/13 |

| widget17890217505770001 | 部门 | radioV2 | True | form/14 |

| widget17890241150610001 | 申请说明 | textarea | True | form/15 |

| widget17890332190610001 | 定级建议 | radioV2 | True | form/16 |

| widget17890333898540001 | 人事定级建议 | radioV2 | True | form/17 |

| widget17916017630480001 | 评定等级 | radioV2 | True | form/18 |

| widget17890166947110001 | 基础薪资（转正薪资） | number | True | form/19 |

| widget17916018312970001 | 管理定级 | radioV2 | True | form/20 |

| widget17890167053770001 | 管理补贴（转正薪资） | number | True | form/21 |

| widget17916030629550001 | 能力定级 | radioV2 | True | form/22 |

| widget17890167059340001 | 能力补贴（转正薪资） | number | True | form/23 |

| widget17891113699580001 | 变更生效日期 | date | True | form/24 |

| widget17893123532520001 | 薪资变更生效日期 | date | True | form/25 |

| widget17890167905940001 | 人事定薪说明 | textarea | True | form/26 |



### 转正申请



定义：`0A06E29E-2F0D-4BB0-9C5C-95308D9AAF32`；当前状态：ACTIVE。



| 字段 ID | 飞书名称 | 类型 | required 原值 | 结构路径 |

| --- | --- | --- | --- | --- |

| widget17885105883830001 | 申请人 | contact | True | form/0 |

| widget17885105883840001 | 部门 | radioV2 | True | form/1 |

| widget17885105883870001 | 职位 | radioV2 | True | form/2 |

| widget17885105883910001 | 入职时间 | radioV2 | True | form/3 |

| widget17885105883960001 | 预计转正时间 | radioV2 | True | form/4 |

| widget15995581416830001 | 转正日期 | date | True | form/5 |

| widget15995581782610001 | 试用期工作总结 | textarea | True | form/6 |

| widget17889192610250001 | 企业价值观践行表现 | textarea | True | form/7 |

| widget17889195746900001 | 职业规划及工作计划 | input | True | form/8 |

| widget17870300414860001 | 专业技能、知识 | number | True | form/9 |

| widget17870301170620001 | 工作态度及意愿 | number | True | form/10 |

| widget17870301496300001 | 沟通、执行、配合能力 | number | True | form/11 |

| widget17870301494670001 | 工作绩效：工作实际完成情况 | number | True | form/12 |

| widget17870301492930001 | 学习能力 | number | True | form/13 |

| widget17870301491330001 | 总分 | number | True | form/14 |

| widget17870303331010001 | 试用期考核结果 | radioV2 | True | form/15 |

| widget17887470103640001 | 转正类型 | radioV2 | True | form/16 |

| widget17889317952140001 | 基本薪资 | number | True | form/17 |

| widget17889318113230001 | 能力补贴 | number | True | form/18 |

| widget17889318208160001 | 管理补贴 | number | True | form/19 |



### 居家办公申请



定义：`DB1DF768-960A-4931-8AD7-9B33C330B5CC`；当前状态：ACTIVE。



| 字段 ID | 飞书名称 | 类型 | required 原值 | 结构路径 |

| --- | --- | --- | --- | --- |

| widget17936726692320001 | 说明 1 | text | True | form/0 |

| widgetOutGroup | 外出控件组 | outGroup | False | form/1 |

| widgetOutGroupType | 外出类型 | radioV2 | True | form/1/value/0 |

| widgetOutGroupUnit | 外出单位 | radioV2 | True | form/1/value/1 |

| widgetOutGroupStartTime | 开始时间 | date | True | form/1/value/2 |

| widgetOutGroupEndTime | 结束时间 | date | True | form/1/value/3 |

| widgetOutGroupInterval | 时长 | radioV2 | True | form/1/value/4 |

| widgetOutGroupReason | 外出事由 | textarea | True | form/1/value/5 |

| widgetOutGroupImage | 外出拍照 | image | False | form/1/value/6 |



### 离职申请



定义：`852C591F-D3AB-44A3-B5ED-411136B5E9C7`；当前状态：ACTIVE。



| 字段 ID | 飞书名称 | 类型 | required 原值 | 结构路径 |

| --- | --- | --- | --- | --- |

| widget16510500485890001 | 离职原因 | textarea | True | form/0 |

| widget16510500562920001 | 预计最后工作日 | date | True | form/1 |

| widget17889510181050001 | 交接人 | contact | True | form/2 |



## 来源与验证边界



- 需求：桌面开发文档 2.8.0、2.8.1、2.10.0、2.11.0及用户八类审批与 MMOS 发起/办理的新要求；本轮定向重读 2.8.1 资料更正、离职、银行账户及字段权限条目。

- 代码参考：C:/MMOS-HR-PR / codex/hr-changes / d4ffb108f329cc2054c692a62cd300eed0c2c06a；本轮观察到 89 项未提交状态，关键三个适配文件哈希留证。仅定向静态核对，不替代其他角色交付和独立审查。

- 已验证：权限实际生效、实例查询、任务查询、七类定义字段读取。未验证：真实提单/办理、附件上传下载、所有分支和数据范围、每个定义的事件订阅及业务生效；未运行业务回归或远端 CI。

- 查询范围：相关人员/经办者的有界历史查询，并未穷尽全部企业审批；部分分页仍有更多数据。查不到定义不能推出不存在。

- [官方控件提交说明](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/instance/approval-instance-form-control-parameters.md)。

- [查询任务列表](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/task/search.md)、[查询实例列表](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/instance/query.md)。

- [主设计](C:/MMOS2.0/docs/plans/2026-11-18-feishu-hr-approvals-design.md)、[字段与权限证据](C:/MMOS2.0/docs/project-progress-evidence/2026-11-18-feishu-hr-definition-catalog-d4ffb108.json)。


## 12:08 个人信息变更页面核验补充

用户明确允许只读查看飞书客户端，并手动打开对应表单。通过客户端可访问性文字读取标题、页面链接及说明，未通过浏览器读取，也未填写、继续编辑、删除草稿或提交审批。

- 页面标题：主库个人信息变更申请/提交。
- 页面内部编号：definitionId=7703454132003802044。
- 页面说明明确：提交经人事复核后，可变更联系电话、联系地址、紧急联系人、银行卡、毕业院校。
- 可见选择项名称为“变更类型”，标记必填且可多选。未选择内容，因此不把尚未显示的条件字段、附件及校验规则写成已确认。
- 该界面会自动保存填写内容，并提示已有上次编辑记录。只读核验不展开成填写测试，不动用户原有编辑记录。
- 官方查询定义接口需要 Approval Code；本次数字 ID 查验返回 1390002。正式代码可由审批管理后台开发者模式下该流程编辑页的 definitionCode 取得。仅获取标识，不修改或保存审批定义。

开发约束：个人信息变更页面的业务范围按上述五类登记，允许多项选择的真实数据结构仍需定义字段确认。人员身份和账号绑定不能由联系电话变化自动改绑；银行卡按 2.8.1 同卡复用、不同卡新增和附件来源留存规则处理；生效必须有已确认的人事复核及有效审批依据。不得用截图文字代替控件 ID，也不得扩展成任意个人主库字段修改接口。

当前阻塞只影响最后一类完整字段、条件及发起映射的确认。先推进七类真实字段的登记与只读展示，最后一类不伪造控件或模拟业务完成。

依据：[飞书官方 Approval Code 获取方式](https://open.feishu.cn/document/server-docs/approval-v4/approval/overview-of-approval-resources.md)、[查看指定审批定义](https://open.feishu.cn/document/server-docs/approval-v4/approval/get.md)。
