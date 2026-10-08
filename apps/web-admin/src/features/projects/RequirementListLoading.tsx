import { Button, Input, Select, Skeleton, Table } from "antd";
import { EntityListPage, FilterPanel } from "@mmos/ui";

const columns = ["需求 ID", "需求名称", "客户编号", "业务类型", "密级标记", "状态"];
const placeholders = Array.from({ length: 6 }, (_, id) => ({ id }));

export function RequirementTableLoading({ readOnly = false }: { readOnly?: boolean }) {
  return (
    <div role="status" aria-label="正在加载需求列表" aria-busy="true" style={{ minHeight: 360 }}>
      <Table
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

export function RequirementsListLoading({ readOnly = true }: { readOnly?: boolean }) {
  return (
    <EntityListPage title="需求列表" actions={!readOnly && <Button type="primary" disabled>创建需求</Button>}>
      <FilterPanel>
        {!readOnly && <Select disabled value="ALL" style={{ minWidth: 160 }} options={[{ value: "ALL", label: "全部状态" }]} />}
        <Input.Search disabled placeholder="搜索需求名称或需求 ID" />
        <Button disabled>刷新列表</Button>
      </FilterPanel>
      <RequirementTableLoading readOnly={readOnly} />
    </EntityListPage>
  );
}
