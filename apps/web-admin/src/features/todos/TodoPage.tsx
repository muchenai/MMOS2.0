import { useCallback } from "react";
import { Button, Modal, Space, Table, Tag } from "antd";
import { EntityListPage } from "@enterprise-erp/ui";
import { ResourceState, useMutation, useResource } from "../../shared/resource";
import {
  applicationApi,
  type Application,
  type ApplicationStatus,
} from "../applications/api";

const statusLabels: Record<ApplicationStatus, string> = {
  EDITING: "编辑中",
  SUBMITTED: "待审核",
  RETURNED: "已退回",
  APPROVED: "已通过",
  WITHDRAWN: "已撤回",
  CREATED: "已创建项目",
};

function projectName(application: Application) {
  const value = application.snapshot.project_name ?? application.snapshot.name;
  return typeof value === "string" || typeof value === "number"
    ? String(value)
    : "立项申请";
}

export function TodoPage({
  manageAll,
  navigate,
}: {
  manageAll: boolean;
  navigate: (path: string) => void;
}) {
  const loader = useCallback(
    async (signal: AbortSignal) => {
      if (manageAll) {
        return applicationApi.list(
          { status: "SUBMITTED", search: "", offset: 0, limit: 50 },
          signal,
        );
      }
      const [drafts, returned] = await Promise.all([
        applicationApi.list(
          { status: "EDITING", search: "", offset: 0, limit: 50 },
          signal,
        ),
        applicationApi.list(
          { status: "RETURNED", search: "", offset: 0, limit: 50 },
          signal,
        ),
      ]);
      return {
        count: drafts.count + returned.count,
        items: [...drafts.items, ...returned.items].sort((left, right) =>
          right.updated_at.localeCompare(left.updated_at),
        ),
      };
    },
    [manageAll],
  );
  const state = useResource(loader);
  const mutation = useMutation();
  const approve = (application: Application) => {
    Modal.confirm({
      title: "确认通过立项申请？",
      content: "通过后将按当前申请创建项目，并进入试标。",
      okText: "确认通过",
      cancelText: "取消",
      onOk: () =>
        mutation.run(
          () =>
            applicationApi.review(application.id, {
              version: application.version,
              decision: "APPROVE",
              reason: "",
            }),
          () => state.reload(),
        ),
    });
  };

  return (
    <EntityListPage
      title="待办"
      description={
        manageAll
          ? "需要 PMO 审核的立项申请会出现在这里。退回必须填写原因，请进入申请详情处理。"
          : "这里显示你需要继续填写的草稿，以及被退回后需要修改并重新提交的申请。"
      }
    >
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<Application>
          rowKey="id"
          dataSource={state.data.items}
          locale={{
            emptyText: manageAll
              ? "当前没有待审核的立项申请"
              : "当前没有需要处理的申请",
          }}
          scroll={{ x: 860 }}
          pagination={false}
          columns={[
            {
              title: "申请编号",
              dataIndex: "id",
              render: (value: number) => `#${value}`,
            },
            {
              title: "项目名称",
              key: "project_name",
              render: (_, row) => projectName(row),
            },
            { title: "来源需求", dataIndex: "requirement_name" },
            { title: "负责 PM", dataIndex: "responsible_pm_name" },
            {
              title: "状态",
              dataIndex: "status",
              render: (value: ApplicationStatus) => (
                <Tag>{statusLabels[value]}</Tag>
              ),
            },
            {
              title: "处理",
              key: "action",
              render: (_, row) => (
                <Space>
                  {manageAll && row.status === "SUBMITTED" && (
                    <Button type="primary" size="small" onClick={() => approve(row)}>
                      直接通过
                    </Button>
                  )}
                  <Button
                    type={manageAll ? "link" : "primary"}
                    size="small"
                    onClick={() => navigate(`/applications/${row.id}`)}
                  >
                    {manageAll
                      ? "查看详情"
                      : row.status === "RETURNED"
                        ? "修改并重新提交"
                        : "继续填写"}
                  </Button>
                </Space>
              ),
            },
          ]}
        />
      )}
    </EntityListPage>
  );
}
