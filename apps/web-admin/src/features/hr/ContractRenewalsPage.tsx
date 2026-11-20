import { EntityListPage, FilterPanel } from '@mmos/ui';
import { DatePicker, Empty, Input, Select, Table, Tabs } from 'antd';

const columns = [
  { key: 'person', title: '人员', width: 150 },
  { key: 'originalExpiry', title: '原合同到期', width: 160 },
  { key: 'renewalPeriod', title: '续签期限', width: 190 },
  { key: 'progress', title: '当前进度', width: 140 },
  { key: 'assignee', title: '待处理人', width: 140 },
  { key: 'actions', title: '操作', width: 100 },
];

function RenewalList() {
  return <>
    <FilterPanel>
      <Input disabled aria-label="姓名或员工编号" placeholder="姓名或员工编号" />
      <Select disabled aria-label="办理状态" placeholder="办理状态" style={{ minWidth: 140 }} />
      <DatePicker.RangePicker disabled placeholder={['原合同到期起', '原合同到期止']} />
    </FilterPanel>
    <Table bordered size="small" dataSource={[]} columns={columns} pagination={false} scroll={{ x: 880 }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="续签数据待接入" /> }} />
  </>;
}

export default function ContractRenewalsPage() {
  return <EntityListPage title="续签管理">
    <Tabs defaultActiveKey="intern" destroyOnHidden items={[
      { key: 'intern', label: '实习生续签', children: <RenewalList /> },
      { key: 'full-time', label: '全职员工续签', children: <RenewalList /> },
    ]} />
  </EntityListPage>;
}
