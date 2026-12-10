import { useMemo, useState, type ReactNode } from 'react';
import { Button, Empty, Modal, Tabs, Table } from 'antd';
import { useProjectTableDrag } from './useProjectTableDrag';
import { clickableRow } from '@mmos/ui';
import { group, hasPersonIdentity, personKey, moneyTotal, type LoadMoneyRows, type MoneyRow } from './personMoney';
import { PersonMoneyComparison } from './PersonMoneyComparison';
import { personCategoryTag } from './personCategoryTag';

export function PersonMoneyTable<T extends { position_name: string | null }>({ rows, metric, details, loadOther }: {
  loadOther?: LoadMoneyRows; rows: MoneyRow<T>[]; metric: '成本' | '产值'; details: (rows: T[]) => ReactNode;
}) {
  const [selected, setSelected] = useState<string>();
  const drag = useProjectTableDrag(true);
  const people = useMemo(() => [...group(rows, personKey).entries()].map(([key, lines]) => {
    lines.sort((a, b) => b.date.localeCompare(a.date) || b.id - a.id);
    const latest = lines[0];
    const positions = new Set(lines.map(row => row.source.position_name?.trim()).filter(Boolean));
    const employee = lines.map(row => row.employee?.trim()).find(Boolean) ?? '';
    const externalSubjectCode = lines.map(row => row.externalSubjectCode?.trim()).find(Boolean) ?? '';
    return { key, name: latest.name || '姓名待核对', employee: employee || externalSubjectCode, canCompare: lines.some(hasPersonIdentity),
      kind: latest.kind, position: [...positions].join('、') || '—',
      days: new Set(lines.map(row => row.date)).size, lines, amount: moneyTotal(lines).label };
  }).sort((a, b) => a.name.localeCompare(b.name, 'zh-CN')), [rows]);
  const person = people.find(item => item.key === selected);
  return <>
    <Table size="small" rowKey="key" dataSource={people} tableLayout="fixed" scroll={{ x: 760 }} pagination={{ pageSize: 20, hideOnSinglePage: true }}
      locale={{ emptyText: '所选期间暂无人员' + metric + '记录' }}
      onRow={row => clickableRow(() => setSelected(row.key))} columns={[
        { title: '姓名', width: '14%', render: (_, row) => <Button type="link" style={{ padding: 0 }} onClick={() => setSelected(row.key)}>{row.name}</Button> },
        { title: '员工编号', dataIndex: 'employee', width: '19%', render: value => value?.trim() || '未关联员工编号' },
        { title: '人员类型', dataIndex: 'kind', width: '13%', render: kind => personCategoryTag(kind) },
        { title: '岗位', dataIndex: 'position', width: '21%' },
        { title: '记录天数', dataIndex: 'days', width: '12%' },
        { title: '总' + metric + '（元）', dataIndex: 'amount', width: '21%', align: 'right' },
      ]} />
    {person && <Modal open centered width={metric === '成本' ? 1000 : 740} footer={null} title={person.name + ' · 每日' + metric}
      onCancel={() => setSelected(undefined)}>
      <Tabs aria-label="人员金额视图" defaultActiveKey="detail" items={[
        { key: 'detail', label: metric + '明细', children:
          <div className="person-money-scroll" tabIndex={0} role="region" aria-label={'逐条' + metric + '明细'} {...drag}>
            <div className={metric === '成本' ? 'person-cost-source' : 'person-value-source'}>
              {details(person.lines.map(row => row.source))}
            </div>
          </div> },
        { key: 'compare', label: '产值与成本对比', children: !person.canCompare ? <Empty description="未关联员工编号，无法匹配个人产值和成本" /> : loadOther
          ? <PersonMoneyComparison lines={person.lines} metric={metric} loadOther={loadOther} />
          : <Empty description={'当前可查看的数据缺少人员' + (metric === '成本' ? '产值' : '成本') + '明细，无法生成对比图'} /> },
      ]} />
    </Modal>}
  </>;
}
