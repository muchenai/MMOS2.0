import { OperationTimeline } from "../audit/BusinessAudit";
import { useCallback, useEffect, useRef } from 'react';
import { Alert, Button, Descriptions, Space, Tag, Timeline, Typography } from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { DATA_QUALITY_CASE_REASONS, ReconciliationEvidence } from './ReconciliationPanel';
import { schedulingApi, type Query, type Row } from './api';
import { caseDateSummary, inclusiveCalendarDays, label } from './labels';
import { displayActions } from './access';

const HIDDEN_TIMELINE_FIELDS = new Set([
  'version',
  'evidence_id',
  'management_period_version',
  'restoration_evidence_id',
]);
const TIMESTAMP_TIMELINE_FIELDS = new Set(['decided_at', 'confirmed_at']);
const ISO_DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

function formatTimelineValue(key: string, raw: string | undefined): string {
  if (!raw) return '';
  if (TIMESTAMP_TIMELINE_FIELDS.has(key) || ISO_DATETIME_RE.test(raw)) {
    return formatDateTime(raw);
  }
  return label(raw);
}

function buildTimelineDiffItems(entry: NonNullable<Row['timeline']>[number]) {
  const beforeMap = entry.before ?? {};
  const hasBefore = Object.keys(beforeMap).length > 0;
  const items: { key: string; label: string; children: string }[] = [];
  for (const [key, rawAfter] of Object.entries(entry.after ?? {})) {
    if (HIDDEN_TIMELINE_FIELDS.has(key)) continue;
    // 隐藏纯数字底层项目 ID（后端已同步返回可读项目名称 project_name）
    if (key === 'project_id' && /^\d+$/.test(String(rawAfter))) continue;
    const afterText = formatTimelineValue(key, rawAfter);
    if (!afterText) continue;
    const rawBefore = beforeMap[key];
    const beforeText = formatTimelineValue(key, rawBefore);
    if (hasBefore && beforeText && beforeText === afterText) continue;
    items.push({
      key,
      label: label(key),
      children: beforeText && beforeText !== afterText ? `${beforeText} → ${afterText}` : afterText,
    });
  }
  return items;
}
const outputStatus = {
  NEEDS_VERIFICATION: '待核实，当前可见范围内没有有效出勤证据',
  TARGET_ATTENDANCE: '目标项目有有效出勤',
  PROJECT_DIFFERENCE: '实际出勤项目与计划有差异，待核实',
  ACTUAL_ATTENDANCE: '有实际出勤，目标归属待核实',
};
export function SchedulingDetail({
  revision,
  query,
  rowKey,
  navigate,
  canReadPerson,
  act,
  onRetryNotice,
  retryingNoticeId,
  onDenied,
}: {
  revision?: number;
  query: Query;
  rowKey: string;
  navigate: (p: string) => void;
  canReadPerson: boolean;
  onDenied: (error: Error) => void;
  act: (a: string, rows: Row[]) => void;
  onRetryNotice?: (noticeId: number) => Promise<void>;
  retryingNoticeId?: number | null;
}) {
  const scope = useRef(rowKey.startsWith('g:') ? query : {
    view: query.view,
    project_id: query.project_id,
    case_id: query.case_id,
    arrangement_id: query.arrangement_id,
    digest_id: query.digest_id,
  });
  const state = useResource(
    useCallback((signal) => schedulingApi.rows({ ...scope.current, row_key: rowKey }, signal), [rowKey]),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true },
  );
  const { reload } = state;
  const lastRevision = useRef(revision);
  useEffect(() => {
    if (lastRevision.current === revision) return;
    lastRevision.current = revision;
    reload();
  }, [revision, reload]);
  useEffect(() => {
    if (state.error && 'status' in state.error && [401, 403].includes(Number(state.error.status))) onDenied(state.error);
  }, [state.error, onDenied]);
  const record = state.data?.items[0];
  if (!record)
    return (
      <ResourceState
        error={state.error ?? (state.data ? new Error('记录已更新，请刷新列表。') : undefined)}
        reload={state.reload}
      />
    );
  const grouped = record.case_parts?.length ? record.case_parts : undefined;
  const showDays = record.kind === 'SECONDMENT' || record.relation === 'BORROWED';
  const days = showDays ? inclusiveCalendarDays(record.starts_on, record.ends_on) : null;
  const planRange = [record.confirmed_plan_starts_on, record.confirmed_plan_ends_on].filter(Boolean).join(' 至 ');
  const statusLabel =
    query.view === 'history' && record.status === 'PENDING'
      ? '待投递'
      : record.kind === 'CASE' && record.reason === 'UNCOVERED' && record.status === 'OPEN'
        ? '待补办'
        : label(record.status) || '—';
  return (
    <>
      {state.error && (
        <Alert
          className="ps-refresh-banner"
          type="error"
          showIcon
          title={state.error.message}
          description={
            state.loadedAt
              ? `已保留上次成功数据，数据截至 ${formatDateTime(state.loadedAt.toISOString())}`
              : '已保留上次成功数据，请重试。'
          }
          action={<Button size="small" onClick={state.reload}>重试</Button>}
        />
      )}
      {record.arrangement_id && <OperationTimeline objectType="personnel_schedule" objectId={record.arrangement_id}/>}
      {record.overdue && (
        <Alert
          type="error"
          showIcon
          title={`短期使用超期未归还${record.overdue_days ? `（已超期 ${record.overdue_days} 天）` : ''}：到期不会自动结束，须由借入 PM 或其项目 PA 归还，归还前此人继续被占用。`}
        />
      )}
      {record.blocked_error_code && (
        <Alert
          type="warning"
          showIcon
          title={`调配生效已挂起：${label(record.blocked_error_code)}`}
        />
      )}
      <Descriptions
        column={1}
        items={[
          ['人员', record.name],
          ['员工编号', record.employee_no || '待核实'],
          ...(grouped ? [] : [['项目', record.project_name]]),
          ...(record.origin_project_name ? [['原项目', record.origin_project_name]] : []),
          ...(record.confirmed_plan_project_name
            ? [
                [
                  '已确认去向',
                  `${label(record.confirmed_plan_kind || '')} · ${record.confirmed_plan_project_name}${planRange ? `（${planRange}）` : ''}`,
                ],
              ]
            : []),
          ...(grouped ? [] : [
            [
              query.view === 'cases'
                ? '实际用人 PM'
                : query.view === 'intern' || query.view === 'rests'
                  ? '调休来源PM'
                  : '当前所属 PM',
              query.view === 'intern' && record.kind === 'LEAVE' && record.rest_mode !== 'PLANNED'
                ? `无所属PM（调休来源：${record.source_pm_name || record.manager_name || '未记录'}）`
                : record.manager_name ||
                    (query.view === 'cases' && DATA_QUALITY_CASE_REASONS.has(record.reason)
                      ? '待产出有效后核实'
                      : '未记录'),
            ],
          ]),
          ...(record.kind === 'LEAVE'
            ? [
                ['调休类型', label(record.rest_mode || 'DIRECT')],
                ...(record.resolution_kind ? [['结束方式', label(record.resolution_kind)]] : []),
              ]
            : []),
          ...(record.kind === 'SECONDMENT' && record.actual_returned_on
            ? [
                ['预计归还日期', record.planned_ends_on ?? record.ends_on],
                ['实际归还日期', record.actual_returned_on],
                ...(record.return_mode ? [['归还方式', label(record.return_mode)]] : []),
              ]
            : []),
          [query.view === 'roster' ? '预计释放' : '状态', statusLabel],
          ...(query.view === 'cases'
            ? [
                ['核实原因', label(record.reason_detail || record.reason)],
                [
                  '未解决明细',
                  record.unresolved_count
                    ? `${record.unresolved_count} 条${record.unresolved_hours ? ` · ${record.unresolved_hours} 小时` : ''}`
                    : '—',
                ],
              ]
            : []),
          ...(query.view === 'history'
            ? [
                ['实际办理人', record.actor_name || '—'],
                ['授权人', record.authorizer_name || '—'],
                ['接收对象', record.recipient_name || '—'],
                ...(record.notice_title ? [['通知内容', record.notice_title]] : []),
                ['本人投递次数', record.delivery_attempts ?? '—'],
                ...(record.notice_error_code ? [['失败原因', label(record.notice_error_code)]] : []),
              ]
            : []),
          ...(grouped
            ? [['待核实日期', caseDateSummary(grouped)]]
            : [['开始 / 生效日期', record.starts_on], ['截止日期', record.ends_on]]),
          ...(days !== null ? [['预计日历天数', `共 ${days} 天（含首尾日历日，仅作计划展示，不折算出勤工时）`]] : []),
          ...(record.decided_at ? [['真实审批时间', formatDateTime(record.decided_at)]] : []),
        ].map(([k, v]) => ({ key: String(k), label: k, children: v ?? '—' }))}
      />
      {record.output_check && (
        <p>
          生效日出勤核实 · {record.output_check.work_date} · {outputStatus[record.output_check.status]}
          {record.output_check.projects.length > 0 && (
            <> · 实际项目 {record.output_check.projects.map((p) => p.name).join('、')}</>
          )}
        </p>
      )}
      {record.kind === 'CASE' && <ReconciliationEvidence row={record} navigate={navigate} />}
      {!!record.timeline?.length && (
        <div className="ps-timeline-section">
          <h3>办理记录</h3>
          <Timeline
            className="ps-timeline"
            items={record.timeline.map((entry, i) => {
              const diffItems = buildTimelineDiffItems(entry);
              return {
                key: `${entry.recorded_at}-${entry.action}-${i}`,
                content: (
                  <div className="ps-timeline-card">
                    <div className="ps-timeline-card-head">
                      <Tag color="blue" style={{ marginInlineEnd: 0 }}>
                        {label(entry.action)}
                      </Tag>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {entry.actor_name || '系统'} · {formatDateTime(entry.recorded_at)}
                      </Typography.Text>
                    </div>
                    {diffItems.length > 0 && (
                      <Descriptions
                        column={1}
                        size="small"
                        className="ps-timeline-descriptions"
                        items={diffItems}
                      />
                    )}
                  </div>
                ),
              };
            })}
          />
        </div>
      )}
      <Space wrap>
        {canReadPerson && record.person_id && (
          <Button onClick={() => navigate(`/people/${record.person_id}`)}>人员主库详情</Button>
        )}
        {record.kind === 'CASE' && !!record.pending_request_ids?.length && (
          <Button
            onClick={() =>
              navigate(
                `/project-people?view=requests&arrangement_id=${record.pending_request_ids![0]}&project_id=${record.project_id}`,
              )
            }
          >
            查看已发起申请
          </Button>
        )}
        {displayActions(record.actions, query.view).map((a) =>
          a === 'retry_notice' && record.notice_id && onRetryNotice ? (
            <Button
              key={a}
              loading={retryingNoticeId === record.notice_id}
              onClick={() => void onRetryNotice(record.notice_id!)}
            >
              {label(a)}
            </Button>
          ) : (
            <Button key={a} onClick={() => act(a, [record])}>
              {label(a)}
            </Button>
          ),
        )}
      </Space>
    </>
  );
}
