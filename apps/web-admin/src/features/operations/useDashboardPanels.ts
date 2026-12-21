import { useLayoutEffect, useMemo, useState } from 'react';
import type { Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { dashboardApi, type DashboardReadQuery } from './dashboardApi';
import { isOperatingAuthorityError } from './useOperatingResource';

type PanelData = {
  global: Pick<Schema['OperatingDashboardOut'], 'summary' | 'periods'>;
  trend: Schema['OperatingTrendOut'];
  comparison: Schema['OperatingComparisonOut'];
  margin_comparison: Schema['OperatingComparisonOut'];
};
type Panel = keyof PanelData;
type Chart = Exclude<Panel, 'global'>;
type Resource<T> = { key?: string; data?: T; error?: Error; loading: boolean };
type Snapshot = { [K in Panel]: Resource<PanelData[K]> };
const charts = ['trend', 'comparison', 'margin_comparison'] as const;
const allPanels = ['global', ...charts] as const;
const waiting = { loading: true };
const initial: Snapshot = { global: waiting, trend: waiting, comparison: waiting, margin_comparison: waiting };

// Project lists are sets. Keep an explicit empty selection distinct from all authorized projects.
function ids(list: string | null | undefined) {
  return list == null ? undefined : [...new Set(list.split(','))].sort().join(',');
}

function dashboardQueries(input: DashboardReadQuery) {
  const date = { kind: input.kind ?? 'week', selected_date: input.selected_date ?? undefined, custom_end: input.custom_end ?? undefined };
  const global = { ...date, project_ids: ids(input.project_ids), group_ids: ids(input.group_ids), pm_id: input.pm_id ?? undefined };
  const trendProjectIds = ids(input.trend_project_ids);
  const trend = trendProjectIds === undefined
    ? { ...global, granularity: input.granularity ?? 'day' }
    : { ...date, project_ids: trendProjectIds, pm_id: input.pm_id ?? undefined, granularity: input.granularity ?? 'day' };
  const comparison = { ...global, metric: 'amount', mode: input.mode ?? 'default',
    selected_project_ids: input.mode === 'custom' ? ids(input.selected_project_ids) : undefined } as const;
  const margin_comparison = { ...global, metric: 'margin', mode: input.margin_mode ?? 'default',
    selected_project_ids: input.margin_mode === 'custom' ? ids(input.margin_selected_project_ids) : undefined } as const;
  const aggregate = { ...global, include_actual: input.include_actual, trend_project_ids: trendProjectIds, granularity: trend.granularity,
    mode: comparison.mode, selected_project_ids: comparison.selected_project_ids,
    margin_mode: margin_comparison.mode, margin_selected_project_ids: margin_comparison.selected_project_ids };
  const keys = { date: JSON.stringify(date), global: JSON.stringify({ ...global, include_actual: input.include_actual }), trend: JSON.stringify(trend),
    comparison: JSON.stringify(comparison), margin_comparison: JSON.stringify(margin_comparison) };
  return { aggregate, trend, comparison, margin_comparison, keys };
}

type Queries = ReturnType<typeof dashboardQueries>;

class DashboardRequests {
  private query?: Queries;
  private state = initial;
  private active = false;
  private denied = false;
  // An aggregate owns multiple panels. A local edit takes ownership of just its own response.
  private owners: Partial<Record<Panel, AbortController>> = {};
  private publish: (snapshot: Snapshot) => void;
  constructor(publish: (snapshot: Snapshot) => void) {
    this.publish = publish;
  }

  private update<K extends Panel>(panel: K, resource: Resource<PanelData[K]>) {
    this.state = { ...this.state, [panel]: resource };
  }

  private abortAll() {
    for (const controller of new Set(Object.values(this.owners))) controller.abort();
    this.owners = {};
  }

  private async read(query: Queries, panels: readonly Panel[], load: (signal: AbortSignal) => Promise<Partial<PanelData>>) {
    const controller = new AbortController();
    const previousAggregate = this.owners.global;
    for (const panel of panels) {
      const previous = this.owners[panel];
      if (panel === 'global' || previous !== previousAggregate) previous?.abort();
      this.owners[panel] = controller;
      const key = query.keys[panel];
      const previousState = this.state[panel];
      this.update(panel, { key, loading: true, data: previousState.key === key ? previousState.data : undefined });
    }
    this.publish(this.state);
    try {
      const data = await load(controller.signal);
      if (controller.signal.aborted) return;
      for (const panel of panels) {
        if (this.owners[panel] === controller) {
          this.update(panel, { key: query.keys[panel], loading: false, data: data[panel] });
        }
      }
    } catch (cause) {
      if (controller.signal.aborted) return;
      const error = cause instanceof Error ? cause : new Error('读取失败');
      if (isOperatingAuthorityError(error)) {
        this.denied = true;
        this.abortAll();
        for (const panel of allPanels) {
          this.update(panel, { key: this.query?.keys[panel], loading: false, error: panel === 'global' ? error : undefined });
        }
        this.publish(this.state);
      } else {
        for (const panel of panels) {
          if (this.owners[panel] === controller) {
            this.update(panel, { ...this.state[panel], loading: false, error: panel === panels[0] ? error : undefined });
          }
        }
      }
    } finally {
      for (const panel of panels) {
        if (this.owners[panel] === controller) delete this.owners[panel];
      }
      if (!controller.signal.aborted) this.publish(this.state);
    }
  }

  private readAggregate(query: Queries, includeTrend = true) {
    const params = includeTrend ? query.aggregate : { ...query.aggregate, include_trend: false };
    if (!includeTrend && this.owners.trend && this.owners.trend === this.owners.global) {
      // The new scope replaces a pending poll. Its retained trend is already up to date.
      delete this.owners.trend;
      this.update('trend', { ...this.state.trend, loading: false });
    }
    void this.read(query, includeTrend ? allPanels : ['global', 'comparison', 'margin_comparison'], async signal => {
      const { summary, periods, trend, comparison, margin_comparison } = await dashboardApi.read(params, signal);
      return { global: { summary, periods }, trend: trend ?? undefined, comparison, margin_comparison };
    });
  }

  private readChart(panel: Chart, query: Queries) {
    void this.read(query, [panel], async signal => panel === 'trend'
      ? { trend: await dashboardApi.trend(query.trend, signal) }
      : { [panel]: await dashboardApi.comparison(query[panel], signal) });
  }

  apply(query: Queries, active: boolean) {
    const wasActive = this.active;
    this.active = active;
    if (!active) return;
    const previous = this.query;
    this.query = query;
    if (previous && allPanels.every(panel => query.keys[panel] === previous.keys[panel])) {
      if (!wasActive && !this.denied && !this.owners.global) this.reload();
      return;
    }
    if (!wasActive || !previous || this.denied || query.keys.date !== previous.keys.date) {
      this.reload();
    } else if (query.keys.global !== previous.keys.global) {
      // An interrupted initial aggregate is the only source for an as-yet-unloaded trend.
      const independentTrend = this.owners.trend && this.owners.trend !== this.owners.global;
      const needsTrend = query.keys.trend !== previous.keys.trend || (!this.state.trend.data && !independentTrend && !this.state.trend.error);
      this.readAggregate(query, needsTrend);
    } else {
      for (const panel of charts) {
        if (query.keys[panel] !== previous.keys[panel]) this.readChart(panel, query);
      }
    }
  }

  reload = () => {
    this.denied = false;
    if (this.active && this.query) this.readAggregate(this.query);
  };
  retry = (panel: Chart) => {
    if (this.denied) this.reload();
    else if (this.query) this.readChart(panel, this.query);
  };
  poll = () => {
    if (!document.hidden && !this.denied && !Object.keys(this.owners).length) this.reload();
  };
  invalidate = (event: Event) => {
    if (this.denied && event instanceof CustomEvent && event.detail?.reason === 'access-denied') return;
    this.abortAll();
    this.state = initial;
    this.publish(this.state);
    this.reload();
  };
  dispose() {
    this.abortAll();
    this.query = undefined;
    this.denied = false;
    this.state = initial;
  }
}

function usePanel<T>(resource: Resource<T>, key: string, reload: () => void) {
  return useMemo(() => {
    const { loading, data, error } = resource.key === key ? resource : { loading: true, data: undefined, error: undefined };
    return { loading, data, error, reload };
  }, [resource, key, reload]);
}

export function useDashboardPanels(input: DashboardReadQuery, active = true) {
  const [snapshot, setSnapshot] = useState(initial);
  const [requests] = useState(() => new DashboardRequests(setSnapshot));
  const [retries] = useState(() => ({
    trend: () => requests.retry('trend'), comparison: () => requests.retry('comparison'),
    margin_comparison: () => requests.retry('margin_comparison'),
  }));
  const query = dashboardQueries(input);
  useLayoutEffect(() => {
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, requests.invalidate);
    return () => {
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, requests.invalidate);
      requests.dispose();
    };
  }, [requests]);
  useLayoutEffect(() => {
    if (!active) return;
    window.addEventListener('focus', requests.poll);
    const timer = window.setInterval(requests.poll, 15000);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', requests.poll);
    };
  }, [active, requests]);
  useLayoutEffect(() => { requests.apply(query, active); }, [active, query, requests]);
  const global = usePanel(snapshot.global, query.keys.global, requests.reload);
  const trend = usePanel(snapshot.trend, query.keys.trend, retries.trend);
  const comparison = usePanel(snapshot.comparison, query.keys.comparison, retries.comparison);
  const margin_comparison = usePanel(snapshot.margin_comparison, query.keys.margin_comparison, retries.margin_comparison);
  return { ...global, trend, comparison, margin_comparison };
}
