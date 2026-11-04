import { Steps, Tooltip } from "antd";

export type StageTone = "complete" | "active" | "pending" | "error" | "paused" | "waiting-start" | "inapplicable";
export type StageProgressItem = {
  key: string;
  label: string;
  stateLabel: string;
  tone: StageTone;
  href: string;
};

/** Compact navigation for table cells; clicking a step never changes business state. */
export function StageProgress({ items, onNavigate, label = "项目阶段", selectedKey }: {
  items: StageProgressItem[];
  onNavigate: (href: string) => void;
  label?: string;
  selectedKey?: string;
}) {
  return <nav aria-label={label} className="erp-stage-progress">
    <Steps
      type="dot"
      responsive={false}
      current={-1}
      className="erp-stage-steps"
      items={items.map((item) => ({ key: item.key, status: "wait" }))}
      iconRender={(_, { index }) => {
        const item = items[index];
        const description = `${item.label}：${item.stateLabel}`;
        return <Tooltip title={description}>
          <a
            className={`erp-stage-link erp-stage-tone--${item.tone}`}
            href={item.href}
            aria-label={description}
            aria-current={item.key === selectedKey ? "page" : undefined}
            onClick={(event) => {
              if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
              event.preventDefault();
              onNavigate(item.href);
            }}
          ><span className="erp-stage-dot" aria-hidden="true" /></a>
        </Tooltip>;
      }}
    />
  </nav>;
}

export function StageProgressLegend({ items }: { items: { tone: StageTone; label: string }[] }) {
  return <ul className="erp-stage-legend" aria-label="阶段状态图例">
    {items.map((item) => <li key={item.tone} className={`erp-stage-tone--${item.tone}`}>
      <span aria-hidden="true" />{item.label}
    </li>)}
  </ul>;
}
