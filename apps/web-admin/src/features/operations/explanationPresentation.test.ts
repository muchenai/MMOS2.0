import { expect, it } from 'vitest';
import { explanationJobs, groupReasons, type ExplanationReason } from './explanationPresentation';

function reason(code: string, jobId: number | null = null): ExplanationReason {
  return { code, message: code, count: 1, dates: [], records: [], record_count: 0, records_note: '', job_id: jobId, job_status: 'FAILED', can_view_job: true, job_errors: [] };
}
it('does not conflate different jobs or failures with no proven task identity', () => {
  const groups = groupReasons([
    reason('incomplete:output_date_coverage', 1), reason('incomplete:latest_output_sync', 1),
    reason('incomplete:latest_output_sync', 2), reason('incomplete:output_date_coverage'), reason('incomplete:latest_output_sync'),
  ]);
  expect(groups.map(group => group.reasons.length)).toEqual([2, 1, 1, 1]);
});
it('retains independent configuration reasons and unknown codes in grouped details', () => {
  const source = [reason('missing:configured_output_source'), reason('missing:approved_quote'), reason('missing:formula_unit_price'), reason('new:unrecognized')];
  const snapshot = structuredClone(source);
  const groups = groupReasons(source);
  expect(groups.map(group => group.topic)).toEqual(['source', 'pricing', 'other']);
  expect(groups.flatMap(group => group.reasons).map(item => item.code)).toEqual(source.map(item => item.code));
  expect(groups.find(group => group.topic === 'pricing')?.title).toBe('缺少有效报价；缺少计算单价');
  expect(source).toEqual(snapshot);
});
it('deduplicates task-wide counts and fails closed when task permission differs', () => {
  const first = { ...reason('incomplete:output_date_coverage', 1), job_errors: [{ code: 'missing_project_name', count: 7 }] };
  const jobs = explanationJobs([first, { ...first, code: 'incomplete:latest_output_sync', can_view_job: false }]);
  expect(jobs).toHaveLength(1);
  expect(jobs[0].errors.get('missing_project_name')).toBe(7);
  expect(jobs[0].canView).toBe(false);
});
