import { Button, Input, Select, Skeleton, Table } from "antd";
import { CommercialWorkbench } from "@mmos/ui";
import { requirementSections } from "./requirementSections";
import type { RequirementQuery } from "./api";

const columns = ["需求 ID", "需求名称", "客户", "业务类型", "密级标记", "状态", "需求截止时间"];
const placeholders = Array.from({ length: 6 }, (_, id) => ({ id }));

export function RequirementTableLoading({ readOnly = false }: { readOnly?: boolean }) {
  return (
    <div role="status" aria-label="正在加载需求列表" aria-busy="true" style={{ minHeight: 360 }}>
      <Table
        sticky
        rowKey="id"
        scroll={{ x: 600 }}
        pagination={false}
        dataSource={placeholders}
        columns={[...columns, ...(readOnly ? ["操作"] : [])].map((title) => ({
          title,
          key: title,
          render: () => <Skeleton.Input active size="small" style={{ width: title === "需求名称" ? 160 : 80, maxWidth: "100%" }} />,
        }))}
      />
    </div>
  );
}

export function RequirementsListLoading({ readOnly = true, fixedStatus }: { readOnly?: boolean; fixedStatus?: RequirementQuery["status"] }) {
  return (
    <CommercialWorkbench pinStatusTabs title="需求列表" description="查看可申请需求、承接申请进度与下架记录。" stats={[]}
      actions={!readOnly && <Button type="primary" disabled>创建需求</Button>}
      toolbar={<>
        <Select disabled aria-label="客户" placeholder="全部客户" style={{ width: 240, maxWidth: "100%" }} />
        {!readOnly && !fixedStatus && <Select disabled value="ALL" style={{ minWidth: 160 }} options={[{ value: "ALL", label: "全部状态" }]} />}
        <Input.Search disabled placeholder="需求名称或需求 ID" />

      </>}
      tabs={{ activeKey: requirementSections.find(section => section.status === fixedStatus)?.path ?? "/requirements",
        items: requirementSections.filter(section => section.status !== "OFFLINE" || !readOnly)
          .map(section => ({ key: section.path, label: section.label, disabled: true })) }}>
      <RequirementTableLoading readOnly={readOnly} />
    </CommercialWorkbench>
  );
}
