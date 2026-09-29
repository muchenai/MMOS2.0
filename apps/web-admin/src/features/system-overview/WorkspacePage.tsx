import { useState } from "react";
import { Input, Table } from "antd";
import { EntityListPage, FilterPanel, ValueTag } from "@enterprise-erp/ui";

const modules = [
  {
    key: "hr",
    name: "人事管理",
    description: "员工档案、入转调离及历史变更",
    status: "待业务开发",
  },
  {
    key: "annotation",
    name: "标注项目",
    description: "批次、分配、产量、工时、质检与交付",
    status: "待业务开发",
  },
  {
    key: "payroll",
    name: "薪资核算",
    description: "采集、试算、复核、锁定与历史",
    status: "待业务开发",
  },
  {
    key: "approval",
    name: "轻量审批",
    description: "固定流程与审批记录",
    status: "待业务开发",
  },
];

export function WorkspacePage() {
  const [query, setQuery] = useState("");
  return (
    <EntityListPage
      title="工作台"
      description="业务模块建设进度；本页不展示模拟经营数据。"
      filters={
        <FilterPanel onClear={() => setQuery("")}>
          <Input.Search
            aria-label="筛选模块"
            placeholder="查找业务模块"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            allowClear
          />
        </FilterPanel>
      }
    >
      <Table
        rowKey="key"
        pagination={false}
        scroll={{ x: 620 }}
        dataSource={modules.filter((item) =>
          `${item.name}${item.description}`.includes(query.trim()),
        )}
        columns={[
          { title: "模块", dataIndex: "name", width: 160 },
          { title: "职责", dataIndex: "description" },
          {
            title: "建设状态",
            dataIndex: "status",
            width: 150,
            render: (value: string) => <ValueTag label={value} />,
          },
        ]}
      />
    </EntityListPage>
  );
}
