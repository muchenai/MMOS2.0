import { useCallback, useState } from "react";
import { Button, Descriptions, Input, Modal, Pagination, Table, Tabs, Typography } from "antd";
import { FilterPanel, ScrollableListPage } from "@mmos/ui";
import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

import { CustomerContacts, CustomerProjects } from "./CustomerContacts";

import { CustomerCompanies } from "./CustomerCompanies";

type Summary = Schema["CustomerSummaryOut"];

export function CustomerSummaryPage() {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/customers/summary-fields", {
    params: { query: { search, offset: (page - 1) * 20, limit: 20 } }, signal,
  })), [page, search]), { refreshOnPermissionsChanged: true });
  const selected = state.data?.items.find(row => row.customer_id === selectedId);
  return <><ScrollableListPage title="客户台账" showTitle={false} filters={<FilterPanel>
    <Input.Search aria-label="搜索客户" placeholder="搜索客户编号或名称" allowClear onSearch={value => { setSelectedId(undefined); setSearch(value); setPage(1); }} style={{ width: 300 }} />
    <Typography.Text type="secondary">客户资料只读。</Typography.Text>
  </FilterPanel>}
    footer={state.data ? <>
      <Pagination size="small" current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => { setSelectedId(undefined); setPage(value); }} />
      <span className="erp-scroll-list-total">共 {state.data.count} 条</span>
    </> : undefined}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> :
      <Table<Summary> rowKey="customer_id" dataSource={state.data.items} pagination={false} columns={[
        { title: "客户编号", dataIndex: "customer_code" }, { title: "客户名称", dataIndex: "customer_name" },
        { title: "操作", width: 100, render: (_, row) => <Button type="link" onClick={() => setSelectedId(row.customer_id)}>详情</Button> },
      ]} />}
  </ScrollableListPage>
    <Modal title="客户详情" open={!!selected} footer={null} onCancel={() => setSelectedId(undefined)} destroyOnHidden width={1000}>
      {selected && <Tabs destroyOnHidden items={[{ key: "details", label: "客户资料", children: <Descriptions column={1} items={[
        { key: "code", label: "客户编号", children: selected.customer_code },
        { key: "name", label: "客户名称", children: selected.customer_name },
      ]} /> }, { key: "companies", label: "公司主体", children: <CustomerCompanies customerId={selected.customer_id} /> }, { key: "contacts", label: "客户联系人", children: <CustomerContacts customerId={selected.customer_id} customerName={selected.customer_name} /> }, { key: "projects", label: "关联项目", children: <CustomerProjects customerId={selected.customer_id} /> }]} />}
    </Modal>
  </>;
}
