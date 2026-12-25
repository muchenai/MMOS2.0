import { Tag, Tooltip } from 'antd';
import type { TableColumnsType } from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import type { Row, View } from './api';
import { label } from './labels';
import { personnelColumn, periodColumn, requestColumns, reviewColumns, statusColumn } from './SchedulingRequests';
import { restColumns } from './InternRestRecords';

export const standardEducations = ['大专', '成人本科', '本科', '硕士研究生', '博士研究生'] as const;

/** 每个视图的标题、列、筛选与可办理动作集中在这里，页面组件只按 view 取用。 */
export const titles: Record<View, string> = {
  roster: '在项人员',
  fulltime: '选择可用人员',
  intern: '选择可用人员',
  requests: '长期 / 短期使用申请',
  rests: '调休记录',
  cases: '产出核实与补办',
  history: '通知与日志',
};

export function renderAbilityTagsCell(tags: string[] | undefined, activeTags?: string[] | null) {
  if (!tags?.length) return '—';
  const activeSet = new Set((activeTags ?? []).map((t) => t.toLowerCase()));
  const ordered = activeSet.size
    ? [
        ...tags.filter((t) => activeSet.has(t.toLowerCase())),
        ...tags.filter((t) => !activeSet.has(t.toLowerCase())),
      ]
    : tags;
  const visible = ordered.slice(0, 2);
  const extraCount = ordered.length - visible.length;
  return (
    <div className="ps-ability-tags">
      {visible.map((tag) => (
        <Tag key={tag} color={activeSet.has(tag.toLowerCase()) ? 'blue' : undefined}>
          {tag}
        </Tag>
      ))}
      {extraCount > 0 && (
        <Tooltip title={ordered.join('、')}>
          <Tag>+{extraCount}</Tag>
        </Tooltip>
      )}
    </div>
  );
}

const educationMajorColumn: TableColumnsType<Row>[number] = {
  title: '学历 / 专业',
  width: 155,
  render: (_, r) => {
    if (!r.education && !r.major) return '—';
    return (
      <>
        {r.education || '—'}
        {r.major && (
          <Tooltip title={r.major}>
            <small className="ps-major-text">{r.major}</small>
          </Tooltip>
        )}
      </>
    );
  },
};

export const abilityTagsColumnKey = 'ability_tags';

const abilityTagsColumn: TableColumnsType<Row>[number] = {
  key: abilityTagsColumnKey,
  title: '能力标签',
  width: 185,
  render: (_, r) => renderAbilityTagsCell(r.ability_tags),
};

const listColumns: TableColumnsType<Row> = [
  personnelColumn,
  {
    title: '人员类型',
    width: 125,
    render: (_, r) => (
      <>
        {label(r.classification)}
        {r.classification_reason && <small>{label(r.classification_reason)}</small>}
        {r.relation === 'BORROWED' && <small>{label('BORROWED')}</small>}
      </>
    ),
  },
  educationMajorColumn,
  abilityTagsColumn,
  periodColumn,
  {
    title: '当前所属 PM',
    width: 155,
    render: (_, r) => {
      if (r.kind === 'LEAVE' && r.rest_mode !== 'PLANNED') {
        const sourcePm = r.source_pm_name || r.manager_name || '未记录';
        return (
          <>
            无所属PM
            <small>调休来源：{sourcePm}</small>
          </>
        );
      }
      if (r.kind === 'LEAVE' && r.rest_mode === 'PLANNED') {
        return (
          <>
            {r.manager_name || '未记录'}
            <small>预计调休保留归属</small>
          </>
        );
      }
      return r.manager_name || '未记录';
    },
  },
  statusColumn,
];
// 在项人员的状态列是全职人员的预计释放安排，和筛选标题一致。
const rosterColumns: TableColumnsType<Row> = [...listColumns.slice(0, -1), { ...statusColumn, title: '预计释放' }];
const logs: TableColumnsType<Row> = [
  personnelColumn,
  {
    title: '业务动作',
    dataIndex: 'kind',
    width: 210,
    render: (value: string, r) => (
      <>
        {label(value)}
        {r.notice_title && <small>{r.notice_title}</small>}
      </>
    ),
  },
  { title: '项目', dataIndex: 'project_name', width: 170, render: (value: string | null | undefined) => value || '—' },
  { title: '实际办理人', dataIndex: 'actor_name', width: 130, render: (value: string | null | undefined) => value || '—' },
  { title: '授权人', dataIndex: 'authorizer_name', width: 105, render: (value: string | null | undefined) => value || '—' },
  { title: '代表 PM', dataIndex: 'manager_name', width: 100, render: (value: string | null | undefined) => value || '—' },
  { title: '接收对象', width: 100, render: (_, r) => r.recipient_name || '—' },
  { title: '记录时间', dataIndex: 'recorded_at', width: 165, render: (value: string) => formatDateTime(value) },
  {
    title: '本人投递',
    width: 130,
    render: (_, r) => (
      <>
        {r.status === 'PENDING' ? '待投递' : label(r.status) || '—'}
        {r.notice_error_code && <small>失败原因：{label(r.notice_error_code)}</small>}
      </>
    ),
  },
  { title: '投递次数', dataIndex: 'delivery_attempts', width: 90, render: (value: number | null | undefined) => value ?? '—' },
];

export const viewColumns: Record<View, TableColumnsType<Row>> = {
  roster: rosterColumns,
  fulltime: listColumns,
  intern: listColumns,
  requests: requestColumns,
  rests: restColumns,
  cases: reviewColumns,
  history: logs,
};

const recordStatuses = ['PENDING', 'CONFIRMED', 'ACTIVE', 'REJECTED', 'CANCELLED', 'RETURNED', 'ENDED', 'CLAIMED', 'RESTORED'];
export const statusOptions: Record<View, string[]> = {
  roster: ['PUBLISHED', 'UNPUBLISHED'],
  fulltime: ['PUBLISHED'],
  intern: ['CONFIRMED', 'ACTIVE', 'CLAIMED'],
  requests: recordStatuses,
  rests: recordStatuses,
  cases: ['OPEN', 'PENDING_CONFIRMATION'],
  history: ['PENDING', 'SENT', 'FAILED', 'CANCELLED', 'NO_DELIVERY'],
};
export const statusTitle = (view: View) =>
  view === 'roster' ? '预计释放' : view === 'intern' ? '调休状态' : '状态';
export const pmTitle = (view: View) => (view === 'intern' ? '调休来源PM' : '当前所属 PM');
export const choices = (values: string[]) => values.map((value) => ({ value, label: label(value) }));
export const dateTitles: Record<Exclude<View, 'history'>, string> = {
  roster: '预计可用日期',
  fulltime: '预计可用日期',
  intern: '调休开始日期',
  requests: '申请计划开始日期',
  rests: '调休 / 提取开始日期',
  cases: '核实期间起始日期',
};
/** 批量按钮常驻显示所需的项目授权。 */
export const batchGrants: Partial<Record<View, Record<string, string>>> = {
  roster: { publish: 'release', rest: 'leave', withdraw: 'release' },
  fulltime: { pick: 'request', withdraw: 'release' },
  intern: { claim: 'extract', borrow_rest: 'request' },
  requests: { decide_transfer: 'confirm', decide_loan: 'confirm' },
};
export const isListView = (view: View) => view === 'roster' || view === 'intern' || view === 'fulltime';
export const isPoolView = (view: View) => view === 'intern' || view === 'fulltime';
