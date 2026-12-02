import type { ReactNode } from 'react';
import type { TableColumnsType } from 'antd';
import { Tag } from 'antd';
import type { Row } from './api';
import { label } from './labels';

export function renderPersonnelIdentity(row: Row, showKind = false, name?: ReactNode, match?: ReactNode) {
  return (
    <>
      <strong>{name ?? row.name}</strong>
      {match}
      <small>{row.employee_no || '待核实'}{showKind && ` · ${label(row.kind)}`}</small>
    </>
  );
}

export const personnelColumn: TableColumnsType<Row>[number] = {
  title: '人员 / 工号',
  width: 150,
  render: (_, r) => renderPersonnelIdentity(r),
};
export const periodColumn: TableColumnsType<Row>[number] = {
  title: '项目 / 时段',
  width: 190,
  render: (_, r) => (
    <>
      {r.project_name}
      <small>{[r.starts_on, r.ends_on].filter(Boolean).join(' 至 ') || '—'}</small>
    </>
  ),
};
export const statusColumn: TableColumnsType<Row>[number] = {
  title: '状态',
  width: 120,
  render: (_, r) =>
    !r.status && !r.overdue ? (
      '—'
    ) : (
      <>
        {r.status && <Tag>{label(r.status)}</Tag>}
        {r.overdue && <Tag color="warning">{label('loan_overdue')}</Tag>}
      </>
    ),
};
export const requestColumns: TableColumnsType<Row> = [
  {
    ...personnelColumn,
    title: '人员 / 申请',
    render: (_, r) => renderPersonnelIdentity(r, true),
  },
  {
    title: '原 PM → 用人 PM',
    width: 170,
    render: (_, r) => `${r.original_pm_name || '待核实'} → ${r.manager_name || '待核实'}`,
  },
  periodColumn,
  statusColumn,
];
export const reviewColumns: TableColumnsType<Row> = [
  personnelColumn,
  { title: '核实原因', width: 210, render: (_, r) => label(r.reason) },
  periodColumn,
  statusColumn,
];
