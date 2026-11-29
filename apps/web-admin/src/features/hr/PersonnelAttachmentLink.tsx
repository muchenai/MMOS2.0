import { Button, Space, Tag, Typography } from 'antd';
import type { Schema } from '../projects/api';
import { formatDateTime } from '../../shared/presentation/dateTime';

export function PersonnelAttachmentLink({ file }: { file: Schema['PersonSourceAttachmentView'] }) {
  const unavailable = !file.current_source_available && (file.state === 'FAILED' || file.state === 'PENDING');
  return <Space size={4} wrap>
    {unavailable
      ? <Typography.Text>{file.name}</Typography.Text>
      : <Button type="link" href={file.download_url}>{file.name}</Button>}
    {file.state && <Tag color={file.state === 'FAILED' ? 'orange' : undefined}>
      {file.state === 'ARCHIVED' ? '已归档' : file.state === 'FAILED' ? '归档失败' : '待归档'}
    </Tag>}
    {file.observed_at && <Typography.Text type="secondary">{formatDateTime(file.observed_at)}</Typography.Text>}
  </Space>;
}
