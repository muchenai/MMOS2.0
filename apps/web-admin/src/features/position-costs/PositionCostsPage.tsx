import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, App, Button, DatePicker, Form, Input, Modal, Space, Table, Tabs, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import { EntityListPage, FilterPanel, PageState } from '@mmos/ui';
import type { Capabilities, Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { positionCostApi } from './api';
import './position-costs.css';

export default function PositionCostsPage({ capabilities }: { capabilities: Capabilities }) {
  return capabilities.manage_position_costs === true ? <CostList /> : <PageState state="forbidden" />;
}

function beijingMonth() {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit' }).formatToParts(new Date());
  return `${parts.find(part => part.type === 'year')!.value}-${parts.find(part => part.type === 'month')!.value}`;
}

function CostList() {
  const [mode, setMode] = useState<'current' | 'history'>('current');
  const [currentMonth, setCurrentMonth] = useState(beijingMonth);
  const [historyMonth, setHistoryMonth] = useState<string>();
  const [search, setSearch] = useState('');
  const [exactPosition, setExactPosition] = useState<string>();
  const [offset, setOffset] = useState(0);
  const [dialog, setDialog] = useState<'new' | 'import'>();
  const month = mode === 'current' ? currentMonth : historyMonth;
  const state = useResource(useCallback((signal: AbortSignal) => positionCostApi.list({ mode, month, search, position_name: exactPosition, offset, limit: 20 }, signal), [mode, month, search, exactPosition, offset]), { refreshOnPermissionsChanged: true });
  const saved = () => { setDialog(undefined); state.reload(); };
  const denied = (error: Error) => { setDialog(undefined); state.deny(error); };
  return <div className="position-costs"><EntityListPage title="岗位成本" actions={<>
    <Button type="primary" onClick={() => setDialog('new')}>新增版本</Button><Button onClick={() => setDialog('import')}>导入历史数据</Button><Button onClick={state.reload}>刷新</Button>
  </>} filters={<>
    <Tabs activeKey={mode} onChange={key => { setMode(key as typeof mode); setExactPosition(undefined); setOffset(0); state.reload(); }} items={[{ key: 'current', label: '适用标准' }, { key: 'history', label: '历史版本' }]} />
    <FilterPanel><Space wrap><label htmlFor="cost-month">{mode === 'current' ? '适用月份' : '生效月份'}</label><DatePicker id="cost-month" aria-label={mode === 'current' ? '适用月份' : '生效月份'} picker="month" allowClear={mode === 'history'} value={month ? dayjs(`${month}-01`) : null} onChange={value => { if (mode === 'current') { if (value) setCurrentMonth(value.format('YYYY-MM')); } else setHistoryMonth(value?.format('YYYY-MM')); setOffset(0); state.reload(); }} />
    <Input aria-label="搜索岗位" placeholder="搜索岗位" allowClear value={search} onChange={event => { setSearch(event.target.value); setExactPosition(undefined); setOffset(0); state.reload(); }} /></Space></FilterPanel>
    {mode === 'current' && <p className="cost-note">{currentMonth} 适用标准 · 各岗位截至该月最新生效版本</p>}
  </>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Schema['PositionCostRow']> rowKey="id" dataSource={state.data.items} loading={state.loading} scroll={{ x: 760 }} pagination={{ current: offset / 20 + 1, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: page => { setOffset((page - 1) * 20); state.reload(); }, showTotal: total => `共 ${total} 条` }} columns={[
      { title: '岗位名称', dataIndex: 'position_name', width: 240, render: name => <span className="cost-position-name">{name}</span> },
      { title: '生效月份', dataIndex: 'effective_month', width: 120 },
      { title: '日成本(元/人天)', dataIndex: 'daily_cost', align: 'right', width: 150, render: value => <span className="cost-number">{value ?? '—'}</span> },
      { title: '小时成本(元/小时)', key: 'hourly', align: 'right', width: 165, render: (_, row) => row.hourly_cost === null ? '—' : <Tooltip title={`精确小时成本：${row.hourly_cost}`}><span className="cost-number">{row.hourly_cost_display}</span></Tooltip> },
      { title: '状态', dataIndex: 'status', width: 100, render: status => status === 'missing' ? <Tag color="warning">待补齐</Tag> : <Tag color="success">已齐全</Tag> },
      { title: '操作', key: 'action', width: 100, render: (_, row) => <Button type="link" onClick={() => { setSearch(row.position_name); setExactPosition(row.position_name); setHistoryMonth(undefined); setMode('history'); setOffset(0); state.reload(); }}>查看历史</Button> },
    ]} />}
  </EntityListPage>
  {dialog === 'new' && <NewVersion onClose={() => setDialog(undefined)} onSaved={saved} onDenied={denied} />}
  {dialog === 'import' && <ImportHistory onClose={() => setDialog(undefined)} onSaved={saved} onDenied={denied} />}
  </div>;
}

function NewVersion({ onClose, onSaved, onDenied }: { onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm();
  const mutation = useMutation(onDenied);
  return <Modal open title="新增版本" onCancel={() => { if (!mutation.pending) onClose(); }} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }} footer={null} destroyOnHidden>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    <Form form={form} layout="vertical" onFinish={values => void mutation.run(() => positionCostApi.create({ position_name: values.position_name, effective_month: values.month.format('YYYY-MM'), daily_cost: values.daily_cost }), onSaved)}>
      <Form.Item name="position_name" label="岗位名称" rules={[{ required: true, whitespace: true, message: '请输入岗位名称' }]}><Input maxLength={128} /></Form.Item>
      <Form.Item name="month" label="生效月份" rules={[{ required: true, message: '请选择生效月份' }]}><DatePicker picker="month" /></Form.Item>
      <Form.Item name="daily_cost" label="日成本" extra="小时成本由系统按每日 8 小时计算；显示保留两位小数，精确值可在列表查看。" rules={[{ required: true, message: '请输入日成本' }, { pattern: /^\d+(\.\d{1,2})?$/, message: '请输入非负金额，最多两位小数' }]}><Input inputMode="decimal" suffix="元/人天" /></Form.Item>
      <Space><Button type="primary" htmlType="submit" loading={mutation.pending}>保存版本</Button><Button onClick={onClose} disabled={mutation.pending}>取消</Button></Space>
    </Form>
  </Modal>;
}

function ImportHistory({ onClose, onSaved, onDenied }: { onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [content, setContent] = useState('');
  const [preview, setPreview] = useState<Schema['PositionCostImportOut']>();
  const [fileError, setFileError] = useState('');
  const [fileReading, setFileReading] = useState(false);
  const revision = useRef(0);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const mutation = useMutation(onDenied);
  const { message } = App.useApp();
  const changeContent = (value: string) => { revision.current++; setContent(value); setPreview(undefined); setFileError(''); };
  const tooLarge = new TextEncoder().encode(content).length > 1024 * 1024;
  const run = (apply: boolean) => {
    if (fileReading || !content.trim() || tooLarge || fileError || (apply && !preview)) return;
    const token = revision.current;
    void mutation.run(() => positionCostApi.import({ content, apply, ...(apply && preview ? { preview_digest: preview.digest } : {}) }), result => {
      if (token !== revision.current) return;
      if (apply) { void message.success(`导入完成：新增 ${result.created_count} 条，未变更 ${result.unchanged_count} 条，待补齐 ${result.missing_count} 条`); onSaved(); }
      else setPreview(result);
    });
  };
  return <Modal open title="导入历史数据" onCancel={() => { if (!mutation.pending) onClose(); }} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }} footer={null} width={680} destroyOnHidden>
    <Space orientation="vertical" className="cost-import-fields">
      <label htmlFor="cost-csv-file">选择 CSV 文件（最大 1 MiB）</label><input id="cost-csv-file" type="file" accept=".csv,text/csv" disabled={mutation.pending} onChange={async event => {
        changeContent(''); setFileReading(false);
        const token = revision.current; const file = event.target.files?.[0]; if (!file) return;
        if (file.size > 1024 * 1024) { setFileError('CSV 文件不能超过 1 MiB'); return; }
        setFileReading(true);
        try { const value = await file.text(); if (active.current && token === revision.current) setContent(value); }
        catch { if (active.current && token === revision.current) setFileError('文件读取失败，请重新选择'); }
        finally { if (active.current && token === revision.current) setFileReading(false); }
      }} />
      <label htmlFor="cost-csv-content">CSV内容</label><Input.TextArea id="cost-csv-content" value={content} onChange={event => changeContent(event.target.value)} rows={9} disabled={mutation.pending || fileReading} />
      {fileReading && <span role="status">正在读取 CSV 文件…</span>}
      <span className="cost-note">CSV 表头：生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）。历史缺失成本可留空；0 表示零成本。</span>
      {(fileError || tooLarge) && <Alert type="error" title={fileError || 'CSV内容不能超过 1 MiB'} />}
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {preview && <Alert type="info" title={`共 ${preview.total_count} 条：新增 ${preview.created_count} 条，未变更 ${preview.unchanged_count} 条，待补齐 ${preview.missing_count} 条`} />}
      <Space wrap><Button onClick={() => run(false)} loading={mutation.pending} disabled={fileReading || !content.trim() || tooLarge || Boolean(fileError)}>预览导入</Button><Button type="primary" onClick={() => run(true)} loading={mutation.pending} disabled={fileReading || !preview || tooLarge || Boolean(fileError)}>确认导入</Button><Button onClick={onClose} disabled={mutation.pending}>取消</Button></Space>
    </Space>
  </Modal>;
}
