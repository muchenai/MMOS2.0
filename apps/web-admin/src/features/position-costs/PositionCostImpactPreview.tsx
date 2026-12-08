import { canReadField } from "../../shared/finance/fieldAccess";
const Table = financeTable("position_cost");
import { financeTable } from "../../shared/finance/FinanceTable";
import { Alert, } from 'antd';
import type { Schema } from '../projects/api';
import { errorLabel, operationLabel } from './labels';
type Snapshot = Schema['PositionCostSnapshot'];
function applicable(rows: Snapshot[], month: string | null): Snapshot | undefined {
  return rows.filter(row => !row.deleted_at && row.month != null && month != null && row.month <= month).sort((a, b) => (b.month ?? "").localeCompare(a.month ?? ""))[0];
}
function value(row: Snapshot | undefined, month: string | null): string {
  if (!row) return '缺失';
  if (!canReadField(row.field_access, 'daily_cost')) return '无权限';
  const amount = row.daily_cost ?? '缺失';
  return row.month != null && month != null && row.month < month ? `${amount}（沿用 ${row.month}）` : amount;
}
export function PositionCostImpactPreview({ preview, names = {} }: { preview: Schema['PositionCostBatchPreviewOut']; names?: Record<number, string> }) {
  return <div aria-label="影响预览">{preview.groups.map(group => {
    const selected = preview.commands.filter(command => command.position_id === group.position_id).map(command => command.month);
    const nextRestores = selected.flatMap(month => {
      const next = group.after.filter(row => !row.deleted_at && row.month != null && month != null && row.month > month).sort((a, b) => (a.month ?? "").localeCompare(b.month ?? ""))[0];
      return next?.change_kind === 'RESTORE' ? [next.month] : [];
    });
    const boundaries = [...new Set([...selected, ...nextRestores, ...group.after.filter(row => row.change_kind === 'RESTORE' && !row.deleted_at && !group.before.some(old => old.month === row.month && old.daily_cost === row.daily_cost && !old.deleted_at)).map(row => row.month), ...group.before.filter(row => !row.deleted_at && !group.after.some(next => next.month === row.month && !next.deleted_at)).map(row => row.month)])].sort();
    const rows = boundaries.map(month => ({ field_access: group.field_access, month, before: applicable(group.before, month), after: applicable(group.after, month), explicitAfter: group.after.find(item => item.month === month && !item.deleted_at) }));
    const name = names[group.position_id ?? 0] ?? group.after[0]?.position_name ?? group.before[0]?.position_name ?? `岗位 ${group.position_id}`;
    if (group.error) {
      return <section key={group.position_id}>
        <h3>{name}</h3>
        <Alert type="error" title={errorLabel(group.error)} />
      </section>;
    }
    return <section key={group.position_id}>
      <h3>{name}</h3>
      {group.impact && <p>影响项目 {group.impact.affected_project_count}，已保存周报 {group.impact.saved_report_count}，未提交周 {group.impact.unsubmitted_week_count}，来源阻塞 {group.impact.blocked_source_count}</p>}
      <p>影响区间：{group.intervals.length ? group.intervals.map(interval => `${canReadField(interval.field_access, 'interval_start') ? interval.start ?? '—' : '无权限'} 至 ${canReadField(interval.field_access, 'interval_end') ? interval.end ?? '以后' : '无权限'}（不含结束日）`).join('；') : '无数值影响'}</p>
      <Table rowKey="month" size="small" pagination={false} scroll={{ x: 480 }} dataSource={rows} columns={[
        { title: '适用月份', dataIndex: 'month' },
        { title: '调整前', render: (_, row) => value(row.before, row.month) },
        { title: '调整后', render: (_, row) => value(row.after, row.month) },
        { title: '说明', render: (_, row) => {
          if (row.explicitAfter?.restores_month) return `恢复 ${row.explicitAfter.restores_month} 前的标准`;
          if (row.explicitAfter?.change_kind) return operationLabel(row.explicitAfter.change_kind);
          const command = preview.commands.find(item => item.position_id === group.position_id && item.month === row.month);
          if (command?.operation === 'DELETE' || (row.before && !row.after)) return operationLabel('DELETE');
          return '—';
        } },
      ]} />
    </section>;
  })}</div>;
}
