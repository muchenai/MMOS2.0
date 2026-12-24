import { useCallback, useMemo, useState } from "react";
import { CheckOutlined, LeftOutlined, LockOutlined, RightOutlined } from "@ant-design/icons";
import { Alert, App, Button, Checkbox, Empty, Input, Modal, Select, Tag, Tooltip } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs from "dayjs";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { ApiError } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi, type CalendarStatutoryPaid, type SourceOptions } from "./sourceApi";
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
      try {
        const [calendar, rawStatutory] = await Promise.all([
          sourceApi.calendar({ company_id: companyId, date_from: start, date_to: end }, signal),
          sourceApi.statutoryPaid({ company_id: companyId, month }, signal).catch((err: unknown) => {
            if (err instanceof ApiError && [401, 403].includes(err.status)) throw err;
            return undefined;
          }),
        ]);
        const statutoryPaid: CalendarStatutoryPaid = rawStatutory && Array.isArray(rawStatutory.paid_dates)
          ? rawStatutory
          : {
              company_id: companyId,
              month,
              configured: calendar.items.some((row) => row.is_statutory_paid_holiday),
              source: "NONE",
              source_ref: "",
              calendar_digest: "",
              paid_dates: calendar.items.filter((row) => row.is_statutory_paid_holiday).map((row) => row.day),
              version: 0,
              editable: true,
              locked: false,
              lock_reason: "",
              stale: false,
              recalculated_trial: false,
            };
        return { calendar, statutoryPaid };
      } catch (error) {
        if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied(error);
        throw error;
      }
    }, [companyId, month, start, end, onDenied]),
    { preserveDataOnReload: true, refreshOnPermissionsChanged: true },
  );
  const mutation = useMutation(onDenied);
  const [selected, setSelected] = useState<string[]>([]);
  const [savingTarget, setSavingTarget] = useState<"working" | "rest" | "statutory">();
  const [statutoryModalOpen, setStatutoryModalOpen] = useState(false);
  const [draftPaidDates, setDraftPaidDates] = useState<string[]>([]);
  const [draftSourceRef, setDraftSourceRef] = useState("");

  const statutoryPaid = state.data?.statutoryPaid;
  const paidDateSet = useMemo(() => new Set(statutoryPaid?.paid_dates ?? []), [statutoryPaid?.paid_dates]);

  const days = useMemo(() => {
    const items = state.data?.calendar.items ?? [];
    const current = new Map(items.map((row) => [row.day, row]));
    return Array.from({ length: dayjs(start).daysInMonth() }, (_, index) => {
      const day = dayjs(start).add(index, "day").format("YYYY-MM-DD");
      const existing = current.get(day);
      return {
        ...existing,
        day,
        dayNumber: index + 1,
        is_working_day: existing?.is_working_day ?? null,
        is_statutory_paid_holiday:
          existing?.is_working_day === false && (Boolean(existing?.is_statutory_paid_holiday) || paidDateSet.has(day)),
        version: existing?.version ?? null,
      };
    });
  }, [start, state.data, paidDateSet]);

  const selectedSet = useMemo(() => new Set(selected), [selected]);

  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;

  const workingCount = days.filter((row) => row.is_working_day === true).length;
  const restCount = days.filter((row) => row.is_working_day === false).length;
  const statutoryCount = days.filter((row) => row.is_statutory_paid_holiday).length;
  const missingDays = days.filter((row) => row.is_working_day === null);
  const nonWorkingDays = days.filter((row) => row.is_working_day === false);
  const holidayDays = nonWorkingDays.filter((row) => row.category === "HOLIDAY");
  const isStatutoryLocked = Boolean(statutoryPaid?.locked) || statutoryPaid?.editable === false;
  const lockReason = statutoryPaid?.lock_reason || "该月份月薪已归档锁定，法定带薪假配置保持只读";
  const isStatutoryStale = Boolean(statutoryPaid?.stale) && !isStatutoryLocked;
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
    setSavingTarget(working ? "working" : "rest");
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

  const openStatutoryModal = (preselectedAdd?: string[]) => {
    const nonWorkingSet = new Set(nonWorkingDays.map((d) => d.day));
    const base = new Set(
      (statutoryPaid?.paid_dates ?? days.filter((d) => d.is_statutory_paid_holiday).map((d) => d.day))
        .filter((d) => nonWorkingSet.has(d)),
    );
    if (preselectedAdd?.length) {
      for (const d of preselectedAdd) {
        if (nonWorkingSet.has(d)) base.add(d);
      }
    }
    setDraftPaidDates(Array.from(base).sort());
    setDraftSourceRef(statutoryPaid?.source_ref?.trim() || "公司工作日历自助维护");
    setStatutoryModalOpen(true);
  };

  const handleMarkSelectedStatutory = () => {
    if (isStatutoryLocked) {
      void message.warning?.(lockReason);
      return;
    }
    const snapshot = selected
      .map((day) => days.find((row) => row.day === day))
      .filter((row): row is (typeof days)[number] => row !== undefined);
    if (!snapshot.length) return;
    if (snapshot.some((row) => row.is_working_day !== false)) {
      void message.warning?.("仅可将已登记的休息日或节假日设为法定带薪假（N），请先取消勾选工作日或未登记日期");
      return;
    }
    openStatutoryModal(snapshot.map((row) => row.day));
  };

  const saveStatutory = () => {
    if (isStatutoryLocked) return;
    const cleanRef = draftSourceRef.trim();
    if (!cleanRef) {
      void message.warning?.("请填写法定带薪假核定依据或说明");
      return;
    }
    setSavingTarget("statutory");
    void mutation.run(
      () => sourceApi.saveStatutoryPaid({
        company_id: companyId,
        month,
        paid_dates: [...draftPaidDates].sort(),
        source_ref: cleanRef,
      }),
      (saved) => {
        setStatutoryModalOpen(false);
        setSelected([]);
        const count = saved.paid_dates?.length ?? 0;
        void message.success?.(
          saved.recalculated_trial
            ? `已保存法定带薪假（N）共 ${count} 天，未归档月薪试算将按最新日历重算`
            : `已保存法定带薪假（N）共 ${count} 天`,
        );
        state.reload();
      },
    ).finally(() => setSavingTarget(undefined));
  };

  return (
    <>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {isStatutoryStale && (
        <Alert
          type="warning"
          showIcon
          title="本月工作日历已调整，法定带薪假（N）需重新核对保存后才能参与未归档月薪试算重算"
          action={(
            <Button size="small" onClick={() => openStatutoryModal()}>
              重新核对法定带薪假（N）
            </Button>
          )}
        />
      )}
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
          <span className="cal-stat cal-stat--statutory">
            <span className="cal-stat-dot cal-stat-dot--statutory" />
            法定带薪假（N） <strong>{statutoryCount}</strong>
          </span>
          {isStatutoryLocked && (
            <Tooltip title={lockReason}>
              <Tag icon={<LockOutlined />} color="default">已归档锁定（只读）</Tag>
            </Tooltip>
          )}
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
            loading={mutation.pending && savingTarget === "working"}
            onClick={() => save(true)}
          >
            设为工作日
          </Button>
          <Button
            size="small"
            disabled={!selected.length || mutation.pending}
            loading={mutation.pending && savingTarget === "rest"}
            onClick={() => save(false)}
          >
            设为休息日
          </Button>
          <Tooltip title={isStatutoryLocked ? lockReason : !selected.length ? "请先在日历中选择休息日或节假日" : ""}>
            <span>
              <Button
                size="small"
                disabled={!selected.length || mutation.pending || isStatutoryLocked}
                onClick={handleMarkSelectedStatutory}
              >
                设为法定带薪假
              </Button>
            </span>
          </Tooltip>
          <Button
            size="small"
            type="primary"
            ghost
            disabled={mutation.pending}
            onClick={() => openStatutoryModal()}
          >
            {isStatutoryLocked ? "查看法定带薪假（N）" : "维护法定带薪假（N）"}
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
            const isStatutory = row.is_statutory_paid_holiday;
            const toneClass = isMissing
              ? "cal-cell--missing"
              : isStatutory
                ? "cal-cell--statutory"
                : isHoliday
                  ? "cal-cell--holiday"
                  : isMakeup
                    ? "cal-cell--makeup"
                    : row.is_working_day
                      ? "cal-cell--working"
                      : "cal-cell--rest";
            const statusClass = isMissing
              ? "cal-cell__status--missing"
              : isStatutory
                ? "cal-cell__status--statutory"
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
                  {isStatutory && <span className="cal-cell__chip cal-cell__chip--statutory">法定带薪(N)</span>}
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

      <Modal
        open={statutoryModalOpen}
        title={`${month} 法定带薪假（N）维护`}
        width={640}
        destroyOnHidden
        onCancel={() => !mutation.pending && setStatutoryModalOpen(false)}
        footer={[
          <Button key="cancel" disabled={mutation.pending} onClick={() => setStatutoryModalOpen(false)}>
            {isStatutoryLocked ? "关闭" : "取消"}
          </Button>,
          ...(!isStatutoryLocked ? [
            <Button
              key="save"
              type="primary"
              disabled={mutation.pending || missingDays.length > 0 || !draftSourceRef.trim()}
              loading={mutation.pending && savingTarget === "statutory"}
              onClick={saveStatutory}
            >
              保存并更新日历统计
            </Button>,
          ] : []),
        ]}
      >
        <div className="cal-modal-body">
          {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
          {isStatutoryLocked ? (
            <Alert type="warning" showIcon title={lockReason} />
          ) : missingDays.length > 0 ? (
            <Alert type="warning" showIcon title={`本月尚有 ${missingDays.length} 天未登记，请先补齐或应用年度日历后再维护法定带薪假（N）`} />
          ) : (
            <Alert
              type="info"
              showIcon
              title="仅允许修改未归档/未锁定月份；保存后将即时更新日历统计，并联动未归档月薪试算按最新日历重算。"
            />
          )}
          <div className="cal-modal-summary">
            <span>本月工作日 <strong>{workingCount}</strong> 天</span>
            <span>休息日 <strong>{restCount}</strong> 天</span>
            <span>当前已选法定带薪假（N） <strong>{draftPaidDates.length}</strong> 天</span>
          </div>
          {!isStatutoryLocked && nonWorkingDays.length > 0 && (
            <div className="cal-statutory-quick">
              {holidayDays.length > 0 && (
                <Button size="small" onClick={() => setDraftPaidDates(holidayDays.map((d) => d.day))}>
                  全选节假日（{holidayDays.length} 天）
                </Button>
              )}
              <Button size="small" onClick={() => setDraftPaidDates([])}>清空已选</Button>
            </div>
          )}
          <div className="cal-statutory-list" role="group" aria-label="当月非工作日列表">
            {nonWorkingDays.length === 0 ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当月暂无可设为法定带薪假的休息日" />
            ) : (
              <Checkbox.Group
                value={draftPaidDates}
                disabled={isStatutoryLocked || mutation.pending || missingDays.length > 0}
                onChange={(values) => setDraftPaidDates(values.map(String).sort())}
                className="cal-statutory-checks"
              >
                {nonWorkingDays.map((row) => {
                  const weekdayLabel = WEEKDAYS[(dayjs(row.day).day() + 6) % 7];
                  return (
                    <Checkbox key={row.day} value={row.day}>
                      <span>{row.day}（周{weekdayLabel}）</span>
                      {row.holiday_name && <Tag color="green" style={{ marginInlineStart: 6 }}>{row.holiday_name}</Tag>}
                    </Checkbox>
                  );
                })}
              </Checkbox.Group>
            )}
          </div>
          <div>
            <div style={{ marginBottom: 6, fontSize: 13, fontWeight: 500 }}>
              <span style={{ color: "#ff4d4f", marginRight: 4 }}>*</span>
              核定依据 / 说明
            </div>
            <Input
              aria-label="法定带薪假核定依据"
              value={draftSourceRef}
              maxLength={128}
              disabled={isStatutoryLocked || mutation.pending}
              placeholder="例如：国务院办公厅2026年节假日安排"
              onChange={(event) => setDraftSourceRef(event.target.value)}
            />
          </div>
        </div>
      </Modal>
    </>
  );
}
