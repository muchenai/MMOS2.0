import React from 'react';
import {
  Button, Card, Drawer, Empty, Form, Input, Modal, Row, Select,
  Space, Table, Tabs, Tag, Tooltip, message,
} from 'antd';
import {
  CheckCircle2, ClipboardCheck, Download, FilePlus2, History,
  Plus, Search, Send, SlidersHorizontal, Sparkles,
} from 'lucide-react';

const REQUIRED_FIELDS = ['项目名称', '业务类型', '客户'];
const FIELD_GROUPS = [
  ['项目需求标识', '项目名称', '业务类型', '客户', '计价方式', '密级', '业务标签'],
  ['垂类知识', '语言能力', '平台工具能力', '规则文档', '抢单截至时间'],
  ['标注人员画像', '需求人数', '人力等级', '期望城市', '资源使用周期'],
  ['目标人效果', '目标准确率', '是否接受兼职作业', '每日工作时长'],
];
const FIELD_KEYS = FIELD_GROUPS.flat();

const initialAvailable = [
  { key: 'REQ-202609-001', project: '豆包小程序人评', type: '标采', client: '字节', pricing: '计件', summary: '面向生活服务场景的 Agent 评测与质量标注', createdBy: '林晓彤', createdAt: '2026-09-20 09:42', status: '可承接', lock: '未承接', doc: 'https://example.com/requirement/REQ-202609-001' },
  { key: 'REQ-202609-002', project: '海外内容审核产线', type: '审核', client: '腾讯', pricing: '包时', summary: '海外多语种内容审核与质量抽检', createdBy: '赵子涵', createdAt: '2026-09-19 16:18', status: '可承接', lock: '未承接', doc: 'https://example.com/requirement/REQ-202609-002' },
  { key: 'REQ-202609-003', project: '语音质检专项', type: '标采', client: '字节', pricing: '包月', summary: '语音通话数据质检和异常样本复核', createdBy: '林晓彤', createdAt: '2026-09-18 11:06', status: '可承接', lock: '未承接', doc: 'https://example.com/requirement/REQ-202609-003' },
];
const initialHistory = [
  { key: 'REQ-202609-003', project: '语音质检专项', type: '标采', client: '字节', pricing: '包月', projectNo: 'ZJ20260910922', pm: '陈默', initiatedAt: '2026-09-18 13:20', status: '项目验收中', updatedAt: '2026-09-20 09:30' },
  { key: 'REQ-202609-000', project: '星河智能客服项目', type: '评测', client: '字节', pricing: '计件', projectNo: 'ZJ20260825733', pm: '王然', initiatedAt: '2026-08-25 16:40', status: '试标中', updatedAt: '2026-09-19 17:08' },
  { key: 'REQ-202608-019', project: '海外内容审核产线', type: '审核', client: '腾讯', pricing: '包时', projectNo: 'ZJ20260819018', pm: '李想', initiatedAt: '2026-08-19 10:08', status: '项目结束', updatedAt: '2026-09-12 15:44' },
];

const fullFieldValue = record => ({
  '项目需求标识': record.key, '项目名称': record.project, '业务类型': record.type,
  客户: record.client, 计价方式: record.pricing, 密级: 'L4', 业务标签: '大模型 / 文本 / 评估',
  垂类知识: '', 语言能力: '中文', '平台工具能力': '飞书表格', 规则文档: record.doc || '',
  抢单截至时间: '2026-09-30 18:00', 标注人员画像: '', 需求人数: '6', 人力等级: '无要求',
  期望城市: '无', 资源使用周期: '2026.09.04 ~ 2026.12.31', 目标人效果: '960.00', 目标准确率: '90%',
  是否接受兼职作业: '否', 每日工作时长: '不限制',
});

const blankFieldValue = record => FIELD_KEYS.reduce((values, field) => ({ ...values, [field]: field === '项目需求标识' ? record.key : '' }), {});
const fieldFromText = (text, fieldNames) => {
  const names = fieldNames.map(name => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  const match = text.match(new RegExp(`(?:^|[\\n；;，,])\\s*(?:${names})\\s*[:：]\\s*([^\\n；;，,]+)`, 'i'));
  return match?.[1]?.trim() || '';
};
function recognizeRequirement(text) {
  const source = text.trim();
  const fields = blankFieldValue({ key: `REQ-${Date.now()}` });
  fields['项目名称'] = fieldFromText(source, ['项目名称', '项目名']);
  fields['业务类型'] = fieldFromText(source, ['业务类型', '任务类型']) || ['标注', '采集', '审核', '评测', '翻译', 'ASR/TTS', '图像', '文本', '音频', '视频'].find(value => source.includes(value)) || '';
  fields.客户 = fieldFromText(source, ['客户', '甲方']) || ['字节', '腾讯', '阿里', '京东', '海天瑞声'].find(value => source.includes(value)) || '';
  fields.计价方式 = fieldFromText(source, ['计价方式', '计价']) || ['计件', '包天', '包时', '包月'].find(value => source.includes(value)) || '';
  FIELD_KEYS.filter(field => !REQUIRED_FIELDS.includes(field) && field !== '项目需求标识').forEach(field => {
    const value = fieldFromText(source, [field]);
    if (value) fields[field] = value;
  });
  const doc = source.match(/https?:\/\/[^\s，；;]+/i)?.[0] || '';
  return { key: fields['项目需求标识'], project: fields['项目名称'], type: fields['业务类型'], client: fields.客户, pricing: fields['计价方式'], fieldValues: fields, summary: source, doc, createdBy: '林晓彤', createdAt: '2026-09-20 10:24', status: '待PMO确认' };
}

function StatusTag({ status }) {
  const color = status === '可承接' ? 'blue' : status === '已承接' || status === '项目结束' ? 'green' : status === '待确认' ? 'orange' : 'purple';
  return <Tag color={color}>{status}</Tag>;
}

function RequiredState({ record }) {
  return <Space size={4} wrap>{REQUIRED_FIELDS.map(field => {
    const value = field === '项目名称' ? record.project : field === '业务类型' ? record.type : field === '客户' ? record.client : record.pricing;
    return <Tag key={field} color={value ? 'success' : 'error'}>{field}{value ? ' · 已识别' : ' · 待补充'}</Tag>;
  })}</Space>;
}

function FieldGrid({ values, editable = false, onChange }) {
  return <div className="requirements-field-grid">{FIELD_GROUPS.map((group, groupIndex) => <div className="requirements-field-group" key={groupIndex}>{group.map(field => <div className="requirements-field" key={field}><span>{field}{REQUIRED_FIELDS.includes(field) && <b>*</b>}</span>{editable && field !== '项目需求标识' ? <Input value={values[field] || ''} placeholder="原文未识别，待补充" onChange={event => onChange?.(field, event.target.value)} /> : <strong className={!values[field] ? 'is-empty' : ''}>{values[field] || '待补充 / 待确认'}</strong>}</div>)}</div>)}</div>;
}

function DetailDrawer({ record, open, onClose, editable, onSave, onConfirm, canInitiate }) {
  const [values, setValues] = React.useState(() => record?.fieldValues || fullFieldValue(record || {}));
  React.useEffect(() => { if (record) setValues(record.fieldValues || fullFieldValue(record)); }, [record]);
  if (!record) return null;
  const save = () => onSave?.({ ...record, project: values['项目名称'], type: values['业务类型'], client: values.客户, pricing: values['计价方式'], fieldValues: values });
  const confirm = () => onConfirm?.({ ...record, project: values['项目名称'], type: values['业务类型'], client: values.客户, pricing: values['计价方式'], fieldValues: values });
  return <Drawer title={<div><div className="drawer-kicker">需求详情 · {record.key}</div><h2 className="drawer-title">{record.project || '需求详情'}</h2></div>} width={720} open={open} onClose={onClose} extra={<Space>{editable && <Button type="default" icon={<CheckCircle2 size={15} />} onClick={save}>保存补充</Button>}{editable && <Button type="primary" icon={<Send size={15} />} onClick={confirm}>确认并发布</Button>}{canInitiate && <Button type="primary" icon={<Send size={15} />} onClick={() => message.success('已发起立项申请，需求已锁定')}>发起立项申请</Button>}</Space>}>
    <div className="drawer-meta"><StatusTag status={record.status} /><span>创建人：{record.createdBy}</span><span>创建时间：{record.createdAt}</span></div>
    <Card size="small" className="source-card" title={<span><Sparkles size={15} /> Agent 识别结果</span>}><p>Agent仅识别原始文字中明确存在的信息；空字段不会自动猜测或补全。</p><RequiredState record={record} /></Card>
    <section className="drawer-section"><div className="drawer-section-heading"><h3>项目需求表字段</h3><span>{editable ? 'PMO 确认并补充结构化字段' : '完整字段只读展示'}</span></div><FieldGrid values={values} editable={editable} onChange={(field, value) => setValues(current => ({ ...current, [field]: value }))} /></section>
    <section className="drawer-section"><div className="drawer-section-heading"><h3>原始需求文字</h3><span>只读留痕</span></div><div className="raw-requirement">{record.summary}。客户原始需求文本将在接入后完整保留，用于识别结果追溯。</div></section>
    <section className="drawer-section"><div className="drawer-section-heading"><h3>文档链接</h3></div>{record.doc ? <a href={record.doc} target="_blank" rel="noreferrer">打开原始需求文档</a> : <span className="empty-copy">暂无文档链接</span>}</section>
  </Drawer>;
}

function NewRequirementModal({ open, onClose, onRecognize }) {
  const [text, setText] = React.useState('');
  return <Modal title={<span><FilePlus2 size={17} /> 新建需求 · 原文识别</span>} open={open} onCancel={onClose} width={720} footer={<Space><Button onClick={onClose}>取消</Button><Button onClick={() => message.success('需求草稿已保存')}>保存草稿</Button><Button type="primary" icon={<Sparkles size={15} />} onClick={() => { onRecognize(text); setText(''); }}>开始识别</Button></Space>}>
    <div className="new-demand-intro">第一步：粘贴客户原始需求。Agent 将按照项目需求表识别所有可确认字段，完成后由 PMO 在详情中确认和补充。</div>
    <Input.TextArea rows={9} value={text} onChange={event => setText(event.target.value)} placeholder="请粘贴或填写原始需求文字……" />
    <div className="new-demand-hint"><Sparkles size={15} /> 必填字段：项目名称、业务类型、客户。必须由 Agent 识别到或由 PMO 补充后，才可以确认发布；计价方式属于普通需求字段，不作为发布阻断条件。</div>
  </Modal>;
}

function AvailableList({ data, onOpen, onNew }) {
  const columns = [{ title: '项目名称', dataIndex: 'project', render: (value, record) => <button className="table-link" onClick={() => onOpen(record)}>{value || '待补充项目名称'}</button> }, { title: '业务类型', dataIndex: 'type' }, { title: '客户', dataIndex: 'client' }, { title: '计价方式', dataIndex: 'pricing' }, { title: '需求描述摘要', dataIndex: 'summary', ellipsis: true }, { title: '创建时间', dataIndex: 'createdAt' }, { title: '当前状态', dataIndex: 'status', render: value => <StatusTag status={value} /> }, { title: '承接状态', dataIndex: 'lock', render: value => <Tag color="default">{value}</Tag> }];
  return <><div className="requirements-toolbar"><div><p className="eyebrow">项目 · 需求接入</p><h1>可承接需求</h1><p className="subtitle">查看已完成 PMO 确认和必填字段校验、等待项目经理承接的需求。</p></div><Button type="primary" icon={<Plus size={15} />} onClick={onNew}>新建需求</Button></div><Card className="requirements-card" bordered={false}><div className="list-summary"><span><strong>{data.length}</strong> 条可承接需求</span><Space><Input prefix={<Search size={14} />} placeholder="搜索项目名称 / 编号" style={{ width: 230 }} /><Button icon={<SlidersHorizontal size={15} />}>筛选</Button></Space></div><Table rowKey="key" columns={columns} dataSource={data} pagination={{ pageSize: 8, showSizeChanger: false }} locale={{ emptyText: <Empty description="暂无可承接需求" /> }} scroll={{ x: 1100 }} onRow={record => ({ onClick: () => onOpen(record) })} /></Card></>;
}

function HistoryList({ data, onOpen, onBatch }) {
  const [selected, setSelected] = React.useState([]);
  const columns = [{ title: '项目名称', dataIndex: 'project', render: (value, record) => <button className="table-link" onClick={() => onOpen(record)}>{value}</button> }, { title: '项目编号', dataIndex: 'projectNo' }, { title: '客户', dataIndex: 'client' }, { title: 'PM', dataIndex: 'pm' }, { title: '发起立项时间', dataIndex: 'initiatedAt' }, { title: '当前项目状态', dataIndex: 'status', render: value => <StatusTag status={value} /> }, { title: '最近更新时间', dataIndex: 'updatedAt' }];
  const exportRows = () => { const headers = ['项目需求标识', '项目名称', '业务类型', '客户', '计价方式', '项目编号', 'PM', '发起立项时间', '当前项目状态', '最近更新时间']; const rows = data.filter(item => !selected.length || selected.includes(item.key)).map(item => [item.key, item.project, item.type, item.client, item.pricing, item.projectNo, item.pm, item.initiatedAt, item.status, item.updatedAt]); const csv = [headers, ...rows].map(row => row.map(value => `"${String(value ?? '').replaceAll('"', '""')}"`).join(',')).join('\n'); const blob = new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8;' }); const url = URL.createObjectURL(blob); const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'MMOS-已承接项目记录.csv'; anchor.click(); URL.revokeObjectURL(url); message.success(`已导出 ${rows.length} 条已承接项目记录`); };
  return <><div className="requirements-toolbar"><div><p className="eyebrow">项目 · 需求接入</p><h1>已承接项目记录</h1><p className="subtitle">所有已发起立项的项目需求，支持追溯、批量管理和导出。</p></div><Button type="primary" icon={<Download size={15} />} onClick={exportRows}>批量导出{selected.length ? ` (${selected.length})` : ''}</Button></div><Card className="requirements-card" bordered={false}><div className="list-summary"><span><strong>{data.length}</strong> 条已承接项目记录</span><Space><Input prefix={<Search size={14} />} placeholder="搜索项目名称 / 项目编号" style={{ width: 230 }} /><Select defaultValue="all" options={[{ value: 'all', label: '全部项目状态' }, { value: 'running', label: '进行中' }, { value: 'ended', label: '已结束' }]} /></Space></div><Table rowKey="key" rowSelection={{ selectedRowKeys: selected, onChange: setSelected }} columns={columns} dataSource={data} pagination={{ pageSize: 8, showSizeChanger: false }} locale={{ emptyText: <Empty description="暂无已承接项目记录" /> }} scroll={{ x: 1050 }} onRow={record => ({ onClick: () => onOpen(record) })} /></Card></>;
}

export function RequirementsPage() {
  const [available, setAvailable] = React.useState(initialAvailable);
  const [history] = React.useState(initialHistory);
  const [activeTab, setActiveTab] = React.useState('available');
  const [newOpen, setNewOpen] = React.useState(false);
  const [detail, setDetail] = React.useState(null);
  const [confirmOpen, setConfirmOpen] = React.useState(false);
  const recognize = text => { if (!text.trim()) { message.warning('请先填写原始需求文字'); return; } const record = recognizeRequirement(text); setNewOpen(false); setDetail(record); setConfirmOpen(true); message.success('原始需求已识别，请由 PMO 确认并补充字段'); };
  const saveDraft = record => { setDetail(record); message.success('需求补充内容已保存'); };
  const publish = record => { const missing = REQUIRED_FIELDS.filter(field => !record.fieldValues?.[field]); if (missing.length) { message.error(`请先补充必填字段：${missing.join('、')}`); return; } const next = { ...record, status: '可承接', lock: '未承接', createdAt: record.createdAt || '2026-09-20 10:24' }; setAvailable(current => [next, ...current]); setDetail(null); setConfirmOpen(false); setActiveTab('available'); message.success('需求已确认并发布到可承接需求列表'); };
  const openDetail = record => { setDetail(record); setConfirmOpen(false); };
  const tabItems = [{ key: 'available', label: <span><ClipboardCheck size={15} /> 可承接需求 <em>{available.length}</em></span>, children: <AvailableList data={available} onOpen={openDetail} onNew={() => setNewOpen(true)} /> }, { key: 'history', label: <span><History size={15} /> 已承接项目记录 <em>{history.length}</em></span>, children: <HistoryList data={history} onOpen={openDetail} /> }];
  return <div className="requirements-page"><Tabs activeKey={activeTab} onChange={setActiveTab} items={tabItems} className="requirements-tabs" /><NewRequirementModal open={newOpen} onClose={() => setNewOpen(false)} onRecognize={recognize} /><DetailDrawer record={detail} open={Boolean(detail)} onClose={() => { setDetail(null); setConfirmOpen(false); }} editable={confirmOpen} onSave={saveDraft} onConfirm={publish} canInitiate={!confirmOpen && activeTab === 'available'} /></div>;
}
