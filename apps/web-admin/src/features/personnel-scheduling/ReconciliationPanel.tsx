import { Alert, Button, Space, Table, Typography } from 'antd';
import type { Row } from './api';

export const DATA_QUALITY_CASE_REASONS = new Set([
  'UNCONFIRMED',
  'SOURCE_INACTIVE',
  'SOURCE_UNVERIFIED',
  'ZERO_HOURS',
  'MISSING_HOURS',
  'NEGATIVE_HOURS',
  'IDENTITY_UNVERIFIED',
  'FUTURE_ATTENDANCE',
  'WITHDRAWN',
]);

type CaseGuidance = {
  type: 'info' | 'warning';
  title: string;
  outputActionLabel?: string;
};

function caseGuidance(reason: string): CaseGuidance | null {
  switch (reason) {
    case 'CROSS_PROJECT_HOURS':
      return {
        type: 'info',
        title: '跨项目当日总工时超过 8 小时，请核对本项目出勤。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'IDENTITY_UNVERIFIED':
      return {
        type: 'warning',
        title: '人员身份或工号未匹配人员主库：系统已保留原始来源记录，不凭姓名猜测也不派发给任意 PM。',
        outputActionLabel: '查看产出同步诊断',
      };
    case 'UNCONFIRMED':
      return {
        type: 'warning',
        title:
          '该条产出尚未标记为“已确认”（或飞书源表缺少“确认状态”列），不能在此直接补办。请前往项目产出配置与源表确认并重新同步，系统将自动复核关闭。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'SOURCE_INACTIVE':
      return {
        type: 'warning',
        title:
          '该条记录来自已停用或已更换的历史产出来源，仅保留核实留痕，不能在此直接补办。如需核对或维护数据源，请前往项目产出页。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'SOURCE_UNVERIFIED':
      return {
        type: 'warning',
        title:
          '该条产出同步记录来源未核实，请前往项目产出页检查同步状态并重新同步，系统将自动复核关闭。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'ZERO_HOURS':
    case 'MISSING_HOURS':
    case 'NEGATIVE_HOURS':
      return {
        type: 'warning',
        title:
          '该条产出缺少大于 0 的有效出勤工时，不触发自动恢复，也不能在此直接补办。请前往项目产出源表修正工时并重新同步，系统将自动复核关闭。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'FUTURE_ATTENDANCE':
      return {
        type: 'info',
        title: '该条出勤日期晚于今天，将在业务日期到达或源表修正并重新同步后自动复核。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'WITHDRAWN':
      return {
        type: 'info',
        title: '该条产出记录已从上游数据源撤回，当前仅保留核实留痕，无需在此补办。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'SETTLEMENT_EXCEEDS_ATTENDANCE':
      return {
        type: 'warning',
        title: '项目结算工时大于出勤工时，请前往项目产出页核对工时记录并重新同步。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'OUTPUT_WITHOUT_CLOCKIN':
      return {
        type: 'warning',
        title: '当日有有效产出但无飞书打卡记录，请核实出勤或前往项目产出页复核当日工时。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'CLOCKIN_WITHOUT_OUTPUT':
      return {
        type: 'warning',
        title: '当日有飞书打卡但未同步到有效产出，请核实工作记录并前往项目产出页检查同步结果。',
        outputActionLabel: '前往项目产出配置与同步',
      };
    case 'CLASSIFICATION_UNVERIFIED':
      return {
        type: 'warning',
        title:
          '人员在业务日期的员工类型待核实（未映射为全职或实习生），请先在人员主库核实员工类型后再进行调配核对。',
      };
    case 'PROJECT_PM_UNVERIFIED':
      return {
        type: 'warning',
        title:
          '该项目在业务日期缺少已核实的项目 PM 期间基线，当前无法自动判定归属或直接补办，请先由 PMO / 管理员完成项目 PM 期间基线确认。',
      };
    case 'MANAGEMENT_UNVERIFIED':
      return {
        type: 'warning',
        title:
          '该人员在业务日期缺少已核实的管理 PM 期间基线，当前无法直接发起跨 PM 补办，请先由 PM / PMO 完成初始在项名单归属确认。',
      };
    default:
      return null;
  }
}

export function ReconciliationEvidence({ row, navigate }: { row: Row; navigate?: (path: string) => void }) {
  const guidance = caseGuidance(row.reason);
  const projects = new Map<number, NonNullable<Row['case_parts']>>();
  for (const part of row.case_parts ?? []) {
    const parts = projects.get(part.project_id);
    if (parts) parts.push(part);
    else projects.set(part.project_id, [part]);
  }
  const clockIn = row.reason === 'CLOCKIN_WITHOUT_OUTPUT';
  return (
    <>
      {guidance && (
        <Alert
          type={guidance.type}
          showIcon
          title={guidance.title}
          action={
            !projects.size && guidance.outputActionLabel && navigate && row.project_id ? (
              <Button size="small" onClick={() => navigate(`/outputs/projects/${row.project_id}`)}>
                {guidance.outputActionLabel}
              </Button>
            ) : undefined
          }
        />
      )}
      {projects.size ? [...projects].map(([projectId, parts]) => {
        const { project_name, project_code } = parts[0];
        parts.sort((a, b) => a.work_dates[0].localeCompare(b.work_dates[0]));
        return (
          <section key={projectId} aria-label={project_name}>
            <Space wrap>
              <h3>{project_name}</h3>
              <Typography.Text type="secondary">{project_code}</Typography.Text>
              {navigate && (
                <Button type="link" size="small" onClick={() => navigate(`/outputs/projects/${projectId}`)}>
                  项目产出
                </Button>
              )}
            </Space>
            {parts.map((part) => {
              const href = `/project-people?case_id=${part.case_id}&project_id=${projectId}`;
              return (
                <div key={part.case_id}>
                  <Typography.Link href={href} onClick={(event) => {
                    if (!navigate || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                    event.preventDefault();
                    navigate(href);
                  }}>核实单 #{part.case_id}</Typography.Link>
                  {' · PM '}{part.manager_name || '待核实'} · {part.work_dates.join('、')}
                </div>
              );
            })}
            <EvidenceTable details={parts.flatMap((part) => part.details)} clockIn={clockIn} />
          </section>
        );
      }) : <EvidenceTable details={row.details} clockIn={clockIn} />}
    </>
  );
}

function formatWorkHours(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return num.toFixed(2).replace(/\.?0+$/, '') || '0';
}

function EvidenceTable({ details, clockIn }: { details: Row['details']; clockIn: boolean }) {
  return (
    <Table
      rowKey="evidence_id"
      size="small"
      pagination={false}
      scroll={{ x: 580 }}
      dataSource={details}
      columns={[
        { title: '业务日期', dataIndex: 'work_date', width: 112 },
        {
          title: clockIn ? '打卡时长' : '本项目工时',
          dataIndex: 'attendance_hours',
          width: 108,
          render: (value: string | number | null | undefined) => formatWorkHours(value),
        },
        { title: '来源工号', width: 120, render: (_, r) => r.source_employee_no || '—' },
        {
          title: '上次工时',
          width: 110,
          render: (_, r) =>
            r.previous_hours != null && r.previous_hours !== ''
              ? formatWorkHours(r.previous_hours)
              : '—',
        },
        {
          title: '复核状态',
          width: 130,
          render: (_, r) =>
            r.current_reason === 'SUPERSEDED'
              ? '已被更正替代'
              : r.resolved
                ? '已解决'
                : r.pending
                  ? '已提交待原 PM 确认'
                  : '待复核',
        },
      ]}
    />
  );
}
