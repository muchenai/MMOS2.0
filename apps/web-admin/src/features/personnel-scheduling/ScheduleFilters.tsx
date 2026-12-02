import { useState } from 'react';
import type { ReactNode } from 'react';
import { Button, DatePicker, Input, Modal, Select } from 'antd';
import dayjs from 'dayjs';
import type { Project, Query, View } from './api';
import { choices, dateTitles, isListView, pmTitle, statusOptions, statusTitle } from './viewConfig';

/** 普通选项只列未结束项目；已结束项目单独成组，仅用于查历史记录。 */
function projectOptions(projects: Project[]) {
  const option = (p: Project) => ({ value: p.id, label: p.name });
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
  clearShortcut,
}: {
  view: View;
  filters: Partial<Query>;
  /** 生效中的状态筛选，含“已设预计释放”快捷入口带来的 PUBLISHED。 */
  status?: string;
  update: (patch: Partial<Query>) => void;
  reset: () => void;
  managers: { id: number; name: string }[];
  projects: Project[];
  project?: number;
  selectProject: (project?: number) => void;
  showProject: boolean;
  clearShortcut: () => void;
}) {
  const [batch, setBatch] = useState<string | null>(null);
  const list = isListView(view);
  const poolSearch = view === 'intern' || view === 'fulltime';
  const pm = pmTitle(view);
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
        <FilterField title={statusTitle(view)}>
          <Select
            aria-label="状态筛选"
            allowClear
            placeholder="全部状态"
            options={choices(statusOptions[view]).map((o) =>
              view === 'history' && o.value === 'PENDING' ? { ...o, label: '待投递' } : o,
            )}
            value={status}
            onChange={(next) => {
              clearShortcut();
              update({ status: next });
            }}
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
              placeholder="全部项目"
              aria-label="项目筛选"
              options={projectOptions(projects)}
              value={project}
              onChange={selectProject}
            />
          </FilterField>
        )}
        {view !== 'history' && (
          <FilterField title={dateTitles[view]} wide>
            <DatePicker.RangePicker
              value={
                filters.starts_from && filters.starts_to ? [dayjs(filters.starts_from), dayjs(filters.starts_to)] : null
              }
              aria-label={dateTitles[view]}
              placeholder={['起始日期', '结束日期']}
              onChange={(_, d) => update({ starts_from: d[0] || undefined, starts_to: d[1] || undefined })}
            />
          </FilterField>
        )}
        <div className="ps-filter-footer">
          <Button type="link" onClick={reset}>
            重置筛选
          </Button>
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
