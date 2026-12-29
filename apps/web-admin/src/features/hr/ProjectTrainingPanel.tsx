import { useCallback, useState } from "react";
import {
  Alert,
  Button,
  Descriptions,
  Modal,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import type { CandidateDetail } from "./api";
import { hrApi } from "./api";
import { projectTrainingApi } from "./projectTrainingApi";
import { useMutation, useResource } from "../projects/useResource";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import { ProjectTrainingConfirmModal, ProjectTrainingEliminateModal } from "./ProjectTrainingModals";
import { businessToday, dayLabel } from "./trainingModalHelpers";

const MAX_RENDERED_DAYS = 31;

type DaySelectValue = "completed" | "upcoming" | "passed" | "eliminated" | "closed";

const DAY_LABELS: Record<DaySelectValue, string> = {
  completed: "已完成",
  upcoming: "未开始",
  passed: "培训通过",
  eliminated: "培训淘汰",
  closed: "已结束",
};

const ASSESS_OPTIONS: { value: "passed" | "eliminated"; label: string }[] = [
  { value: "passed", label: "培训通过" },
  { value: "eliminated", label: "培训淘汰" },
];

function daySelectOptions(value: DaySelectValue | undefined) {
  if (value === "closed" || value === "upcoming" || value === "passed" || value === "eliminated") {
    return [{ value, label: DAY_LABELS[value], disabled: true }];
  }
  return ASSESS_OPTIONS;
}

function DayTag({ value }: { value: DaySelectValue | undefined }) {
  if (value === "passed") return <Tag color="success">培训通过</Tag>;
  if (value === "eliminated") return <Tag color="error">培训淘汰</Tag>;
  return null;
}

export function ProjectTrainingAssessmentDialog({
  candidateId,
  close,
  saved,
  navigate,
}: {
  candidateId: number;
  close: () => void;
  saved: () => void;
  navigate?: (path: string) => void;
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
      {candidate.data && (
        <ProjectTrainingPanel
          row={candidate.data}
          navigate={navigate}
          saved={() => {
            candidate.reload();
            saved();
          }}
        />
      )}
    </Modal>
  );
}

export function ProjectTrainingPanel({
  row,
  saved,
  onOpenCheckouts,
  navigate,
}: {
  row: Pick<CandidateDetail, "id" | "project_training" | "first_day_status" | "onboarding_id"> & {
    configured_training_days?: number | null;
    candidate_status?: string | null;
    writeback_state?: string | null;
    writeback_error?: string | null;
    can_retry_writeback?: boolean;
    onboarding_link_issue?: string | null;
    can_retry_training_link?: boolean;
  };
  saved: () => void;
  onOpenCheckouts?: () => void;
  navigate?: (path: string) => void;
}) {
  const [confirmingDay, setConfirmingDay] = useState<number>();
  const [eliminatingDay, setEliminatingDay] = useState<number>();
  const mutation = useMutation();
  const training = row.project_training;

  if (!training) {
    if (row.first_day_status === "岗前培训中放弃" || row.candidate_status === "pre_abandoned") {
      return (
        <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
          <Alert type="info" title="已主动放弃培训" />
          {row.can_retry_writeback && (
            <Button
              loading={mutation.pending}
              onClick={() => void mutation.run(() => projectTrainingApi.retryWriteback(row.id), saved)}
            >
              重新同步到飞书
            </Button>
          )}
          {mutation.error && <Alert type="error" title={mutation.error.message} />}
        </Space>
      );
    }
    if (row.first_day_status?.startsWith("放弃到岗") || row.candidate_status === "abandoned") {
      return <Alert type="info" title={row.first_day_status || "放弃到岗"} />;
    }
    if (row.candidate_status === "terminated") {
      return <Alert type="warning" title="该候选人本次培训已退出" />;
    }
    const previewCount = Math.min(Math.max(row.configured_training_days ?? 3, 1), MAX_RENDERED_DAYS);
    const previewDays = Array.from({ length: previewCount }, (_, index) => index + 1);
    return (
      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        <Alert
          type="info"
          showIcon
          title="等待本人签退及候选人关联"
          description={`新人扫码签退并匹配本候选人后，将按项目培训周期（当前 ${previewCount} 个工作日）开放逐日评定下拉。若新人已扫码仍显示待签退，请前往「签退记录与核对」手动关联。`}
          action={
            onOpenCheckouts && (
              <Button size="small" type="primary" ghost onClick={onOpenCheckouts}>
                前往核对签退
              </Button>
            )
          }
        />
        <div>
          <Typography.Text strong>逐日培训评定（签退后开放）</Typography.Text>
          <div style={{ marginTop: 8, border: "1px solid #f0f0f0", borderRadius: 8, overflow: "hidden" }}>
            {previewDays.map((day, index) => {
              const label = dayLabel(day);
              return (
                <div
                  key={day}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                    padding: "10px 14px",
                    background: "#fafafa",
                    borderBottom: index < previewDays.length - 1 ? "1px solid #f0f0f0" : undefined,
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <Typography.Text strong>{label}</Typography.Text>
                    <div style={{ color: "rgba(0,0,0,.45)", fontSize: 12, marginTop: 2 }}>
                      签退后按公司工作日历计算
                    </div>
                  </div>
                  <Select
                    size="small"
                    aria-label={`${label}评定`}
                    disabled
                    value="waiting"
                    options={[{ value: "waiting", label: "待签退", disabled: true }]}
                    style={{ width: 156 }}
                  />
                </div>
              );
            })}
          </div>
        </div>
      </Space>
    );
  }

  const submit = (outcome: "passed" | "eliminated", days?: number, assessedDay?: number) => {
    void mutation.run(
      () =>
        projectTrainingApi.assess(row.id, {
          outcome,
          expected_version: training.version,
          subsidy_days: days === undefined ? undefined : String(days),
          ...(assessedDay === undefined ? {} : { day: assessedDay }),
        }),
      () => {
        setConfirmingDay(undefined);
        setEliminatingDay(undefined);
        saved();
      },
    );
  };

  const today = businessToday();
  const dayCount = Math.min(Math.max(training.locked_days, 1), MAX_RENDERED_DAYS);
  const days = Array.from({ length: dayCount }, (_, index) => {
    const day = index + 1;
    const date = training.schedule_dates?.[index] ?? null;
    let value: DaySelectValue | undefined;
    if (training.state !== "training") {
      if (training.assessed_day === day) {
        value = training.state;
      } else if (training.assessed_day && day < training.assessed_day) {
        value = "completed";
      } else {
        value = "closed";
      }
    } else if (date && date > today) {
      value = "upcoming";
    } else if (date && date < today) {
      value = "completed";
    }
    return {
      day,
      label: dayLabel(day),
      date,
      value,
    };
  });

  function onDayChange(day: number, next: DaySelectValue) {
    mutation.reset();
    if (next === "passed") {
      setConfirmingDay(day);
    } else if (next === "eliminated") {
      setEliminatingDay(day);
    }
  }

  return (
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Alert
        type={training.state === "passed" ? "success" : training.overdue ? "warning" : "info"}
        title={
          training.state === "passed"
            ? training.assessed_day
              ? `${dayLabel(training.assessed_day)}评定通过`
              : "培训通过"
            : training.state === "eliminated"
              ? training.assessed_day
                ? `${dayLabel(training.assessed_day)}评定淘汰`
                : "培训淘汰"
              : training.overdue
                ? "逾期未评定"
                : "项目培训中"
        }
      />
      {training.state === "training" && (
        <Alert
          type="info"
          title="可在培训周期内提前评定"
          description="通过即衔接入职，不必等到周期结束；任一天评定通过或淘汰均为本次培训的最终结果。"
        />
      )}
      <Descriptions
        column={2}
        items={[
          { key: "days", label: "本次培训周期", children: `${training.locked_days} 个工作日` },
          { key: "start", label: "培训开始日期", children: training.started_on },
          {
            key: "deadline",
            label: "评定截止",
            children: training.deadline_on ? `${training.deadline_on} 18:00` : "公司工作日历待补齐",
          },
          ...(training.assessed_day
            ? [{ key: "assessed_day", label: "评定节点", children: dayLabel(training.assessed_day) }]
            : []),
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
            label: "飞书同步状态",
            children:
              (
                {
                  pending: "待同步",
                  running: "同步中",
                  blocked: "配置待核对",
                  failed: "同步失败",
                  succeeded: "已同步飞书",
                  superseded: "已由后续结论替代",
                } as Record<string, string>
              )[training.writeback_state ?? ""] ?? "待处理",
          },
        ]}
      />
      <div>
        <Space wrap align="center" size={8}>
          <Typography.Title level={5} style={{ margin: 0 }}>
            逐日培训评定
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            已过日期系统自动判定为“已完成”；任一天选“培训通过”立即进入入职清单，选“培训淘汰”需核定补贴天数（0 至淘汰当天，最多{" "}
            {training.locked_days} 天）。
          </Typography.Text>
        </Space>
        <div
          style={{
            marginTop: 8,
            border: "1px solid #f0f0f0",
            borderRadius: 8,
            overflow: "hidden",
          }}
        >
          {days.map(({ day, label, date, value }, index) => {
            const active = training.state === "training" && value !== "upcoming";
            return (
              <div
                key={day}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  padding: "10px 14px",
                  background: active ? "#fff" : "#fafafa",
                  borderBottom: index < days.length - 1 ? "1px solid #f0f0f0" : undefined,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <Space size={8} align="center">
                    <Typography.Text strong>{label}</Typography.Text>
                    <DayTag value={value} />
                  </Space>
                  <div style={{ color: "rgba(0,0,0,.45)", fontSize: 12, marginTop: 2 }}>
                    {date ?? "日期待核对"}
                  </div>
                </div>
                <Select<DaySelectValue>
                  size="small"
                  aria-label={`${label}评定`}
                  disabled={!training.can_assess || mutation.pending || !active}
                  value={value}
                  placeholder="请选择评定"
                  labelRender={(item) =>
                    typeof item.value === "string" && item.value in DAY_LABELS
                      ? DAY_LABELS[item.value as DaySelectValue]
                      : item.label
                  }
                  onChange={(next) => onDayChange(day, next)}
                  options={daySelectOptions(value)}
                  style={{ width: 156 }}
                />
              </div>
            );
          })}
        </div>
        {training.locked_days > MAX_RENDERED_DAYS && training.can_assess && (
          <Space style={{ marginTop: 8 }}>
            <Button
              type="primary"
              size="small"
              loading={mutation.pending}
              onClick={() => submit("passed")}
            >
              直接评定通过
            </Button>
            <Button
              danger
              size="small"
              disabled={mutation.pending}
              onClick={() => {
                mutation.reset();
                setEliminatingDay(0);
              }}
            >
              直接评定淘汰
            </Button>
          </Space>
        )}
      </div>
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
          重新同步到飞书
        </Button>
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
        <Button {...spaLinkProps(`/hr/onboarding/${row.onboarding_id}`, navigate)}>查看入职清单</Button>
      )}
      {mutation.error && confirmingDay === undefined && eliminatingDay === undefined && (
        <Alert type="error" title={mutation.error.message} />
      )}
      {confirmingDay !== undefined && (
        <ProjectTrainingConfirmModal
          day={confirmingDay}
          pending={mutation.pending}
          error={mutation.error}
          onCancel={() => {
            if (mutation.pending) return;
            mutation.reset();
            setConfirmingDay(undefined);
          }}
          onConfirm={() => submit("passed", undefined, confirmingDay)}
        />
      )}
      {eliminatingDay !== undefined && (
        <ProjectTrainingEliminateModal
          day={eliminatingDay}
          lockedDays={training.locked_days}
          pending={mutation.pending}
          error={mutation.error}
          onCancel={() => {
            if (mutation.pending) return;
            mutation.reset();
            setEliminatingDay(undefined);
          }}
          onConfirm={(days) =>
            submit("eliminated", days, eliminatingDay > 0 ? eliminatingDay : undefined)
          }
        />
      )}
    </Space>
  );
}
