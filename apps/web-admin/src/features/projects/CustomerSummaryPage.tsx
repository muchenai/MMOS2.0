import { useCallback, useState } from "react";
import { Button, Descriptions, Input, Modal, Pagination, Table } from "antd";
import { EntityListPage } from "@mmos/ui";
import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

type Summary = Schema["CustomerSummaryOut"];

export function CustomerSummaryPage() {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/customers/summary-fields", {
    params: { query: { search, offset: (page - 1) * 20, limit: 20 } }, signal,
  })), [page, search]), { refreshOnPermissionsChanged: true });
  const selected = state.data?.items.find(row => row.customer_id === selectedId);
  return <EntityListPage title="客户台账" description="客户资料只读。">
    <Input.Search placeholder="搜索客户编号、名称或全名" onSearch={value => { setSelectedId(undefined); setSearch(value); setPage(1); }} style={{ maxWidth: 360, marginBottom: 16 }} />
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Table<Summary> rowKey="customer_id" dataSource={state.data.items} pagination={false} columns={[
        { title: "客户编号", dataIndex: "customer_code" }, { title: "客户名称", dataIndex: "customer_name" },
        { title: "客户全名", dataIndex: "customer_full_name", render: value => value || "—" },
        { title: "操作", render: (_, row) => <Button type="link" onClick={() => setSelectedId(row.customer_id)}>详情</Button> },
      ]} />
      <Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => { setSelectedId(undefined); setPage(value); }} />
    </>}
    <Modal title="客户详情" open={!!selected} footer={null} onCancel={() => setSelectedId(undefined)} destroyOnHidden>
      {selected && <Descriptions column={1} items={[
        { key: "code", label: "客户编号", children: selected.customer_code },
        { key: "name", label: "客户名称", children: selected.customer_name },
        { key: "full", label: "客户全名", children: selected.customer_full_name || "—" },
      ]} />}
    </Modal>
  </EntityListPage>;
}
