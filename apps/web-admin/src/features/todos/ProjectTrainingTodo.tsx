import { Alert, Button, Space, Table, Tag, Typography } from "antd";
import { ReviewWorkspace } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { useState } from "react";
import { ProjectTrainingAssessmentDialog } from "../hr/ProjectTrainingPanel";
import { refreshTodos } from "./api";

export function ProjectTrainingTodo({
  task,
  navigate,
  reload,
}: {
  task: Schema["ProjectTrainingTodoDetail"];
  navigate: (path: string) => void;
  reload: () => void;
}) {
  const training = task.training;
  const [candidateId, setCandidateId] = useState<number>();
  return (
    <ReviewWorkspace
      title={`${training.project_name} · 项目培训评定`}
      description={`评定截止 ${training.deadline_on} 18:00`}
      status={<Tag>{task.status === "PENDING" ? "待评定" : "已完成"}</Tag>}
      metadata={[{ key: "remaining", label: "剩余人数", value: training.remaining_count }]}
      back={{ label: "返回待办中心", onClick: () => navigate("/todos") }}
      history={null}
      actions={<Button onClick={reload}>刷新剩余人员</Button>}
      decision={<Typography.Text>从人员详情完成通过或淘汰评定。</Typography.Text>}
    >
      <Space orientation="vertical" style={{ width: "100%" }}>
        {training.overdue && <Alert type="warning" title="已逾期，仍可按原规则补评" />}
        <Typography.Text>
          评定截止 {training.deadline_on} 18:00，剩余 {training.remaining_count} 人
        </Typography.Text>
        <Table
          rowKey="candidate_id"
          dataSource={training.items}
          pagination={false}
          columns={[
            { title: "姓名", dataIndex: "name" },
            { title: "锁定工作日天数", dataIndex: "locked_days" },
            {
              title: "操作",
              key: "action",
              render: (_, row) => (
                <Button type="link" onClick={() => setCandidateId(row.candidate_id)}>
                  评定
                </Button>
              ),
            },
          ]}
        />
      </Space>
      {candidateId !== undefined && (
        <ProjectTrainingAssessmentDialog
          candidateId={candidateId}
          close={() => setCandidateId(undefined)}
          saved={() => {
            setCandidateId(undefined);
            refreshTodos();
            reload();
          }}
        />
      )}
    </ReviewWorkspace>
  );
}
