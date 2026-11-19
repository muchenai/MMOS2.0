import { Tabs } from "antd";
export function MonthTabs({
  items,
  value,
  onChange,
  label,
}: {
  items: { key: string; label: string }[];
  value: string;
  onChange: (value: string) => void;
  label: string;
}) {
  return (
    <div className="attendance-month-tabs">
      <div className="attendance-month-tabs-desktop">
        <Tabs activeKey={value} onChange={onChange} items={items} />
      </div>
      <label className="attendance-month-tabs-mobile">
        {label}
        <select
          className="attendance-select"
          aria-label={label}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          {items.map((item) => (
            <option key={item.key} value={item.key}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
