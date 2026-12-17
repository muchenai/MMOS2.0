import { useCallback, useMemo, useState } from "react";
import { CheckOutlined, LeftOutlined, RightOutlined } from "@ant-design/icons";
import { Alert, App, Button, Empty, Select } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs from "dayjs";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { ApiError } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi, type SourceOptions } from "./sourceApi";
import { CompanyCalendarAutomation } from "./CompanyCalendarAutomation";
import "./companyCalendar.css";

type CalendarViewState = { companyId?: number; month: string };
const MONTH_PATTERN = /^\d{4}-\d{2}$/;
const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"] as const;

function normalizeCalendarView(raw: unknown, fallback: CalendarViewState): CalendarViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  const companyId = typeof candidate.companyId === "number" && Number.isSafeInteger(candidate.companyId) && candidate.companyId > 0
    ? candidate.companyId
    : undefined;
  const month = typeof candidate.month === "string" && MONTH_PATTERN.test(candidate.month) && dayjs(`${candidate.month}-01`).isValid()
    ? candidate.month
    : fallback.month;
  return { companyId, month };
}

export function CompanyCalendarEditor({ companies }: { companies: SourceOptions["companies"] }) {
  const currentMonth = dayjs().format("YYYY-MM");
  const [calendarView, setCalendarView] = usePersistedState<CalendarViewState>(
    "org.companyCalendar",
    () => ({ companyId: companies.length === 1 ? companies[0].id : undefined, month: currentMonth }),
    { normalize: normalizeCalendarView },
  );
  const companyId = companies.some((item) => item.id === calendarView.companyId)
    ? calendarView.companyId
    : companies.length === 1
      ? companies[0].id
      : undefined;
  const month = calendarView.month;
  const year = Number(month.slice(0, 4));
  const setCompanyId = (value: number | undefined) => setCalendarView((prev) => ({ ...prev, companyId: value }));
  const setMonth = (value: string) => setCalendarView((prev) => ({ ...prev, month: value }));
  const shiftMonth = (delta: number) => setMonth(dayjs(`${month}-01`).add(delta, "month").format("YYYY-MM"));
  const [calendarRevision, setCalendarRevision] = useState(0);
  const [denied, setDenied] = useState<Error>();
  const deny = useCallback((error: Error) => setDenied(error), []);

  if (denied) return <Alert type="error" title={denied.message} />;

  return (
    <div className="cal-workspace">
      <div className="cal-toolbar">
        <div className="cal-toolbar__controls">
          <Select
            className="cal-company-select"
            aria-label="日历所属公司"
            value={companyId}
            onChange={setCompanyId}
            placeholder="请选择公司"
            options={companies.map((item) => ({ value: item.id, label: item.label }))}
          />
          <div className="cal-month-nav">
            <Button aria-label="上个月" icon={<LeftOutlined />} onClick={() => shiftMonth(-1)} />
            <DatePicker
              className="cal-month-picker"
              aria-label="日历月份"
              picker="month"
              format="YYYY-MM"
              value={dayjs(`${month}-01`)}
              allowClear={false}
              onChange={(value) => { if (value) setMonth(value.format("YYYY-MM")); }}
            />
            <Button aria-label="下个月" icon={<RightOutlined />} onClick={() => shiftMonth(1)} />
            {month !== currentMonth && (
              <Button onClick={() => setMonth(currentMonth)}>本月</Button>
            )}
          </div>
        </div>
        {companyId !== undefined && (
          <CompanyCalendarAutomation
            key={`annual:${companyId}:${year}`}
            companyId={companyId}
            year={year}
            onApplied={() => setCalendarRevision((value) => value + 1)}
            onDenied={deny}
          />
        )}
      </div>

      {companyId === undefined ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请选择日历所属公司" />
      ) : (
        <CalendarMonth
          key={`${companyId}:${month}:${calendarRevision}`}
          companyId={companyId}
          month={month}
          onDenied={deny}
        />
      )}
    </div>
  );
}

function CalendarMonth({ companyId, month, onDenied }: { companyId: number; month: string; onDenied: (error: Error) => void }) {
  const { message } = App.useApp();
  const start = `${month}-01`;
  const end = dayjs(start).endOf("month").format("YYYY-MM-DD");
  const today = dayjs().format("YYYY-MM-DD");
  const state = useResource(
    useCallback(async (signal) => {
      try { return await sourceApi.calendar({ company_id: companyId, date_from: start, date_to: end }, signal); }
      catch (error) {
        if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied(error);
        throw error;
      }
    }, [companyId, start, end, onDenied]),
    { preserveDataOnReload: true, refreshOnPermissionsChanged: true },
  );
  const mutation = useMutation(onDenied);
  const [selected, setSelected] = useState<string[]>([]);
  const [savingTarget, setSavingTarget] = useState<boolean>();

  const days = useMemo(() => {
    const items = state.data?.items ?? [];
    const current = new Map(items.map((row) => [row.day, row]));
    return Array.from({ length: dayjs(start).daysInMonth() }, (_, index) => {
      const day = dayjs(start).add(index, "day").format("YYYY-MM-DD");
      const existing = current.get(day);
      return {
        ...existing,
        day,
        dayNumber: index + 1,
        is_working_day: existing?.is_working_day ?? null,
        version: existing?.version ?? null,
      };
    });
  }, [start, state.data]);

  const selectedSet = useMemo(() => new Set(selected), [selected]);

  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;

  const workingCount = days.filter((row) => row.is_working_day === true).length;
  const restCount = days.filter((row) => row.is_working_day === false).length;
  const missingDays = days.filter((row) => row.is_working_day === null);
  const leadingBlanks = (dayjs(start).day() + 6) % 7;
  const trailingBlanks = (7 - ((leadingBlanks + days.length) % 7)) % 7;

  const toggleDay = (day: string) => {
    setSelected((prev) => (prev.includes(day) ? prev.filter((item) => item !== day) : [...prev, day]));
  };

  const save = (working: boolean) => {
    const snapshot = selected
      .map((day) => days.find((row) => row.day === day))
      .filter((row): row is (typeof days)[number] => row !== undefined);
    if (!snapshot.length) return;
    setSavingTarget(working);
    void mutation.run(
      () => sourceApi.saveDaysBatch({
        company_id: companyId,
        items: snapshot.map((row) => ({ day: row.day, is_working_day: working, version: row.version })),
      }),
      (result) => {
        setSelected([]);
        void message.success?.(`已保存 ${result.saved} 天`);
        state.reload();
      },
    ).finally(() => setSavingTarget(undefined));
  };

  return (
    <>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      <div className="cal-subbar">
        <div className="cal-stats">
          <span className="cal-stat">
            <span className="cal-stat-dot cal-stat-dot--working" />
            工作日 <strong>{workingCount}</strong>
          </span>
          <span className="cal-stat">
            <span className="cal-stat-dot cal-stat-dot--rest" />
            休息日 <strong>{restCount}</strong>
          </span>
          {missingDays.length > 0 && (
            <span className="cal-stat cal-stat--missing">
              <span className="cal-stat-dot cal-stat-dot--missing" />
              未登记 <strong>{missingDays.length}</strong>
              <Button
                size="small"
                type="link"
                disabled={mutation.pending}
                style={{ paddingInline: 4 }}
                onClick={() => setSelected(missingDays.map((row) => row.day))}
              >
                全选
              </Button>
            </span>
          )}
        </div>
        <div className="cal-batch-actions">
          {selected.length > 0 && (
            <>
              <span className="cal-selection-count">已选 {selected.length} 天</span>
              <Button size="small" type="text" disabled={mutation.pending} onClick={() => setSelected([])}>
                清空
              </Button>
            </>
          )}
          <Button
            size="small"
            disabled={!selected.length || mutation.pending}
            loading={mutation.pending && savingTarget === true}
            onClick={() => save(true)}
          >
            设为工作日
          </Button>
          <Button
            size="small"
            disabled={!selected.length || mutation.pending}
            loading={mutation.pending && savingTarget === false}
            onClick={() => save(false)}
          >
            设为休息日
          </Button>
        </div>
      </div>

      <div className="cal-grid-wrap" role="group" aria-label={`${month} 日历网格`}>
        <div className="cal-weekdays" aria-hidden="true">
          {WEEKDAYS.map((label, index) => (
            <div key={label} className={index >= 5 ? "cal-weekday cal-weekday--weekend" : "cal-weekday"}>
              周{label}
            </div>
          ))}
        </div>
        <div className="cal-grid">
          {Array.from({ length: leadingBlanks }, (_, index) => (
            <div key={`lead-${index}`} className="cal-cell-filler" aria-hidden="true" />
          ))}
          {days.map((row) => {
            const isSelected = selectedSet.has(row.day);
            const isMissing = row.is_working_day === null;
            const isHoliday = row.is_working_day === false && row.category === "HOLIDAY";
            const isMakeup = row.is_working_day === true && row.category === "MAKEUP";
            const isManual = row.category === "MANUAL";
            const toneClass = isMissing
              ? "cal-cell--missing"
              : isHoliday
                ? "cal-cell--holiday"
                : isMakeup
                  ? "cal-cell--makeup"
                  : row.is_working_day
                    ? "cal-cell--working"
                    : "cal-cell--rest";
            const statusClass = isMissing
              ? "cal-cell__status--missing"
              : isHoliday
                ? "cal-cell__status--holiday"
                : row.is_working_day
                  ? "cal-cell__status--working"
                  : "cal-cell__status--rest";
            const statusText = isMissing ? "未登记" : row.is_working_day ? "工作日" : "休息日";

            return (
              <button
                key={row.day}
                type="button"
                role="checkbox"
                aria-checked={isSelected}
                aria-label={`选择 ${row.day}`}
                disabled={mutation.pending}
                onClick={() => toggleDay(row.day)}
                className={[
                  "cal-cell",
                  toneClass,
                  isSelected && "cal-cell--selected",
                  row.day === today && "cal-cell--today",
                ].filter(Boolean).join(" ")}
              >
                <div className="cal-cell__head">
                  <span className="cal-cell__num">{row.dayNumber}</span>
                  <span className="cal-cell__check" aria-hidden="true">
                    <CheckOutlined />
                  </span>
                </div>
                <div className="cal-cell__body">
                  <span className={`cal-cell__status ${statusClass}`}>{statusText}</span>
                </div>
                <div className="cal-cell__meta">
                  {row.holiday_name && (
                    <span className="cal-cell__holiday" title={row.holiday_name}>
                      {row.holiday_name}
                    </span>
                  )}
                  {isMakeup && <span className="cal-cell__chip cal-cell__chip--makeup">调休</span>}
                  {isManual && <span className="cal-cell__chip cal-cell__chip--manual">人工</span>}
                </div>
              </button>
            );
          })}
          {Array.from({ length: trailingBlanks }, (_, index) => (
            <div key={`trail-${index}`} className="cal-cell-filler" aria-hidden="true" />
          ))}
        </div>
      </div>
    </>
  );
}
