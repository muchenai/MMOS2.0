import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Input, Select, Space, Table, Tag } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { outputPersonTypeApi, type OutputPersonType, type TypeList, type TypeQuery } from './api';
import { OutputPersonTypeEditor } from './OutputPersonTypeEditor';
import { OutputPersonTypeReclassification } from './OutputPersonTypeReclassification';
import './output-person-types.css';

export function OutputPersonTypeSettings({ allowManage }: { allowManage: boolean }) {
  const [query, setQuery] = useState<TypeQuery>({ search: '', status: '', offset: 0, limit: 20 });
  const state = useResource(useCallback((signal: AbortSignal) => outputPersonTypeApi.list(query, signal), [query]), { refreshOnPermissionsChanged: true });
  const [notice, setNotice] = useState(false);
  return <section className="settings-panel output-type-settings" aria-label="产出人员类型设置">
    <div className="output-type-heading"><div><h2>产出人员类型</h2><p className="group-note">各项目共用，可维护源表中的外部人员类型及别名。修改名称不会影响已有费率和人员关联。</p></div></div>
    {notice && <Alert type="success" showIcon title="类型已保存" description="保存配置不会重新识别或重算历史记录。需要时请预览并确认重新识别。" />}
    <div className="output-type-filters">
      <Input aria-label="搜索类型或别名" placeholder="搜索类型或别名" allowClear value={query.search} onChange={event => setQuery({ ...query, search: event.target.value, offset: 0 })} />
      <Select aria-label="类型状态" value={query.status} onChange={status => setQuery({ ...query, status, offset: 0 })} options={[{ value: '', label: '全部状态' }, { value: 'enabled', label: '启用' }, { value: 'disabled', label: '停用' }]} />
      <Button onClick={state.reload}>刷新列表</Button>
    </div>
    {state.data ? <SettingsContents data={state.data} allowManage={allowManage} query={query} setQuery={setQuery} onSaved={() => { setNotice(true); state.reload(); }} onDenied={state.deny} /> : <ResourceState error={state.error} reload={state.reload} />}
  </section>;
}
function SettingsContents({ data, allowManage, query, setQuery, onSaved, onDenied }: {
  data: TypeList; allowManage: boolean; query: TypeQuery; setQuery: (query: TypeQuery) => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const [editing, setEditing] = useState<OutputPersonType | 'new'>();
  const [reclassifying, setReclassifying] = useState(false);
  useEffect(() => {
    const close = () => { setEditing(undefined); setReclassifying(false); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  const editable = allowManage && data.can_manage;
  return <>
    <div className="output-type-heading"><span className="group-note">共 {data.total} 个类型 · <span>字典版本 {data.revision}</span> · 人员类别：外部人员</span>{editable && <Space wrap><Button onClick={() => setReclassifying(true)}>重新识别历史产出</Button><Button type="primary" onClick={() => setEditing('new')}>新增类型</Button></Space>}</div>
    <Table<OutputPersonType> rowKey="id" size="small" scroll={{ x: 1100 }} dataSource={data.items} pagination={{ current: query.offset / query.limit + 1, pageSize: query.limit, total: data.total, showSizeChanger: false, onChange: page => setQuery({ ...query, offset: (page - 1) * query.limit }) }} columns={[
      { title: '类型名称', dataIndex: 'name', width: 140 },
      { title: '别名', dataIndex: 'aliases', width: 180, render: (aliases: string[]) => aliases.length ? aliases.join('、') : '无' },
      { title: '状态', dataIndex: 'enabled', width: 80, render: (enabled: boolean) => <Tag color={enabled ? 'success' : 'default'}>{enabled ? '启用' : '停用'}</Tag> },
      { title: '系统编码', dataIndex: 'code', width: 190, className: 'output-type-identity' },
      { title: '备注', dataIndex: 'notes', width: 150 },
      { title: '最近修改', width: 185, render: (_, row) => <>{row.updated_by_name || '系统'}<br /><span className="group-note">{new Date(row.updated_at).toLocaleString('zh-CN')}</span></> },
      ...(editable ? [{ title: '操作', width: 85, render: (_: unknown, row: OutputPersonType) => <Button type="link" aria-label={`编辑${row.name}`} onClick={() => setEditing(row)}>编辑</Button> }] : []),
    ]} />
    {editable && editing && <OutputPersonTypeEditor row={editing === 'new' ? undefined : editing} registryVersion={data.revision} onClose={() => setEditing(undefined)} onSaved={onSaved} onDenied={onDenied} />}
    {editable && reclassifying && <OutputPersonTypeReclassification onClose={() => setReclassifying(false)} onDenied={onDenied} />}
  </>;
}
