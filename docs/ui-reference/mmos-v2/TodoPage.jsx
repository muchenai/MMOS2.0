import React from 'react';
import { Button, Card, Empty, Select, Space, Table, Tag, message } from 'antd';
import { ArrowRight, CheckCircle2, ClipboardCheck, FileText, ShieldCheck, UserRound } from 'lucide-react';
import { getInitiationApplications, INITIATION_STORAGE_KEY } from './InitiationPage';

function writeApplications(next) {
  window.localStorage.setItem(INITIATION_STORAGE_KEY, JSON.stringify(next));
  window.dispatchEvent(new CustomEvent('mmos:initiation-updated', { detail: next }));
}

export function TodoPage({ onNavigate, role = 'PMO', onRoleChange }) {
  const [applications, setApplications] = React.useState(getInitiationApplications);
  React.useEffect(() => {
    const sync = event => { if (event.detail) setApplications(event.detail); };
    window.addEventListener('mmos:initiation-updated', sync);
    return () => window.removeEventListener('mmos:initiation-updated', sync);
  }, []);
  const reviewRows = applications.filter(item => item.status === '待 PMO 审核');
  const pmRows = applications.filter(item => item.creator === '王然' && ['草稿', '审核不通过'].includes(item.status));
  const rows = role === 'PMO' ? reviewRows : pmRows;
  const approve = record => {
    const next = applications.map(item => item.key === record.key ? {
      ...item,
      status: '审核通过',
      reason: 'PMO审核通过，已自动进入试标管理',
      updatedAt: '2026-09-21 10:20',
      activity: [`2026-09-21 10:20 · PMO从待办列表审核通过，项目状态变更为试标中`, ...(item.activity || [])],
    } : item);
    writeApplications(next);
    setApplications(next);
    message.success('审核通过，项目已自动进入试标管理');
  };
  const columns = [
    { title: '项目编号', dataIndex: 'projectNo', width: 140, render: value => <span className="todo-project-no">{value}</span> },
    { title: '项目名称', dataIndex: 'projectName', width: 220, render: (value, record) => <button className="todo-name-link" onClick={() => onNavigate('initiation')}><span className="todo-name-icon"><FileText size={14} /></span><span><strong>{value}</strong><small>{record.mainProject}</small></span></button> },
    { title: '客户', dataIndex: 'customer', width: 120 },
    { title: 'PM', dataIndex: 'pm', width: 90 },
    { title: '提交时间', dataIndex: 'updatedAt', width: 160 },
    { title: '状态', dataIndex: 'status', width: 120, render: value => <Tag color={value === '审核不通过' ? 'error' : value === '草稿' ? 'default' : 'processing'}>{value}</Tag> },
    { title: '处理', key: 'action', width: 190, render: (_, record) => role === 'PMO' ? <Space size={6}><Button type="primary" size="small" icon={<CheckCircle2 size={13} />} onClick={() => approve(record)}>直接通过</Button><Button type="link" size="small" icon={<ArrowRight size={13} />} onClick={() => onNavigate('initiation')}>查看详情</Button></Space> : <Button type="primary" size="small" icon={<ArrowRight size={13} />} onClick={() => onNavigate('initiation')}>{record.status === '审核不通过' ? '修改并重新提交' : '继续填写'}</Button> },
  ];
  const isPmo = role === 'PMO';
  return <div className="todo-page"><div className="todo-page-heading"><div><p className="eyebrow">MMOS 2.0 · 工作提醒</p><h1>待办列表</h1><p className="subtitle">{isPmo ? 'PMO 需要处理的项目立项申请会自动出现在这里。' : '这里显示当前项目经理需要补充或重新提交的申请。'}</p></div><div className="todo-role-chip"><UserRound size={14} /> 演示身份 <Select size="small" value={role} onChange={onRoleChange} options={[{ value: 'PMO', label: 'PMO · 林晓彤' }, { value: 'PM', label: 'PM · 王然' }]} /></div></div><div className="todo-stat-row"><Card bordered={false}><div className="todo-stat"><span className="todo-stat-icon"><ClipboardCheck size={17} /></span><span><small>{isPmo ? '待审核立项申请' : '我的待办申请'}</small><strong>{rows.length}</strong></span></div></Card><Card bordered={false}><div className="todo-stat"><span className="todo-stat-icon blue"><ShieldCheck size={17} /></span><span><small>处理权限</small><strong>{isPmo ? 'PMO' : 'PM'}</strong></span></div></Card></div><Card bordered={false} className="todo-work-card"><div className="todo-card-heading"><div><h2>{isPmo ? '立项申请待审核' : '我的项目待办'}</h2><p>{isPmo ? '可从列表直接通过，也可以进入立项申请详情查看完整字段后处理。' : '审核不通过的申请需要修改后重新提交，草稿可以继续填写。'}</p></div><Tag color={rows.length ? 'processing' : 'default'}>{rows.length ? `${rows.length} 条待处理` : '暂无待处理'}</Tag></div><Table rowKey="key" columns={columns} dataSource={rows} pagination={{ pageSize: 8, showSizeChanger: false }} scroll={{ x: 900 }} locale={{ emptyText: <Empty description={isPmo ? '当前没有待审核的立项申请' : '当前没有需要处理的项目待办'} /> }} /></Card></div>;
}
