import type { Schema } from '../features/projects/api';
/** Serialized synthetic HTTP DTO: every producer field is explicit. */
export const outputJobFixture: Schema['OutputJobOut'] = {
  id: 3, project_id: 12, actor_id: 2, actor_name: '测试PM', project_code: 'P12', project_name: '测试项目',
  trigger: 'MANUAL', status: 'PARTIAL', date_from: '2026-09-30', date_to: '2026-10-14',
  source_version: 1, logical_source_id: 'current', processed_count: 2, error_count: 1, updated_count: 1, deleted_count: 0,
  waiting_reason: '', next_retry_at: null, max_attempts: 4, retry_exhausted: false,
  error_message: '', error_code: '', deletion_status: 'PENDING_VERIFICATION', attempt: 1, version: 4,
  requested_at: '2026-10-14T10:00:00+08:00', started_at: '2026-10-14T10:00:01+08:00', finished_at: '2026-10-14T10:00:02+08:00',
  authority_mode: 'RECENT', dispatch_status: 'SENT', dispatch_attempt: 1, notification_status: 'SENT',
};
export const outputBackfillFixture: Schema['OutputBackfillTodoDetail'] = { routing_mode: 'LEGACY', assignment_version: 0, can_reassign: false,
  id: 5, application_id: 3, project_id: 12, quote_id: null, acceptance_id: null, output_request_id: 3,
  type: 'PROJECT_OUTPUT_BACKFILL', customer_name: '客户', initiator_name: 'PM', initiator_department_name: '部门',
  title: '历史补采审核', status: 'PENDING', round: 1, initiator_id: 2,
  created_at: '2026-10-14T10:00:00+08:00', handled_at: null, can_review: true,
  output_request: { ...outputJobFixture, project_name: '历史补采项目', date_from: '2026-09-01', date_to: '2026-09-03',
    trigger: 'BACKFILL', authority_mode: 'APPROVAL', status: 'PENDING_APPROVAL', source_version: 2,
    processed_count: 0, error_count: 0, updated_count: 0, deleted_count: 0, attempt: 0,
    started_at: null, finished_at: null, dispatch_status: 'PENDING', dispatch_attempt: 0, notification_status: 'PENDING' },
  submitted_snapshot: { project_id: 12, project_name: '历史补采项目', date_from: '2026-09-01', date_to: '2026-09-03', source_version: 2, reason: '补齐历史' },
};
export const outputNoticeFixture: Schema['OutputNoticeOut'] = {
  id: 1, can_view_task: true, created_at: '2026-10-14T10:00:00+08:00', read_at: null,
  summary: { job_id: 3, project_id: 12, project_code: 'P12', project_name: '部分完成项目', status: 'PARTIAL',
    date_from: '2026-10-01', date_to: '2026-10-14', processed_count: 2, error_count: 1, updated_count: 1, deleted_count: 0, error_code: '' },
};
