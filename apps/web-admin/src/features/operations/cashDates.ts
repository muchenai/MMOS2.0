import dayjs from "dayjs";
import type { CashQuery } from "./cashApi";

export function initialCashQuery(): CashQuery {
  return { date_from: dayjs().subtract(2, "month").startOf("month").format("YYYY-MM-DD"), date_to: dayjs().format("YYYY-MM-DD"), grain: "day" };
}

export function cashPeriodDates(period: string, query: CashQuery): Pick<CashQuery, "date_from" | "date_to"> {
  const day = dayjs(period.length === 7 ? `${period}-01` : period);
  const start = day.format("YYYY-MM-DD");
  const end = (period.length === 7 ? day.endOf("month") : day).format("YYYY-MM-DD");
  return { date_from: query.date_from && query.date_from > start ? query.date_from : start, date_to: query.date_to && query.date_to < end ? query.date_to : end };
}
