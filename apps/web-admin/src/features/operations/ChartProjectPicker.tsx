import { useState } from 'react';
import { Alert, Button, Checkbox, Input, Modal, Select, Space, Typography } from 'antd';

export type ChartProject = { id: number; name: string; code: string; pm_id: number | null; pm_name: string };
export function ChartProjectPicker({ title, projects, selected, limit, onApply, onClose }: { title: string; projects: ChartProject[]; selected: number[]; limit?: number; onApply: (ids: number[]) => void; onClose: () => void }) {
  const [ids, setIds] = useState(selected);
  const [search, setSearch] = useState('');
  const [pm, setPm] = useState<number>();
  const shown = projects.filter(p => (!pm || pm === p.pm_id) && `${p.name} ${p.code} ${p.pm_name}`.includes(search));
  const invalid = limit !== undefined && ids.length > limit;
  return <Modal open title={title} onCancel={onClose} onOk={() => onApply(ids)} okText="应用" cancelText="取消" okButtonProps={{ disabled: invalid }}>
    <Space wrap style={{ marginBottom: 16 }}>
      <Input.Search aria-label="搜索图表项目" placeholder="项目名称、编号或负责人" value={search} onChange={e => setSearch(e.target.value)} allowClear />
      <Select aria-label="筛选项目经理" placeholder="全部项目经理" allowClear style={{ minWidth: 160 }} value={pm} onChange={setPm} options={[...new Map(projects.map(p => [p.pm_id, { value: p.pm_id, label: p.pm_name }])).values()]} />
      <Button onClick={() => setIds([...new Set([...ids, ...shown.map(p => p.id)])])}>全选当前候选</Button><Button onClick={() => setIds([])}>清空</Button>
    </Space>
    {invalid && <Alert type="warning" showIcon title={`最多选择 ${limit} 个项目，当前已选 ${ids.length} 个`} />}
    <Typography.Paragraph type="secondary">已选 {ids.length} 个项目；切换经理或搜索不会清除其他已选项目。</Typography.Paragraph>
    <div style={{ maxHeight: 360, overflow: 'auto' }}>
      {shown.map(p => <div key={p.id} style={{ padding: '8px 0' }}><Checkbox checked={ids.includes(p.id)} onChange={e => setIds(e.target.checked ? [...ids, p.id] : ids.filter(id => id !== p.id))}>{p.name} · {p.pm_name} · {p.code}</Checkbox></div>)}
      {!shown.length && <Typography.Text type="secondary">没有匹配的项目</Typography.Text>}
    </div>
  </Modal>;
}
