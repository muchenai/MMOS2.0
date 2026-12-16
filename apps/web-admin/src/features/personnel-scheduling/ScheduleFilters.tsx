import { useState } from 'react';
import type { ReactNode } from 'react';
import { Button, DatePicker, Input, Modal, Select, Tag } from 'antd';
import dayjs from 'dayjs';
import type { Project, Query, View } from './api';
import { choices, dateTitles, isListView, pmTitle, statusOptions, statusTitle } from './viewConfig';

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

function FilterField({ title, wide, children }: { title: string; wide?: boolean; children: ReactNode }) {
  return (
    <div className={wide ? 'ps-filter ps-filter-wide' : 'ps-filter'}>
      <span className="ps-filter-title">{title}</span>
      {children}
    </div>
  );
}

export function ScheduleFilters({
  view,
  filters,
  status,
  update,
  reset,
  managers,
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
  projects: Project[];
  project?: number;
  selectProject: (project?: number) => void;
  showProject: boolean;
}) {
  const [batch, setBatch] = useState<string | null>(null);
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
  const poolSearch = view === 'intern' || view === 'fulltime';
  const pm = pmTitle(view);
  const scopedProject = list && project !== undefined ? projects.find((p) => p.id === project) : undefined;
  const applyDateDraft = (nextFrom?: string, nextTo?: string) => {
    if (!nextFrom && !nextTo) {
      setDateDraftState({ committedFrom: undefined, committedTo: undefined, from: undefined, to: undefined, error: '' });
      if (filters.starts_from || filters.starts_to) update({ starts_from: undefined, starts_to: undefined });
      return;
    }
    if (!nextFrom || !nextTo) {
      setDateDraftState({ committedFrom, committedTo, from: nextFrom, to: nextTo, error: '请同时选择起始与结束日期' });
      return;
    }
    if (nextTo < nextFrom) {
      setDateDraftState({ committedFrom, committedTo, from: nextFrom, to: nextTo, error: '结束日期不能早于开始日期，请修正' });
      return;
    }
    setDateDraftState({ committedFrom: nextFrom, committedTo: nextTo, from: nextFrom, to: nextTo, error: '' });
    update({ starts_from: nextFrom, starts_to: nextTo });
  };
  const resetAll = () => {
    setDateDraftState({ committedFrom: undefined, committedTo: undefined, from: undefined, to: undefined, error: '' });
    reset();
  };
  return (
    <>
      <div className="ps-filters" role="group" aria-label="筛选条件">
        <FilterField title="人员搜索" wide>
          <div className="ps-search">
            <Input
              allowClear
              aria-label={poolSearch ? '搜索姓名、员工编号或工作经历' : '搜索姓名或员工编号'}
              placeholder={poolSearch ? '姓名、员工编号或工作经历' : '姓名或员工编号'}
              value={filters.search ?? ''}
              onChange={(e) => update({ search: e.target.value })}
            />
            <Button onClick={() => setBatch(filters.search ?? '')}>批量搜索</Button>
          </div>
        </FilterField>
        {list && (
          <FilterField title="项目搜索">
            <Input
              allowClear
              aria-label="搜索项目名称或项目编号"
              placeholder="项目名称或项目编号"
              value={filters.project_search ?? ''}
              onChange={(e) => update({ project_search: e.target.value || undefined })}
            />
          </FilterField>
        )}
        <FilterField title={statusTitle(view)}>
          <Select
            aria-label="状态筛选"
            allowClear
            placeholder="全部状态"
            options={choices(statusOptions[view]).map((o) =>
              view === 'history' && o.value === 'PENDING' ? { ...o, label: '待投递' } : o,
            )}
            value={status}
            onChange={(next) => update({ status: next })}
          />
        </FilterField>
        {view === 'roster' && (
          <>
            <FilterField title="人员类型">
              <Select
                allowClear
                aria-label="人员类型"
                placeholder="全部类型"
                options={choices(['FULL_TIME', 'INTERN'])}
                value={filters.classification}
                onChange={(classification) => update({ classification })}
              />
            </FilterField>
            <FilterField title="人员归属">
              <Select
                allowClear
                aria-label="人员归属"
                placeholder="全部归属"
                options={choices(['OWN', 'BORROWED'])}
                value={filters.relation}
                onChange={(relation) => update({ relation })}
              />
            </FilterField>
          </>
        )}
        {list && (
          <FilterField title={pm}>
            <Select
              allowClear
              showSearch={{ optionFilterProp: 'label' }}
              aria-label={`筛选${pm}`}
              placeholder="全部 PM"
              options={managers.map((m) => ({ value: m.id, label: m.name }))}
              value={filters.manager_id}
              onChange={(manager_id) => update({ manager_id })}
            />
          </FilterField>
        )}
        {view === 'fulltime' && (
          <FilterField title="可用时间">
            <Select
              allowClear
              placeholder="全部时间"
              aria-label="可用时间"
              options={[
                { value: 'now', label: '今日及以前' },
                { value: 'future', label: '未来可用' },
              ]}
              value={filters.availability}
              onChange={(availability) => update({ availability })}
            />
          </FilterField>
        )}
        {showProject && (
          <FilterField title="项目">
            <Select
              allowClear
              showSearch={{
                optionFilterProp: 'label',
                filterOption: (input, option) => {
                  const needle = input.trim().toLowerCase();
                  if (!needle) return true;
                  return String(option?.label ?? '').toLowerCase().includes(needle);
                },
              }}
              placeholder="全部项目（可搜名称或编号）"
              aria-label="项目筛选"
              options={projectOptions(projects)}
              value={project}
              onChange={selectProject}
            />
          </FilterField>
        )}
        {view !== 'history' && (
          <FilterField title={dateTitles[view]} wide>
            <div className="ps-date-range" role="group" aria-label={dateTitles[view]}>
              <DatePicker
                value={dateDraft.from ? dayjs(dateDraft.from) : null}
                aria-label={`${dateTitles[view]}起始日期`}
                placeholder="起始日期"
                status={dateError ? 'error' : undefined}
                onChange={(_, text) => applyDateDraft(typeof text === 'string' && text ? text : undefined, dateDraft.to)}
              />
              <span className="ps-date-sep" aria-hidden="true">至</span>
              <DatePicker
                value={dateDraft.to ? dayjs(dateDraft.to) : null}
                aria-label={`${dateTitles[view]}结束日期`}
                placeholder="结束日期"
                status={dateError ? 'error' : undefined}
                onChange={(_, text) => applyDateDraft(dateDraft.from, typeof text === 'string' && text ? text : undefined)}
              />
            </div>
            {dateError && <span className="ps-date-error" role="alert">{dateError}</span>}
          </FilterField>
        )}
        <div className="ps-filter-footer">
          <Button type="link" onClick={resetAll}>
            重置筛选
          </Button>
          {list && project !== undefined && (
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
          {list && <p className="ps-note">能力标签、学历及专业：来源待接入。</p>}
        </div>
      </div>
      <Modal
        title="批量搜索姓名或员工编号"
        open={batch !== null}
        onCancel={() => setBatch(null)}
        onOk={() => {
          update({ search: batch ?? '' });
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
