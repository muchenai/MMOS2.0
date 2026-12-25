import type { TableColumnsType } from 'antd';
import type { Row } from './api';
import { label } from './labels';
import { personnelColumn, statusColumn } from './SchedulingRequests';

const openLeave = (row: Row) => row.kind === 'LEAVE' && ['PENDING', 'CONFIRMED', 'ACTIVE'].includes(row.status);

export const restColumns: TableColumnsType<Row> = [
  personnelColumn,
  {
    title: '调休记录',
    width: 135,
    render: (_, r) => {
      const modeText =
        r.kind === 'LEAVE'
          ? label(r.rest_mode || r.rest_summary?.rest_mode || 'DIRECT')
          : r.kind === 'SECONDMENT'
            ? label('PLANNED_REST_BORROW')
            : label(r.kind);
      return (
        <>
          {modeText}
          {r.resolution_kind && <small>{label(r.resolution_kind)}</small>}
        </>
      );
    },
  },
  {
    title: '原开始日期',
    width: 135,
    render: (_, r) => (
      <>
        {r.rest_summary?.starts_on || '待核实'}
        {r.rest_summary?.planned_ends_on && <small>预计至 {r.rest_summary.planned_ends_on}</small>}
      </>
    ),
  },
  {
    title: '恢复日期',
    width: 140,
    render: (_, r) => {
      const rest = r.rest_summary;
      if (rest?.restored_on) return `实际 ${rest.restored_on}`;
      if (rest?.planned_resume_on) return `计划 ${rest.planned_resume_on}`;
      if (r.status === 'CANCELLED') return '—';
      return rest && openLeave(r) ? '待安排' : '待核实';
    },
  },
  {
    title: '调休日数（恢复日不计）',
    width: 190,
    render: (_, r) => {
      const rest = r.rest_summary;
      if (rest?.rest_days != null) return `${rest.restored_on ? '实际' : '计划'} ${rest.rest_days} 天`;
      if (r.status === 'CANCELLED') return '—';
      return rest && openLeave(r) ? '期间未结束' : '待核实';
    },
  },
  {
    title: '调休来源PM',
    width: 115,
    render: (_, r) =>
      r.rest_summary?.source_pm_name || r.rest_summary?.original_pm_name || '未记录',
  },
  {
    title: '接收安排',
    width: 175,
    render: (_, r) => {
      if (r.kind === 'EXTRACT' && r.status === 'CANCELLED') return '提取已取消';
      const rest = r.rest_summary;
      if (rest?.receiver_project_name || rest?.receiver_pm_name) {
        return <>{rest.receiver_project_name || '项目待核实'}<small>{rest.receiver_pm_name || '接收 PM 待核实'}</small></>;
      }
      return rest && openLeave(r) && !rest.restored_on && !rest.planned_resume_on ? '未提取' : '接收方待核实';
    },
  },
  statusColumn,
];
