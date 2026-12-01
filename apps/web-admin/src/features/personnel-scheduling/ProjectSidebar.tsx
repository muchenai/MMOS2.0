import { Button } from 'antd';
import type { Project, Row, View } from './api';
import type { Operation } from './SchedulingActionModal';
import { displayActions, eligibleTarget } from './access';
import { dragActions, isPoolView } from './viewConfig';

export type ProjectScope = number | 'published' | undefined;

/** 左侧项目栏：按项目筛选，也是拖拽人员的落点。 */
export function ProjectSidebar({
  view,
  projects,
  scope,
  select,
  drag,
  clearDrag,
  open,
}: {
  view: View;
  projects: Project[];
  scope: ProjectScope;
  select: (scope?: number | 'published') => void;
  drag: Row[];
  clearDrag: () => void;
  open: (op: Operation) => void;
}) {
  const pool = isPoolView(view);
  const dragAction = dragActions[view];
  const canDrop = (p: Project) =>
    !!dragAction &&
    drag.length > 0 &&
    drag.every((r) => displayActions(r.actions, view).includes(dragAction)) &&
    eligibleTarget(p, dragAction, drag);
  // 需求 10.1 左侧只列未结束项目；经链接选中的已结束项目保留并标注，避免当前筛选无处可见。
  const listed = projects.filter((p) => p.current || p.id === scope);
  const hasDragTarget = dragAction && listed.some((p) => eligibleTarget(p, dragAction, []));
  const heading = pool ? '目标项目' : '当前身份项目';
  return (
    <aside className="ps-projects" aria-label={heading}>
      <div className="ps-project-heading">
        <h3>{heading}</h3>
        <p>当前身份可查看的未结束项目</p>
        {hasDragTarget && <p>拖入人员后填写办理日期</p>}
      </div>
      <Button type={scope === undefined ? 'primary' : 'text'} aria-pressed={scope === undefined} onClick={() => select()}>
        全部项目
      </Button>
      {view === 'roster' && (
        <Button
          type={scope === 'published' ? 'primary' : 'text'}
          aria-pressed={scope === 'published'}
          onClick={() => select('published')}
        >
          已设预计释放
        </Button>
      )}
      {listed.map((p) => (
        <Button
          key={p.id}
          className="ps-project-button"
          type={scope === p.id ? 'primary' : 'text'}
          aria-pressed={scope === p.id}
          onClick={() => select(p.id)}
          onDragOver={(e) => {
            if (canDrop(p)) e.preventDefault();
          }}
          onDrop={(e) => {
            e.preventDefault();
            if (dragAction && canDrop(p)) open({ action: dragAction, rows: drag, target: p.id });
            clearDrag();
          }}
        >
          <span className="ps-project-name">{p.name}</span>
          <span className="ps-project-meta">
            {p.project_code || '编号待核实'}
            {p.pm_name && ` · PM ${p.pm_name}`}
            {!p.current && ' · 已结束'}
          </span>
        </Button>
      ))}
    </aside>
  );
}
