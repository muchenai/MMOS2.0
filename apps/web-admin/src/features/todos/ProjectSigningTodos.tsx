import { useCallback, useEffect, useState } from "react";
import { Button, Table, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import { signingApi } from "../projects/signingApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { TODO_CHANGED } from "./api";

export function ProjectSigningTodos({ navigate }: { navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => signingApi.todos((page - 1) * 20, signal), [page]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    window.addEventListener(TODO_CHANGED, state.reload);
    return () => window.removeEventListener(TODO_CHANGED, state.reload);
  }, [state.reload]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <section aria-label="签单待办">
    <Typography.Paragraph type="secondary">由具备权限的 PMO 维护。完成签单后待办自动关闭。</Typography.Paragraph>
    <Table rowKey="id" dataSource={state.data.items} scroll={{ x: 760 }} locale={{ emptyText: "暂无签单待办" }}
      pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
        { title: "项目编号", dataIndex: "project_code" }, { title: "项目", dataIndex: "project_name" },
        { title: "客户", dataIndex: "customer_name" }, { title: "PM", dataIndex: "pm_name" },
        { title: "状态", render: (_, row) => <ValueTag label={{ OPEN: "待签单", DONE: "已完成", CANCELLED: "已取消" }[row.status]} /> },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "操作", render: (_, row) => <Button type="link" onClick={() => navigate(row.target_url)}>{row.status === "OPEN" ? "填写签单" : "查看签单"}</Button> },
      ]} />
  </section>;
}
