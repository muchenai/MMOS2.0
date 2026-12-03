import { useState } from "react";
import { Alert, Button, DatePicker, Modal, Space, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { hrApi } from "./api";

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
  initialFrom,
  initialThrough,
  onClose,
  onQueued,
  onDeny,
}: {
  open: boolean;
  initialFrom?: string | null;
  initialThrough?: string | null;
  onClose: () => void;
  onQueued?: () => void;
  onDeny?: (error: Error) => void;
}) {
  const [range, setRange] = useState<[Dayjs, Dayjs]>(() =>
    defaultRange(initialFrom, initialThrough),
  );
  const [receipt, setReceipt] = useState<Schema["AttendanceApprovalBackfillOut"]>();
  const mutation = useMutation(onDeny);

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
    setReceipt(undefined);
    void mutation.run(
      () =>
        hrApi.backfillAttendanceApprovals({
          start_date: range[0].format("YYYY-MM-DD"),
          through_date: range[1].format("YYYY-MM-DD"),
        }),
      (result) => {
        setReceipt(result);
        onQueued?.();
      },
    );
  };

  return (
    <Modal
      open={open}
      title="补读历史请假与加班审批"
      onCancel={onClose}
      footer={
        <Space>
          <Button onClick={onClose}>关闭</Button>
          <Button type="primary" loading={mutation.pending} onClick={handleSubmit}>
            开始补读
          </Button>
        </Space>
      }
      destroyOnHidden
    >
      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
          按所选日期区间从飞书批量补读全状态请假与加班审批记录（单次最多 366 天）。任务提交后由后台队列异步拉取，完成后刷新页面即可查看。
        </Typography.Paragraph>
        <Space wrap size="small">
          {presets.map((preset) => (
            <Button
              key={preset.label}
              size="small"
              onClick={() => {
                setRange(preset.value);
                setReceipt(undefined);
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
              setReceipt(undefined);
            }
          }}
        />
        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
        {receipt && (
          <Alert
            type="success"
            showIcon
            title={`已排队 ${receipt.queued_count} 个补读任务（${receipt.start_date} 至 ${receipt.through_date}）`}
            description="后台正在按时间窗口从飞书拉取请假与加班审批，稍候点击「刷新」即可看到补齐结果。"
          />
        )}
      </Space>
    </Modal>
  );
}
