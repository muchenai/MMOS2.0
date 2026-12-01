import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Form, InputNumber, Modal, Space } from "antd";
import type { CandidateDetail } from "./api";
import { hrApi } from "./api";
import { projectTrainingApi } from "./projectTrainingApi";
import { useMutation, useResource } from "../projects/useResource";

export function ProjectTrainingAssessmentDialog({
  candidateId,
  close,
  saved,
}: {
  candidateId: number;
  close: () => void;
  saved: () => void;
}) {
  const candidate = useResource(
    useCallback(
      (signal: AbortSignal) => projectTrainingApi.detail(candidateId, signal),
      [candidateId],
    ),
    { refreshOnPermissionsChanged: true },
  );
  return (
    <Modal
      open
      title={`项目培训评定 · ${candidate.data?.name ?? "正在读取"}`}
      footer={null}
      onCancel={close}
    >
      {candidate.error && <Alert type="error" title={candidate.error.message} />}
      {candidate.data && <ProjectTrainingPanel row={candidate.data} saved={saved} />}
    </Modal>
  );
}

export function ProjectTrainingPanel({
  row,
  saved,
}: {
  row: Pick<CandidateDetail, "id" | "project_training" | "first_day_status" | "onboarding_id"> & {
    onboarding_link_issue?: string | null;
    can_retry_training_link?: boolean;
  };
  saved: () => void;
}) {
  const [eliminating, setEliminating] = useState(false);
  const mutation = useMutation();
  const training = row.project_training;
  if (!training)
    return (
      <Alert
        type="info"
        title={
          row.first_day_status === "岗前培训中放弃" ? "已主动放弃培训" : "等待本人签退及候选人关联"
        }
      />
    );
  const submit = (outcome: "passed" | "eliminated", days?: number) => {
    void mutation.run(
      () =>
        projectTrainingApi.assess(row.id, {
          outcome,
          expected_version: training.version,
          subsidy_days: days === undefined ? undefined : String(days),
        }),
      () => {
        setEliminating(false);
        saved();
      },
    );
  };
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Alert
        type={training.state === "passed" ? "success" : training.overdue ? "warning" : "info"}
        title={
          training.state === "passed"
            ? "培训通过"
            : training.state === "eliminated"
              ? "培训淘汰"
              : training.overdue
                ? "逾期未评定"
                : "项目培训中"
        }
      />
      {training.state === "training" && (
        <Alert
          type="info"
          title="可在培训周期内提前评定"
          description="通过即衔接入职，不必等到周期结束；评定通过或淘汰均为本次培训的最终结果。"
        />
      )}
      <Descriptions
        column={2}
        items={[
          { key: "days", label: "本次培训周期", children: `${training.locked_days} 个工作日` },
          { key: "start", label: "开始日期", children: training.started_on },
          {
            key: "deadline",
            label: "评定截止",
            children: training.deadline_on ? `${training.deadline_on} 18:00` : "公司工作日历待补齐",
          },
          ...(training.subsidy_days !== null
            ? [
                {
                  key: "subsidy",
                  label: "核定补贴",
                  children: `${training.subsidy_days} 天 · ${training.subsidy_amount} 元`,
                },
              ]
            : []),
          {
            key: "writeback",
            label: "候选人库回写",
            children:
              (
                {
                  pending: "待回写",
                  running: "回写中",
                  blocked: "配置待核对",
                  failed: "回写失败",
                  succeeded: "已回写",
                  superseded: "已由后续结论替代",
                } as Record<string, string>
              )[training.writeback_state ?? ""] ?? "待处理",
          },
        ]}
      />
      {training.can_repair_schedule && (
        <Button
          loading={mutation.pending}
          onClick={() => void mutation.run(() => projectTrainingApi.repairCalendar(row.id), saved)}
        >
          日历补齐后重新计算
        </Button>
      )}
      {training.can_retry_writeback && (
        <Button
          loading={mutation.pending}
          onClick={() => void mutation.run(() => projectTrainingApi.retryWriteback(row.id), saved)}
        >
          重试候选人库回写
        </Button>
      )}
      {training.can_assess && (
        <Space>
          <Button type="primary" loading={mutation.pending} onClick={() => submit("passed")}>
            评定通过
          </Button>
          <Button danger disabled={mutation.pending} onClick={() => setEliminating(true)}>
            评定淘汰
          </Button>
        </Space>
      )}
      {row.onboarding_link_issue && (
        <Alert
          type="warning"
          title="通过结果已保存，入职关联待核对"
          action={
            row.can_retry_training_link && (
              <Button
                loading={mutation.pending}
                onClick={() =>
                  void mutation.run(
                    () => hrApi.recordLocalTrainingAction(row.id, { action: "retry_link" }),
                    saved,
                  )
                }
              >
                重试入职关联
              </Button>
            )
          }
        />
      )}
      {row.onboarding_id && (
        <Button href={`/hr/onboarding/${row.onboarding_id}`}>查看入职清单</Button>
      )}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {eliminating && (
        <Modal
          open
          title="项目淘汰补贴核定"
          footer={null}
          onCancel={() => !mutation.pending && setEliminating(false)}
        >
          <Form<{ days: number }>
            layout="vertical"
            onFinish={(values) => submit("eliminated", values.days)}
          >
            <Form.Item
              name="days"
              label="实际培训补贴天数"
              extra={`本次最多 ${training.locked_days} 天，0 天有效。按 80 元/天计算。`}
              rules={[{ required: true, message: "请核定补贴天数" }]}
            >
              <InputNumber
                min={0}
                max={training.locked_days}
                precision={8}
                style={{ width: "100%" }}
              />
            </Form.Item>
            <Button type="primary" danger htmlType="submit" loading={mutation.pending}>
              确认淘汰
            </Button>
          </Form>
        </Modal>
      )}
    </Space>
  );
}
