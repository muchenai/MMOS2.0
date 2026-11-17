import { Alert, Button, Space } from "antd";

export function RecruitmentNumberReview({ number, busy, onConfirm, onCancel }: {
  number: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return <Alert type="info" showIcon title={`待核验招聘编号：${number}`}
    description="请与招聘来源记录核对，确认编号属于当前候选人后再保存。"
    action={<Space wrap>
      <Button disabled={busy} onClick={onCancel}>取消</Button>
      <Button type="primary" loading={busy} onClick={onConfirm}>确认核验</Button>
    </Space>} />;
}
