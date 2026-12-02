import type { Schema } from '../projects/api';
import { staleRangeLabel } from './amountDisplay';

/** Disclose only the slices already authorized for this particular metric. */
export function StaleAmountNotice({ metric }: { metric: Schema['OperatingMetric'] }) {
  if (metric.permitted === false || !metric.stale_ranges?.length) return null;
  return <details>
    <summary>重算失败，沿用上次结果</summary>
    <ul>{metric.stale_ranges.map(span => <li key={`${span.project_id}:${span.start}:${span.end}`}>
      {staleRangeLabel(span)}
    </li>)}</ul>
  </details>;
}
