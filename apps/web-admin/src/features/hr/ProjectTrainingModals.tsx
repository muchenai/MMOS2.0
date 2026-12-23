import { Alert, Button, Form, InputNumber, Modal } from "antd";
import { dayLabel } from "./trainingModalHelpers";

export function ProjectTrainingConfirmModal({
  day,
  pending,
  error,
  onCancel,
  onConfirm,
}: {
  day: number;
  pending: boolean;
  error?: Error;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <Modal
      open
      centered
      title={day > 0 ? `确认${dayLabel(day)}评定通过` : "确认培训评定通过"}
      confirmLoading={pending}
      okText="确认通过"
      cancelText="再想想"
      onCancel={() => {
        if (!pending) onCancel();
      }}
      onOk={onConfirm}
    >
      <Alert
        type="info"
        showIcon
        title="通过后将立即进入入职清单并同步至飞书候选人库。"
        description={
          day > 0
            ? `请确认${dayLabel(day)}实际培训结果为通过；评定后本次培训即结束。`
            : "请确认当前实际培训结果为通过；评定后本次培训即结束。"
        }
      />
      {error && <Alert type="error" title={error.message} style={{ marginTop: 12 }} />}
    </Modal>
  );
}

export function ProjectTrainingEliminateModal({
  day,
  lockedDays,
  pending,
  error,
  onCancel,
  onConfirm,
}: {
  day: number;
  lockedDays: number;
  pending: boolean;
  error?: Error;
  onCancel: () => void;
  onConfirm: (days: number) => void;
}) {
  const maxSubsidyDays = day > 0 ? Math.min(day, lockedDays) : lockedDays;
  return (
    <Modal
      open
      centered
      destroyOnHidden
      title={day > 0 ? `${dayLabel(day)}不通过 · 项目淘汰补贴核定` : "项目淘汰补贴核定"}
      footer={null}
      onCancel={() => {
        if (!pending) onCancel();
      }}
    >
      <Form<{ days: number }>
        key={day}
        layout="vertical"
        onFinish={(values) => onConfirm(values.days)}
      >
        <Form.Item
          name="days"
          label="实际培训补贴天数"
          extra={
            day > 0
              ? `${dayLabel(day)}淘汰最多补贴 ${maxSubsidyDays} 天，0 天有效。按 80 元/天计算。`
              : `本次最多 ${lockedDays} 天，0 天有效。按 80 元/天计算。`
          }
          rules={[
            { required: true, message: "请核定补贴天数" },
            {
              validator: (_, value) => {
                if (value === undefined || value === null || value === "") return Promise.resolve();
                const num = Number(value);
                if (!Number.isFinite(num)) {
                  return Promise.reject(new Error("请输入有效的补贴天数"));
                }
                if (num < 0) {
                  return Promise.reject(new Error("补贴天数不能小于 0 天"));
                }
                if (num > maxSubsidyDays) {
                  return Promise.reject(new Error(`补贴天数不能超过 ${maxSubsidyDays} 天`));
                }
                if (Math.abs(Math.round(num * 100) - num * 100) > 1e-6) {
                  return Promise.reject(new Error("补贴天数最多保留 2 位小数"));
                }
                return Promise.resolve();
              },
            },
          ]}
        >
          <InputNumber min={0} step={0.5} style={{ width: "100%" }} placeholder="例如 1、1.5 或 2" />
        </Form.Item>
        {error && <Alert type="error" title={error.message} style={{ marginBottom: 12 }} />}
        <Button type="primary" danger htmlType="submit" loading={pending}>
          确认淘汰
        </Button>
      </Form>
    </Modal>
  );
}
