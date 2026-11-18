import { Steps } from 'antd';

const items = ['选择来源', '核对差异', '导入资料', '开通账号'].map(title => ({ title }));

export function SyncSteps({ current, failed = false }: { current: number; failed?: boolean }) {
  return <Steps size="small" current={current} status={failed ? 'error' : undefined} items={items} />;
}
