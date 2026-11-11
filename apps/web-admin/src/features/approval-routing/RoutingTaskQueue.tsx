import { useCallback, useState } from "react";
import { Button, Empty, Input, Modal, Select, Space, Table, Tooltip } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { useTodoPageRange, useTodoPagination } from "../todos/useTodoView";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { personName } from "../../shared/presentation/personName";
import { routingApi } from "./api";
import { RoutingAssignment } from "./RoutingAssignment";

type TaskType = "" | "project_initiation_request" | "project_quote" | "quotation_amendment";
const types = { project_initiation_request: "立项审批", project_quote: "首次报价", quotation_amendment: "报价修改" };

export function RoutingTaskQueue() {
  const [search, setSearch] = useState("");
  const [taskType, setTaskType] = useState<TaskType>("");
  const [detailId, setDetailId] = useState<number>();
  const paging = useTodoPagination("management");
  const { offset, pageSize, pagination } = paging;
  const state = useResource(useCallback((signal: AbortSignal) => routingApi.tasks(offset, signal, {
    search, task_type: taskType, limit: pageSize,
  }), [offset, pageSize, search, taskType]), { refreshOnPermissionsChanged: true });
  useTodoPageRange(state.data?.count, paging);
  const detail = state.data?.items.find(row => row.id === detailId);
  return <section aria-label="审批管理">
    <div className="todo-list-toolbar approval-management-toolbar">
      <Space wrap>
        <Input.Search aria-label="搜索审批" placeholder="搜索业务名称或发起人" allowClear onSearch={value => { setSearch(value.trim()); pagination.onChange(1, pageSize); }} />
        <Select aria-label="审批类型" value={taskType} onChange={value => { setTaskType(value); pagination.onChange(1, pageSize); }} options={[
          { value: "", label: "全部审批类型" }, ...Object.entries(types).map(([value, label]) => ({ value, label })),
        ]} />
      </Space>
      <span className="todo-muted">{state.data ? `共 ${state.data.count} 项待审批` : "待审批任务"}</span>
    </div>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table
      className="todo-table" rowKey="id" size="middle" tableLayout="fixed" scroll={{ x: 1000 }}
      dataSource={state.data.items} loading={state.loading} pagination={{ ...pagination, total: state.data.count }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的审批任务" /> }}
      columns={[
        { title: "业务名称", dataIndex: "title", ellipsis: true, render: value => value || "未命名申请" },
        { title: "审批类型", width: 110, render: (_, row) => types[row.object_type] },
        { title: "发起人", width: 120, render: (_, row) => personName(row.initiator_name) },
        { title: <Tooltip title="当前分派名单，实际处理资格仍按最新权限校验">当前审批人</Tooltip>, width: 190, ellipsis: true, render: (_, row) => [...new Set((row.candidates ?? []).map(candidate => candidate.name))].join("、") || "暂无分派人员" },
        { title: "提交时间", width: 165, render: (_, row) => formatDateTime(row.created_at) },
        { title: "操作", width: 175, render: (_, row) => <Space>
          <Button type="link" onClick={() => setDetailId(row.id)}>查看分派</Button>
          <RoutingAssignment compact assignment={row} taskId={row.id} onSaved={state.reload} onDenied={state.deny} />
        </Space> },
      ]}
    />}
    {detail && <Modal title={detail.title || "审批分派详情"} open footer={null} width={800} onCancel={() => setDetailId(undefined)} destroyOnHidden>
      <RoutingAssignment assignment={{ ...detail, can_reassign: false }} taskId={detail.id} onSaved={state.reload} onDenied={state.deny} />
    </Modal>}
  </section>;
}
