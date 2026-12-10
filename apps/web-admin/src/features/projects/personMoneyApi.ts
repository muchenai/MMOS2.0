import dayjs from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { amountAllowed, quoteAllowed } from '../operations/amountVisibility';
import { reportApi } from '../operations/reportApi';
import { previewApi } from '../operations/previewApi';
import { ApiError, result, type Schema } from './api';
import type { MoneyRow } from './personMoney';

export type CostQuery = { date_from?: string; date_to?: string; offset: number; limit: number };
export type ValueSource = Schema['OperatingCalculationRow'] & { method: string };

function weekLines(report: Schema['OperatingReportOut'] | Schema['OperatingUnsubmittedOut'], from?: string, to?: string) {
  const detail = report.calculation_detail;
  if (!amountAllowed(report, 'value') || !amountAllowed(detail, 'value') || !quoteAllowed(report) || !quoteAllowed(detail)) throw new ApiError(403, '无权查看产值计算明细');
  return { checkedQuantity: 'checked_quantity' in report ? report.checked_quantity : null, pricingMethod: detail?.pricing_method,
    rows: detail?.rows.filter(row => (!from || row.date >= from) && (!to || row.date <= to)) ?? [] };
}

export async function readPersonValues(projectId: number, from: string, to: string, signal: AbortSignal) {
  const start = dayjs(from);
  const weeks: string[] = [];
  for (let week = start.subtract((start.day() + 2) % 7, 'day'); week.format('YYYY-MM-DD') <= to; week = week.add(1, 'week')) {
    if (weeks.length >= 13) throw new Error('所选期间超过 13 个业务周，请缩小日期范围后查看人员明细');
    weeks.push(week.format('YYYY-MM-DD'));
  }
  const saved = new Map<string, number>();
  let offset = 0;
  while (true) {
    const page = await reportApi.list({ project_id: projectId, start: from, end: to, limit: 100, offset }, signal);
    for (const report of page.items) if (report.project_id === projectId) saved.set(report.week_start, report.id);
    offset += page.items.length;
    if (offset >= page.total) break;
    if (!page.items.length) throw new Error('周报列表已更新，请重试');
  }
  const rows: MoneyRow<ValueSource>[] = [];
  let adjusted = 0;
  let unavailable = 0;
  for (let index = 0; index < weeks.length; index += 3) {
    const reports = await Promise.all(weeks.slice(index, index + 3).map(week => {
      const id = saved.get(week);
      return id != null ? reportApi.detail(id, signal) : previewApi.detail(projectId, week, signal);
    }));
    for (const report of reports) {
      const detail = weekLines(report, from, to);
      if (detail.checkedQuantity != null && String(detail.checkedQuantity).trim() !== '') adjusted++;
      const calculation = report.calculation_detail;
      if (!calculation || calculation.status === 'UNAVAILABLE' || (!calculation.rows.length && report.output_value != null && Number(report.output_value) !== 0)) unavailable++;
      for (const row of detail.rows) rows.push({
        id: row.source_id, name: row.person_name, employee: row.employee_no,
        externalSubjectId: row.external_subject_id ?? null,
        externalSubjectCode: row.external_subject_code ?? null,
        kind: row.source_kind, date: row.date, amount: row.value, source: { ...row, method: detail.pricingMethod ?? '' },
      });
    }
  }
  return { rows, adjusted, unavailable };
}

export async function readPersonCosts(projectId: number, query: CostQuery, data: Schema['ProjectCostProfitOut'], signal: AbortSignal) {
  if (data.row_count > 2000) throw new Error('所选期间超过 2,000 条成本记录，请缩小日期范围后查看人员明细');
  const lines = [...data.rows];
  for (let offset = data.rows.length; offset < data.row_count; offset += 100) {
    const page = await result(erpApi.GET('/api/v1/annotation-projects/projects/{project_id}/cost-profit', {
      params: { path: { project_id: projectId }, query: { ...query, offset, limit: 100 } }, signal,
    }));
    if (!page.can_view_details || !amountAllowed(page, 'cost')) throw new ApiError(403, '无权查看人员成本明细');
    if (page.row_count !== data.row_count || page.date_from !== data.date_from || page.date_to !== data.date_to) throw new Error('期间成本明细已更新，请刷新页面');
    lines.push(...page.rows);
  }
  if (new Set(lines.map(row => row.id)).size !== data.row_count || lines.length !== data.row_count) throw new Error('成本明细数量有变，请刷新页面');
  return lines.map(row => ({
    id: row.id, name: row.person_name, employee: row.employee_no,
    externalSubjectId: row.external_subject_id ?? null,
    externalSubjectCode: row.external_subject_code ?? null,
    kind: row.source_kind, date: row.work_date, amount: row.amount, source: row,
  }));
}
