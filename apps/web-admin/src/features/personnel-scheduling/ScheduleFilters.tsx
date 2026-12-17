import { useMemo, useState } from 'react';
import { DownOutlined, SearchOutlined, UpOutlined } from '@ant-design/icons';
import { Button, DatePicker, Input, Modal, Select, Space, Tag } from 'antd';
import dayjs from 'dayjs';
import type { Project, Query, View } from './api';
import { label } from './labels';
import {
  choices,
  dateTitles,
  isListView,
  isPoolView,
  pmTitle,
  standardEducations,
  statusOptions,
  statusTitle,
} from './viewConfig';

function formatProjectLabel(p: Project) {
  return p.project_code ? `${p.name} · ${p.project_code}` : p.name;
}

/** 普通选项只列未结束项目；已结束项目单独成组，仅用于查历史记录。 */
function projectOptions(projects: Project[]) {
  const option = (p: Project) => ({ value: p.id, label: formatProjectLabel(p) });
  const current = projects.filter((p) => p.current).map(option);
  const ended = projects.filter((p) => !p.current).map(option);
  return ended.length ? [...current, { label: '已结束项目', options: ended }] : current;
}

function countSearchTerms(raw?: string) {
  if (!raw) return 0;
  return raw.split(/[\s,，;；、]+/).filter(Boolean).length;
}

const AVAILABILITY_LABELS: Record<string, string> = {
  now: '今日及以前',
  future: '未来可用',
};

export function ScheduleFilters({
  view,
  filters,
  status,
  update,
  reset,
  managers,
  educationOptions = [],
  abilityTagOptions = [],
  projects,
  project,
  selectProject,
  showProject,
}: {
  view: View;
  filters: Partial<Query>;
  status?: string;
  update: (patch: Partial<Query>) => void;
  reset: () => void;
  managers: { id: number; name: string }[];
  educationOptions?: string[];
  abilityTagOptions?: string[];
  projects: Project[];
  project?: number;
  selectProject: (project?: number) => void;
  showProject: boolean;
}) {
  const [batch, setBatch] = useState<string | null>(null);
  // 「可用人员」默认展开全部筛选；「在项人员」默认收起进“更多筛选”。
  const [expandedState, setExpandedState] = useState<{ view: View; open: boolean }>(() => ({
    view,
    open: isPoolView(view),
  }));
  const expanded = expandedState.view === view ? expandedState.open : isPoolView(view);

  const committedFrom = filters.starts_from ?? undefined;
  const committedTo = filters.starts_to ?? undefined;
  const [dateDraftState, setDateDraftState] = useState<{
    committedFrom?: string;
    committedTo?: string;
    from?: string;
    to?: string;
    error: string;
  }>({
    committedFrom,
    committedTo,
    from: committedFrom,
    to: committedTo,
    error: '',
  });
  const dateSynced =
    dateDraftState.committedFrom === committedFrom &&
    dateDraftState.committedTo === committedTo;
  const dateDraft = dateSynced
    ? { from: dateDraftState.from, to: dateDraftState.to }
    : { from: committedFrom, to: committedTo };
  const dateError = dateSynced ? dateDraftState.error : '';

  const list = isListView(view);
  const poolSearch = isPoolView(view);
  const pm = pmTitle(view);
  const scopedProject =
    list && project !== undefined ? projects.find((p) => p.id === project) : undefined;
  const batchCount = countSearchTerms(filters.search);

  const mergedEducationOptions = useMemo(() => {
    const base = educationOptions.length ? educationOptions : standardEducations;
    const unique = [...new Set([...base, ...(filters.educations ?? [])])];
    return unique.map((value) => ({ value, label: value }));
  }, [educationOptions, filters.educations]);

  const mergedAbilityOptions = useMemo(() => {
    const unique = [...new Set([...abilityTagOptions, ...(filters.ability_tags ?? [])])];
    return unique.map((value) => ({ value, label: value }));
  }, [abilityTagOptions, filters.ability_tags]);

  const clearDates = () => {
    setDateDraftState({
      committedFrom: undefined,
      committedTo: undefined,
      from: undefined,
      to: undefined,
      error: '',
    });
    if (filters.starts_from || filters.starts_to) {
      update({ starts_from: undefined, starts_to: undefined });
    }
  };

  const applyDateDraft = (nextFrom?: string, nextTo?: string) => {
    if (!nextFrom && !nextTo) {
      clearDates();
      return;
    }
    if (!nextFrom || !nextTo) {
      setDateDraftState({
        committedFrom,
        committedTo,
        from: nextFrom,
        to: nextTo,
        error: '请同时选择起始与结束日期',
      });
      return;
    }
    if (nextTo < nextFrom) {
      setDateDraftState({
        committedFrom,
        committedTo,
        from: nextFrom,
        to: nextTo,
        error: '结束日期不能早于开始日期，请修正',
      });
      return;
    }
    setDateDraftState({
      committedFrom: nextFrom,
      committedTo: nextTo,
      from: nextFrom,
      to: nextTo,
      error: '',
    });
    update({ starts_from: nextFrom, starts_to: nextTo });
  };

  const resetAll = () => {
    setDateDraftState({
      committedFrom: undefined,
      committedTo: undefined,
      from: undefined,
      to: undefined,
      error: '',
    });
    reset();
  };

  const advancedChips: { key: string; text: string; clear: () => void }[] = [];
  if (list) {
    if (filters.ability_tags?.length) {
      advancedChips.push({
        key: 'ability_tags',
        text: `能力标签：${filters.ability_tags.join('、')}`,
        clear: () => update({ ability_tags: undefined }),
      });
    }
    if (filters.educations?.length) {
      advancedChips.push({
        key: 'educations',
        text: `学历：${filters.educations.join('、')}`,
        clear: () => update({ educations: undefined }),
      });
    }
    if (filters.major) {
      advancedChips.push({
        key: 'major',
        text: `专业：${filters.major}`,
        clear: () => update({ major: undefined }),
      });
    }
    if (view === 'roster' && filters.classification) {
      advancedChips.push({
        key: 'classification',
        text: `类型：${label(filters.classification)}`,
        clear: () => update({ classification: undefined }),
      });
    }
    if (view === 'roster' && filters.relation) {
      advancedChips.push({
        key: 'relation',
        text: `归属：${label(filters.relation)}`,
        clear: () => update({ relation: undefined }),
      });
    }
    if (view === 'fulltime' && filters.availability) {
      advancedChips.push({
        key: 'availability',
        text: `可用时间：${AVAILABILITY_LABELS[filters.availability] ?? filters.availability}`,
        clear: () => update({ availability: undefined }),
      });
    }
    if (filters.starts_from && filters.starts_to) {
      advancedChips.push({
        key: 'dates',
        text: `${dateTitles[view]}：${filters.starts_from} 至 ${filters.starts_to}`,
        clear: clearDates,
      });
    }
  }

  const advancedCount = advancedChips.length;
  const hasAnyFilter = Boolean(
    filters.search ||
      filters.project_search ||
      status ||
      filters.manager_id !== undefined ||
      project !== undefined ||
      advancedCount > 0 ||
      filters.starts_from ||
      filters.starts_to ||
      dateDraft.from ||
      dateDraft.to ||
      dateError,
  );

  const renderDateRange = () => {
    if (view === 'history') return null;
    const title = dateTitles[view];
    return (
      <div className="ps-ctl ps-ctl-dates" role="group" aria-label={title}>
        <Space.Compact block className="ps-date-compact">
          <DatePicker
            value={dateDraft.from ? dayjs(dateDraft.from) : null}
            aria-label={`${title}起始日期`}
            placeholder={`${title}起`}
            status={dateError ? 'error' : undefined}
            onChange={(_, text) =>
              applyDateDraft(typeof text === 'string' && text ? text : undefined, dateDraft.to)
            }
          />
          <DatePicker
            value={dateDraft.to ? dayjs(dateDraft.to) : null}
            aria-label={`${title}结束日期`}
            placeholder="结束日期"
            status={dateError ? 'error' : undefined}
            onChange={(_, text) =>
              applyDateDraft(
                dateDraft.from,
                typeof text === 'string' && text ? text : undefined,
              )
            }
          />
        </Space.Compact>
        {dateError && (
          <span className="ps-date-error" role="alert">
            {dateError}
          </span>
        )}
      </div>
    );
  };

  const showScopedProjectTag = list && project !== undefined;
  const showCollapsedChips = list && !expanded && advancedChips.length > 0;

  return (
    <>
      <div className="ps-filters" role="group" aria-label="筛选条件">
        <div className="ps-filter-row">
          <Space.Compact className="ps-ctl ps-ctl-search">
            <Input
              allowClear
              prefix={<SearchOutlined />}
              aria-label={poolSearch ? '搜索姓名、员工编号或工作经历' : '搜索姓名或员工编号'}
              placeholder={poolSearch ? '姓名、员工编号或工作经历' : '姓名或员工编号'}
              value={filters.search ?? ''}
              onChange={(e) => update({ search: e.target.value || undefined })}
            />
            <Button aria-label="批量搜索" onClick={() => setBatch(filters.search ?? '')}>
              {batchCount > 1 ? `批量(${batchCount})` : '批量'}
            </Button>
          </Space.Compact>

          {list && (
            <Input
              className="ps-ctl ps-ctl-project"
              allowClear
              aria-label="搜索项目名称或项目编号"
              placeholder="项目名称或编号"
              value={filters.project_search ?? ''}
              onChange={(e) => update({ project_search: e.target.value || undefined })}
            />
          )}

          {showProject && (
            <Select
              className="ps-ctl ps-ctl-project-select"
              allowClear
              showSearch={{
                optionFilterProp: 'label',
                filterOption: (input, option) => {
                  const needle = input.trim().toLowerCase();
                  if (!needle) return true;
                  return String(option?.label ?? '').toLowerCase().includes(needle);
                },
              }}
              placeholder="项目：全部（可搜名称或编号）"
              aria-label="项目筛选"
              options={projectOptions(projects)}
              value={project}
              onChange={selectProject}
            />
          )}

          <Select
            className="ps-ctl ps-ctl-status"
            aria-label="状态筛选"
            allowClear
            placeholder={`${statusTitle(view)}：全部`}
            options={choices(statusOptions[view]).map((o) =>
              view === 'history' && o.value === 'PENDING' ? { ...o, label: '待投递' } : o,
            )}
            value={status}
            onChange={(next) => update({ status: next })}
          />

          {list && (
            <Select
              className="ps-ctl ps-ctl-pm"
              allowClear
              showSearch={{ optionFilterProp: 'label' }}
              aria-label={`筛选${pm}`}
              placeholder={`${pm}：全部`}
              options={managers.map((m) => ({ value: m.id, label: m.name }))}
              value={filters.manager_id}
              onChange={(manager_id) => update({ manager_id })}
            />
          )}

          {!list && renderDateRange()}

          {(list || hasAnyFilter) && (
            <div className="ps-toolbar-actions">
              {list && (
                <Button
                  type={advancedCount > 0 && !expanded ? 'primary' : 'default'}
                  ghost={advancedCount > 0 && !expanded}
                  aria-expanded={expanded}
                  onClick={() => setExpandedState({ view, open: !expanded })}
                >
                  {expanded
                    ? advancedCount > 0
                      ? `收起筛选 (${advancedCount})`
                      : '收起筛选'
                    : advancedCount > 0
                      ? `更多筛选 (${advancedCount})`
                      : '更多筛选'}
                  {expanded ? (
                    <UpOutlined aria-hidden="true" />
                  ) : (
                    <DownOutlined aria-hidden="true" />
                  )}
                </Button>
              )}
              {hasAnyFilter && (
                <Button type="link" className="ps-reset-btn" onClick={resetAll}>
                  重置筛选
                </Button>
              )}
            </div>
          )}
        </div>

        {list && expanded && (
          <div className="ps-filter-row ps-filter-row-advanced">
            <Select
              className="ps-ctl ps-ctl-tags"
              mode="multiple"
              maxTagCount="responsive"
              allowClear
              showSearch={{ optionFilterProp: 'label' }}
              aria-label="能力标签筛选"
              placeholder="能力标签（任一）"
              options={mergedAbilityOptions}
              value={filters.ability_tags ?? []}
              onChange={(next) => update({ ability_tags: next.length ? next : undefined })}
            />
            <Select
              className="ps-ctl ps-ctl-edu"
              mode="multiple"
              maxTagCount="responsive"
              allowClear
              aria-label="学历筛选"
              placeholder="学历：全部"
              options={mergedEducationOptions}
              value={filters.educations ?? []}
              onChange={(next) => update({ educations: next.length ? next : undefined })}
            />
            <Input
              className="ps-ctl ps-ctl-major"
              allowClear
              aria-label="专业筛选"
              placeholder="专业关键词"
              value={filters.major ?? ''}
              onChange={(e) => update({ major: e.target.value || undefined })}
            />
            {view === 'roster' && (
              <>
                <Select
                  className="ps-ctl ps-ctl-short"
                  allowClear
                  aria-label="人员类型"
                  placeholder="人员类型：全部"
                  options={choices(['FULL_TIME', 'INTERN'])}
                  value={filters.classification}
                  onChange={(classification) => update({ classification })}
                />
                <Select
                  className="ps-ctl ps-ctl-short"
                  allowClear
                  aria-label="人员归属"
                  placeholder="人员归属：全部"
                  options={choices(['OWN', 'BORROWED'])}
                  value={filters.relation}
                  onChange={(relation) => update({ relation })}
                />
              </>
            )}
            {view === 'fulltime' && (
              <Select
                className="ps-ctl ps-ctl-short"
                allowClear
                placeholder="可用时间：全部"
                aria-label="可用时间"
                options={[
                  { value: 'now', label: '今日及以前' },
                  { value: 'future', label: '未来可用' },
                ]}
                value={filters.availability}
                onChange={(availability) => update({ availability })}
              />
            )}
            {renderDateRange()}
          </div>
        )}

        {(showScopedProjectTag || showCollapsedChips) && (
          <div className="ps-active-tags">
            {showScopedProjectTag && (
              <Tag
                color="blue"
                closable
                onClose={(e) => {
                  e.preventDefault();
                  selectProject(undefined);
                }}
              >
                限定项目：
                {scopedProject
                  ? `${formatProjectLabel(scopedProject)}${scopedProject.current ? '' : '（已结束）'}`
                  : `#${project}`}
              </Tag>
            )}
            {showCollapsedChips &&
              advancedChips.map((chip) => (
                <Tag
                  key={chip.key}
                  color="geekblue"
                  closable
                  onClose={(e) => {
                    e.preventDefault();
                    chip.clear();
                  }}
                >
                  {chip.text}
                </Tag>
              ))}
          </div>
        )}
      </div>

      <Modal
        title="批量搜索姓名或员工编号"
        open={batch !== null}
        onCancel={() => setBatch(null)}
        onOk={() => {
          update({ search: (batch ?? '').trim() || undefined });
          setBatch(null);
        }}
        okText="应用搜索"
      >
        <Input.TextArea
          aria-label="批量搜索内容"
          rows={5}
          value={batch ?? ''}
          placeholder="每行一项，也可用空格或逗号分隔"
          onChange={(e) => setBatch(e.target.value)}
        />
      </Modal>
    </>
  );
}
