import type { ReactNode } from 'react';
import type { TableColumnsType } from 'antd';
import { Tag } from 'antd';
import type { Row } from './api';
import { caseDateSummary, inclusiveCalendarDays, label } from './labels';
import { DATA_QUALITY_CASE_REASONS } from './ReconciliationPanel';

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
  width: 295,
  render: (_, r) => {
    if (r.case_parts?.length) {
      const projects = new Map(r.case_parts.map((part) => [part.project_id, part.project_name]));
      return (
        <>
          {[...projects.values()].join('、')}
          <small>{caseDateSummary(r.case_parts)}</small>
        </>
      );
    }
    const showDays =
      r.kind === 'SECONDMENT' ||
      r.relation === 'BORROWED' ||
      (r.kind === 'LEAVE' && r.rest_mode === 'PLANNED');
    const days = showDays ? inclusiveCalendarDays(r.starts_on, r.ends_on) : null;
    const range = [r.starts_on, r.ends_on].filter(Boolean).join(' 至 ');
    const planRange = [r.confirmed_plan_starts_on, r.confirmed_plan_ends_on].filter(Boolean).join(' 至 ');
    const planDays =
      r.confirmed_plan_kind === 'SECONDMENT'
        ? inclusiveCalendarDays(r.confirmed_plan_starts_on, r.confirmed_plan_ends_on)
        : null;
    const projectLine =
      r.relation === 'BORROWED' && r.origin_project_name
        ? `${r.origin_project_name} → ${r.project_name}`
        : r.project_name;
    return (
      <>
        {projectLine}
        {r.project_code && <small>{r.project_code}</small>}
        <small>
          {range || '—'}
          {days !== null && `（预计 ${days} 天）`}
        </small>
        {r.kind === 'SECONDMENT' && r.actual_returned_on && (
          <small className="ps-return-note">
            <span>预计归还 {r.planned_ends_on || r.ends_on || '—'}</span>
            {' · '}
            <span style={{ whiteSpace: 'nowrap' }}>
              实际归还 {r.actual_returned_on}
              {r.return_mode ? `（${label(r.return_mode)}）` : ''}
            </span>
          </small>
        )}
        {r.confirmed_plan_project_name && r.relation !== 'BORROWED' && (
          <small>
            已确认去向（{label(r.confirmed_plan_kind || '')}）：{r.confirmed_plan_project_name}
            {planRange && ` · ${planRange}`}
            {planDays !== null && `（预计 ${planDays} 天）`}
          </small>
        )}
      </>
    );
  },
};
export const statusColumn: TableColumnsType<Row>[number] = {
  title: '状态',
  width: 135,
  render: (_, r) => {
    if (!r.status && !r.overdue && !r.blocked_error_code) return '—';
    const statusText =
      r.kind === 'CASE' && r.reason === 'UNCOVERED' && r.status === 'OPEN'
        ? '待补办'
        : label(r.status);
    const statusColor =
      r.kind === 'CASE' && r.reason === 'UNCOVERED' && r.status === 'OPEN'
        ? 'orange'
        : r.kind === 'CASE' && r.status === 'PENDING_CONFIRMATION'
          ? 'processing'
          : undefined;
    return (
      <>
        {r.kind === 'LEAVE' && (
          <Tag color={r.rest_mode === 'PLANNED' ? 'cyan' : undefined}>
            {label(r.rest_mode || 'DIRECT')}
          </Tag>
        )}
        {r.status && <Tag color={statusColor}>{statusText}</Tag>}
        {r.overdue && (
          <Tag color="error">
            {r.overdue_days ? `超期未归还（超期 ${r.overdue_days} 天）` : label('loan_overdue')}
          </Tag>
        )}
        {r.blocked_error_code && (
          <Tag color="warning">生效挂起：{label(r.blocked_error_code)}</Tag>
        )}
        {r.kind === 'LEAVE' && r.resolution_kind && <small>{label(r.resolution_kind)}</small>}
        {(r.kind === 'PERSON' || r.kind === 'RELEASE') && r.confirmed_plan_status && r.relation !== 'BORROWED' && (
          <Tag color="blue">{label(r.confirmed_plan_status)}</Tag>
        )}
        {r.kind === 'CASE' && r.status === 'PENDING_CONFIRMATION' && !!r.pending_request_ids?.length && (
          <small>已关联申请 #{r.pending_request_ids.join('、#')}</small>
        )}
      </>
    );
  },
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
  { title: '核实原因', width: 185, render: (_, r) => label(r.reason_detail || r.reason) },
  {
    title: '实际用人 PM',
    width: 120,
    render: (_, r) => {
      if (r.case_parts?.length) {
        const managers = new Map(r.case_parts.map((part) => [part.manager_id, part.manager_name || '待核实']));
        return [...managers.values()].join('、');
      }
      return r.manager_name || (DATA_QUALITY_CASE_REASONS.has(r.reason) ? '待产出有效后核实' : '待核实');
    },
  },
  periodColumn,
  {
    title: '未解决明细数',
    width: 130,
    render: (_, r) =>
      r.unresolved_count
        ? `${r.unresolved_count} 条${r.unresolved_hours ? ` · ${r.unresolved_hours} 小时` : ''}`
        : '—',
  },
  statusColumn,
];
