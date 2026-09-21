# Database Design Status

本目录现有101表设计是范围收敛前的历史草案，包含当前不建设的CRM、合同、开票、应收、回款、完整考勤等内容。

在员工、人事异动、标注项目、薪资和固定审批的字段口径确认前，不得依据这些草案创建Django Model或Migration。当前业务范围以[`docs/domain/scope.md`](../domain/scope.md)为准；后续按已确认实体逐模块重建数据库设计。
