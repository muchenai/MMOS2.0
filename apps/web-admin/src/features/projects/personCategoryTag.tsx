import { Tag } from 'antd';

export function personCategoryTag(category?: string | null, reason?: string | null) {
  if (category === 'internal') return <Tag>内部</Tag>;
  if (category === 'external') return <Tag>外部</Tag>;
  return <Tag color="warning" title={reason ?? undefined}>待核对</Tag>;
}
