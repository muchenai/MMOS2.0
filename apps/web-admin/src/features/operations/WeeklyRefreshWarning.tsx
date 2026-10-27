import { Alert } from 'antd';

export function WeeklyRefreshWarning({ error }: { error?: Error }) {
  return error ? <Alert type="warning" showIcon title="刷新失败，当前保留上次成功结果" description={error.message} /> : null;
}
