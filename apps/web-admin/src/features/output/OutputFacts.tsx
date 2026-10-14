import { Button, Descriptions, Modal, Table, Tag } from 'antd';
import { useState } from 'react';
import type { OutputFact } from './api';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { outputColumns, outputValue } from "./presentation";
export function OutputFacts({ rows, count, page, onPage, currentSource, onPerson }: { rows: OutputFact[]; count: number; page: number; onPage: (page: number) => void; currentSource: string; onPerson?: (person: string) => void }) {
  const [selected, setSelected] = useState<OutputFact>();
  return <><Table rowKey="id" size="small" scroll={{ x: 1050 }} dataSource={rows} pagination={{ current: page, pageSize: 20, total: count, showSizeChanger: false, onChange: onPage }} columns={[
    { title: '日期', dataIndex: 'work_date' },
    { title: '姓名', render: (_, row) => row.record_kind === 'SUMMARY' ? <Tag>项目汇总</Tag> : onPerson ? <Button type="link" onClick={() => onPerson(row.person_key)}>{row.person_name || row.employee_no}</Button> : outputValue(row.person_name) },
    { title: '工号', dataIndex: 'employee_no', render: outputValue },
    { title: '人员类型', dataIndex: 'person_type', render: outputValue },
    { title: '工作类型', dataIndex: 'work_type', render: outputValue },
    { title: '产出量', render: (_, row) => outputValue(row.normalized_fields['产出量']) },
    { title: '有效产出量', render: (_, row) => outputValue(row.normalized_fields['有效产出量']) },
    { title: '确认状态', dataIndex: 'confirmation_status', render: value => <Tag>{outputValue(value)}</Tag> },
    { title: '来源', render: (_, row) => <Tag color={row.logical_source_id === currentSource ? 'blue' : 'default'}>{row.logical_source_id === currentSource ? '当前来源' : '历史来源'}</Tag> },
    { title: '更新时间', dataIndex: 'updated_at', render: formatDateTime },
    { title: '操作', render: (_, row) => <Button onClick={() => setSelected(row)}>全部字段</Button> },
  ]} />
  <Modal title="产出记录 · 全部字段" open={Boolean(selected)} onCancel={() => setSelected(undefined)} footer={null} destroyOnHidden width={720} style={{ maxWidth: 'calc(100vw - 32px)' }}>
    {selected && <Descriptions column={1} size="small" bordered items={outputColumns.map(key => ({ key, label: key, children: <span style={{ overflowWrap: 'anywhere' }}>{outputValue(selected.normalized_fields[key])}</span> }))} />}
  </Modal></>;
}
