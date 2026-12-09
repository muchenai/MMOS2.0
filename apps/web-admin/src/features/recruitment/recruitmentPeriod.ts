import { recruitmentApi, type RecruitmentRequest } from "./api";

type ListQuery = Parameters<typeof recruitmentApi.list>[0];

export async function loadRecruitmentPeriod(query: ListQuery, from: string, to: string, signal: AbortSignal) {
  const effectiveSubmittedTo = query.submitted_to && query.submitted_to < to ? query.submitted_to : to;
  if (query.submitted_from && effectiveSubmittedTo < query.submitted_from) {
    return { items: [], total: 0 };
  }
  const start = Date.parse(from + "T00:00:00+08:00");
  const end = Date.parse(to + "T23:59:59.999+08:00");
  const matches = new Map<number, RecruitmentRequest>();
  let offset = 0;
  // The endpoint pages by submission time. A lower submission bound would drop ongoing hires.
  while (true) {
    signal.throwIfAborted();
    const page = await recruitmentApi.list({ ...query, submitted_to: effectiveSubmittedTo, offset, limit: 100 }, signal);
    for (const row of page.items) {
      const reachedStart = row.ended_at ? Date.parse(row.ended_at) >= start : row.status === "ACTIVE";
      if (reachedStart && row.events.some(event => event.action === "ASSIGNED" && Date.parse(event.created_at) <= end)) {
        matches.set(row.id, row);
      }
    }
    offset += page.items.length;
    if (!page.items.length || offset >= page.total) break;
  }
  return { items: Array.from(matches.values()), total: matches.size };
}
