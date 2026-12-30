import { DatePicker as AntDatePicker } from "antd";
import type { DatePickerProps } from "antd";
import type { RangePickerProps } from "antd/es/date-picker";
import zhCN from "antd/locale/zh_CN";
import dayjs, { type Dayjs } from "dayjs";
import "dayjs/locale/zh-cn";

type PickerProps = Omit<DatePickerProps<Dayjs, false>, "classNames">;

/** Dayjs adapter: callers retain ownership of date/time and timezone semantics. */
export function DatePicker({ className, format, showTime, ...props }: PickerProps) {
  return <AntDatePicker {...props} locale={zhCN.DatePicker}
    className={["mmos-date-picker", className].filter(Boolean).join(" ")}
    classNames={{ popup: { root: "mmos-calendar-popup" } }}
    showTime={showTime}
    format={format ?? (props.picker === "month" ? "YYYY-MM" : showTime ? "YYYY-MM-DD HH:mm:ss" : "YYYY-MM-DD")} />;
}

export function DateRangePicker({ className, ...props }: Omit<RangePickerProps, "classNames">) {
  return <AntDatePicker.RangePicker format="YYYY-MM-DD" placeholder={["开始日期", "结束日期"]}
    {...props} locale={zhCN.DatePicker}
    className={["mmos-date-range-picker", className].filter(Boolean).join(" ")}
    classNames={{ popup: { root: "mmos-calendar-popup mmos-date-range-popup" } }} />;
}

type DateInputProps = Omit<PickerProps, "value" | "defaultValue" | "onChange" | "showTime" | "picker" | "multiple" | "format"> & {
  value?: string | null;
  onChange?: (value: string | null) => void;
};

/** Calendar dates stay YYYY-MM-DD, never converted through a UTC timestamp. */
export function DateInput({ value, onChange, placeholder = "请选择日期", ...props }: DateInputProps) {
  return <DatePicker {...props} placeholder={placeholder}
    value={value ? dayjs(value) : null}
    onChange={date => onChange?.(date?.format("YYYY-MM-DD") ?? null)} />;
}

/** Month values stay YYYY-MM, never converted through a UTC timestamp. */
export function MonthInput({ value, onChange, placeholder = "请选择月份", ...props }: DateInputProps) {
  const parsed = value && /^\d{4}-\d{2}$/.test(value) ? dayjs(`${value}-01`) : null;
  return <DatePicker {...props} picker="month" format="YYYY-MM" placeholder={placeholder}
    value={parsed && parsed.isValid() ? parsed : null}
    onChange={date => onChange?.(date?.format("YYYY-MM") ?? null)} />;
}
