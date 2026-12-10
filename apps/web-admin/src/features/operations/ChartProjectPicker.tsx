import { useState } from 'react';
import { Alert, Button, Checkbox, Input, Modal, Select, Space, Tooltip, Typography } from 'antd';
import { managerOptions, managersOf, type ChartProject } from './projectManagers';

export function ChartProjectPicker({ title, projects, selected, limit, onApply, onClose }: { title: string; projects: ChartProject[]; selected: number[]; limit?: number; onApply: (ids: number[]) => void; onClose: () => void }) {
  const [ids, setIds] = useState(selected);
  const [search, setSearch] = useState('');
  const [pm, setPm] = useState<number>();
  const needle = search.trim().toLowerCase();
  const shown = projects.flatMap(project => {
    const managers = managersOf(project);
    if (pm != null && !managers.some(manager => manager.id === pm)) return [];
    const names = managers.map(manager => manager.name).join('、');
    return !needle || `${project.name} ${project.code} ${names}`.toLowerCase().includes(needle)
      ? [{ ...project, names }]
      : [];
  });
  const invalid = limit !== undefined && ids.length > limit;
  const mergedIds = [...new Set([...ids, ...shown.map(p => p.id)])];
  const selectAllExceedsLimit = limit !== undefined && mergedIds.length > limit;
  const selectAllDisabled = !shown.length || selectAllExceedsLimit;
  const selectAllHint = selectAllExceedsLimit
    ? `当前候选合并已选共 ${mergedIds.length} 个，超出 ${limit} 个上限，请先按关键词或项目经理筛选`
    : undefined;
  return <Modal open title={title} onCancel={onClose} onOk={() => onApply(ids)} okText="应用" cancelText="取消" okButtonProps={{ disabled: invalid }}>
    <Space wrap style={{ marginBottom: 16 }}>
      <Input.Search aria-label="搜索图表项目" placeholder="项目名称、编号或负责人" value={search} onChange={e => setSearch(e.target.value)} allowClear />
      <Select aria-label="筛选项目经理" placeholder="全部项目经理" allowClear showSearch optionFilterProp="label" style={{ minWidth: 160 }} value={pm} onChange={setPm} options={managerOptions(projects)} />
      <Tooltip title={selectAllHint}>
        <span>
          <Button disabled={selectAllDisabled} onClick={() => setIds(mergedIds)}>全选当前候选</Button>
        </span>
      </Tooltip>
      <Button onClick={() => setIds([])}>清空</Button>
    </Space>
    {invalid && <Alert type="warning" showIcon title={`最多选择 ${limit} 个项目，当前已选 ${ids.length} 个`} style={{ marginBottom: 12 }} />}
    {!invalid && selectAllExceedsLimit && (
      <Alert type="info" showIcon title={`当前候选共 ${shown.length} 个，合并已选将超过 ${limit} 个上限，请先筛选后再全选或逐个勾选。`} style={{ marginBottom: 12 }} />
    )}
    <Typography.Paragraph type="secondary">已选 {ids.length} 个项目{limit !== undefined ? `（上限 ${limit} 个）` : ''}；切换经理或搜索不会清除其他已选项目。</Typography.Paragraph>
    <div style={{ maxHeight: 360, overflow: 'auto' }}>
      {shown.map(p => <div key={p.id} style={{ padding: '8px 0' }}><Checkbox checked={ids.includes(p.id)} onChange={e => setIds(e.target.checked ? [...ids, p.id] : ids.filter(id => id !== p.id))}>{p.name} · {p.names || '未指定经理'} · {p.code}</Checkbox></div>)}
      {!shown.length && <Typography.Text type="secondary">没有匹配的项目</Typography.Text>}
    </div>
  </Modal>;
}
