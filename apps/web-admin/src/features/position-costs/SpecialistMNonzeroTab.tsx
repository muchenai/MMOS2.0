import { useCallback, useState } from 'react';
import { Alert, Button, Input, Space, Table, Tag, Typography, type TableColumnsType } from 'antd';
import { FilterPanel } from '@mmos/ui';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { formatPayItem } from '../payroll/presentation';
import {
  costGradeCenterApi,
  formatMoneyDisplay,
  type SpecialistMNonzeroItemOut,
} from './costGradeCenterApi';

export function SpecialistMNonzeroTab({
  navigate,
}: {
  navigate?: (path: string) => void;
}) {
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);

  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        costGradeCenterApi.specialistMNonzero({ search, page, limit: 20 }, signal),
      [search, page],
    ),
    { refreshOnPermissionsChanged: true },
  );

  const columns: TableColumnsType<SpecialistMNonzeroItemOut> = [
    { title: '工号', dataIndex: 'employee_no', width: 120, fixed: 'left', render: v => v || '—' },
    { title: '姓名', dataIndex: 'person_name', width: 110, fixed: 'left' },
    { title: '所属部门', dataIndex: 'department_name', width: 160, ellipsis: true, render: v => v || '—' },
    { title: '当前岗位', dataIndex: 'position_name', width: 180, ellipsis: true, render: v => v || '—' },
    {
      title: '当前成本级别',
      dataIndex: 'current_label',
      width: 125,
      render: (val: string) => (val ? <Tag color="cyan">{val}</Tag> : <Tag color="warning">待补标签</Tag>),
    },
    {
      title: '基础底薪 P',
      key: 'p',
      width: 135,
      align: 'right',
      render: (_, row) => formatPayItem(row.p_amount, row.p_unit),
    },
    {
      title: '能力补贴 A',
      key: 'a',
      width: 135,
      align: 'right',
      render: (_, row) => formatPayItem(row.a_amount, row.a_unit),
    },
    {
      title: '管理补贴 M（复核项）',
      key: 'm',
      width: 160,
      align: 'right',
      render: (_, row) => (
        <Tag color="gold" style={{ fontWeight: 600 }}>
          {formatPayItem(row.m_amount, row.m_unit)}
        </Tag>
      ),
    },
    {
      title: '定级基数 (P+A+M)',
      dataIndex: 'salary_basis',
      width: 145,
      align: 'right',
      render: (v: string | null | undefined) => (v ? `${formatMoneyDisplay(v)} 元` : '—'),
    },
    {
      title: '薪资版本 / 生效日',
      key: 'version',
      width: 155,
      render: (_, row) => `v${row.version_no}（${row.version_effective_from}）`,
    },
    {
      title: '操作',
      key: 'actions',
      width: 120,
      fixed: 'right',
      render: (_, row) =>
        navigate ? (
          <Button
            type="link"
            size="small"
            onClick={() =>
              navigate(
                `/payroll/profiles?search=${encodeURIComponent(row.employee_no || row.person_name)}`,
              )
            }
          >
            去薪资档案核实
          </Button>
        ) : (
          '—'
        ),
    },
  ];

  return (
    <Space orientation="vertical" size={14} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        title="专员岗管理补贴 M ≠ 0 非阻断复核提示"
        description="以下交付部门人员当前走 L0–L8 专业序列区间定级，但其最新生效薪资版本包含大于 0 的管理补贴 M（已照常计入 P+A+M 定级）。请核实其是否应转项目管理岗（PM/PA/QA）或调整补贴归类；变更生效后将自动移出本清单。"
      />

      <FilterPanel>
        <Input.Search
          allowClear
          style={{ width: 260 }}
          aria-label="搜索专员复核人员"
          placeholder="搜索员工姓名或工号"
          value={searchInput}
          onChange={e => setSearchInput(e.target.value)}
          onSearch={val => {
            setSearch(val.trim());
            setPage(1);
          }}
        />
        {state.data && (
          <Typography.Text type="secondary">统计月份：{state.data.month}</Typography.Text>
        )}
        <Button onClick={state.reload}>刷新</Button>
      </FilterPanel>

      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<SpecialistMNonzeroItemOut>
          rowKey="person_id"
          bordered
          size="small"
          loading={state.loading}
          dataSource={state.data.items}
          scroll={{ x: 1580 }}
          locale={{ emptyText: '当前无专员岗 M≠0 待复核人员' }}
          columns={columns}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.total,
            showSizeChanger: false,
            showTotal: total => `共 ${total} 人待复核`,
            onChange: setPage,
          }}
        />
      )}
    </Space>
  );
}
