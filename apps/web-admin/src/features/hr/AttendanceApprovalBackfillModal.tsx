import { useState } from "react";
import { Alert, App, Button, DatePicker, Modal, Space, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { useMutation } from "../projects/useResource";
import { hrApi } from "./api";
import type { BackfillApprovalType } from "./approvalBackfillProgress";

const APPROVAL_TYPE_LABELS: Record<BackfillApprovalType, string> = {
  LEAVE: "请假申请",
  OVERTIME: "加班申请",
  OUTING_REQUEST: "外出申请",
  BUSINESS_TRIP: "出差申请",
  REMOTE_WORK: "居家办公",
  PERSONAL_INFO_CHANGE: "主库个人信息修改",
  SALARY_ADJUSTMENT: "薪资变动",
  POSITION_TRANSFER: "岗位变动",
  PROBATION_CONVERSION: "转正申请",
  RESIGNATION: "离职申请",
};

const WRITABLE_BACKFILL_TYPES = new Set<BackfillApprovalType>([
  "RESIGNATION",
  "PROBATION_CONVERSION",
  "POSITION_TRANSFER",
  "SALARY_ADJUSTMENT",
  "PERSONAL_INFO_CHANGE",
]);

function defaultRange(initialFrom?: string | null, initialThrough?: string | null): [Dayjs, Dayjs] {
  if (initialFrom && initialThrough) {
    const start = dayjs(initialFrom);
    const end = dayjs(initialThrough);
    if (start.isValid() && end.isValid() && !start.isAfter(end)) {
      return [start, end];
    }
  }
  const today = dayjs();
  return [today.startOf("month"), today];
}

export function AttendanceApprovalBackfillModal({
  open,
  approvalType,
  initialFrom,
  initialThrough,
  onClose,
  onQueued,
  onDeny,
}: {
  open: boolean;
  approvalType?: BackfillApprovalType;
  initialFrom?: string | null;
  initialThrough?: string | null;
  onClose: () => void;
  onQueued?: () => void;
  onDeny?: (error: Error) => void;
}) {
  const { message } = App.useApp();
  const [range, setRange] = useState<[Dayjs, Dayjs]>(() =>
    defaultRange(initialFrom, initialThrough),
  );
  const mutation = useMutation(onDeny);
  const typeLabel = approvalType ? APPROVAL_TYPE_LABELS[approvalType] : "请假与加班审批";
  const isWritableType = Boolean(approvalType && WRITABLE_BACKFILL_TYPES.has(approvalType));

  const presets: Array<{ label: string; value: [Dayjs, Dayjs] }> = [
    { label: "本月", value: [dayjs().startOf("month"), dayjs()] },
    {
      label: "上月",
      value: [
        dayjs().subtract(1, "month").startOf("month"),
        dayjs().subtract(1, "month").endOf("month"),
      ],
    },
    { label: "近 3 个月", value: [dayjs().subtract(3, "month").startOf("day"), dayjs()] },
    { label: "今年至今", value: [dayjs().startOf("year"), dayjs()] },
  ];

  const handleSubmit = () => {
    void mutation.run(
      () =>
        hrApi.backfillAttendanceApprovals({
          start_date: range[0].format("YYYY-MM-DD"),
          through_date: range[1].format("YYYY-MM-DD"),
          ...(approvalType ? { approval_types: [approvalType] } : {}),
        }),
      (result) => {
        void message.success?.(
          `已提交「${typeLabel}」历史补读任务（${result.start_date} 至 ${result.through_date}，已排队 ${result.queued_count} 个后台任务），系统将自动刷新进度。`,
        );
        onClose();
        onQueued?.();
      },
    );
  };

  return (
    <Modal
      open={open}
      title={approvalType ? `补读历史${typeLabel}` : "补读历史请假与加班审批"}
      onCancel={onClose}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={mutation.pending} onClick={handleSubmit}>
            开始补读
          </Button>
        </Space>
      }
      destroyOnHidden
    >
      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
          按所选日期区间从飞书批量补读全状态「{typeLabel}」记录（单次最多 366 天）。任务提交后由后台异步队列按 7 天窗口切片拉取，页面顶部会实时展示进度并自动刷新。
        </Typography.Paragraph>
        {isWritableType && (
          <Alert
            type="warning"
            showIcon
            title="安全边界提示：仅只读留存，不触发主库变更"
            description="历史补读严格遵守启用起点（enabled_from）保护规则：早于启用起点的历史单据导入后仅作只读留存展示，不会自动修改人员主库档案，也不会补发任何通知。本次操作将校验管理权限并记入审计日志。"
          />
        )}
        <Space wrap size="small">
          {presets.map((preset) => (
            <Button
              key={preset.label}
              size="small"
              onClick={() => {
                setRange(preset.value);
              }}
            >
              {preset.label}
            </Button>
          ))}
        </Space>
        <DatePicker.RangePicker
          aria-label="补读历史审批日期区间"
          value={range}
          allowClear={false}
          style={{ width: "100%" }}
          onChange={(values) => {
            if (values?.[0] && values?.[1]) {
              setRange([values[0], values[1]]);
            }
          }}
        />
        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      </Space>
    </Modal>
  );
}
