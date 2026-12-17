import type { components } from '@mmos/api-client';
import { Alert, Button, Popconfirm } from 'antd';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';
import { type OnPayrollDenied, usePayrollAction } from '../monthlyTrialRequests';

const kinds: Record<string, string> = {
  TAX_MISSING: '本月个税资料不全，尚未登记免扣',
  IDENTITY_UNVERIFIED: '身份证件缺失或核验异常',
  BENEFIT_DIFFERENCE: '五险或公积金对账有差额',
  MONTH_DIFFERENCE: '全月金额核对不一致',
  NEGATIVE_NET: '实发工资为负',
};
const states: Record<string, string> = {
  PENDING: '等待发送', SENDING: '发送中', SENT: '已发送',
  FAILED: '发送失败', UNKNOWN: '送达待核实', REVOKED: '收件权限已撤销',
};
const errors: Record<string, string> = {
  queue_unavailable: '通知服务暂不可用', recipient_unbound: '收件人未绑定飞书身份',
  preflight_unavailable: '发送前重新检查异常项失败',
  access_revoked: '上次发送时无收件权限', delivery_unconfirmed: '请先在飞书核实原通知是否送达',
};
type Props = {
  notice: components['schemas']['CloseNotice'];
  month: string;
  revision: number;
  reload: () => void;
  onDenied: OnPayrollDenied;
};

export default function ClosingNotice({ notice, month, revision, reload, onDenied }: Props) {
  // 各通知独立保留请求键；一条通知失败后操作另一条不会重用错误的键。
  const action = usePayrollAction(onDenied);
  const retry = () => action.run(idempotency_key => result(erpApi.POST('/api/v1/payroll/closing/retry-notice', {
    body: { month, notice_id: notice.id, idempotency_key },
  })), reload);
  const retryable = ['FAILED', 'UNKNOWN', 'REVOKED'].includes(notice.state);
  const button = <Button aria-label="重新发送提醒" aria-busy={action.pending} loading={action.pending} onClick={notice.state === 'UNKNOWN' ? undefined : () => void retry()}>重新发送提醒</Button>;
  return <Alert type="warning" showIcon
    title={notice.kind === 'CORRECTION' ? '工资更正后，请重新送达工资条' : `算薪前提醒 · ${kinds[notice.kind] ?? '待核对'}`}
    description={[
      notice.kind !== 'CORRECTION' && `当前修改次数 ${revision}`,
      `通知状态：${states[notice.state] ?? '待核对'}`,
      `本轮已尝试 ${notice.attempts} 次`, errors[notice.error_code], action.error?.message,
    ].filter(Boolean).join('；')}
    action={retryable && (notice.state === 'UNKNOWN'
      ? <Popconfirm destroyOnHidden title="已核实原通知未送达？" okText="确认重发" okButtonProps={{ 'aria-label': '确认重发' }} cancelText="取消" onConfirm={retry}>{button}</Popconfirm>
      : button)} />;
}
