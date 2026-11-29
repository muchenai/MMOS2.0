import { Children, useCallback, useLayoutEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { ScrollableListPage } from "@mmos/ui";
import type { ScrollListSlots } from "./ledgerSlot";

/** Alerts above a framed table share the frame's single content-sized row. */
export function ScrollListNotices({ children }: { children?: ReactNode }) {
  return Children.toArray(children).length ? <div className="erp-scroll-list-notices">{children}</div> : null;
}

function FrameSlots({ onReady }: { onReady: () => void }) {
  useLayoutEffect(() => { onReady(); }, [onReady]);
  return null;
}

/** A viewport-locked list whose child components own their filters and pager and portal them into the frame. */
export function SlottedScrollList({ render, ...props }: Omit<ComponentProps<typeof ScrollableListPage>, "children" | "summaryTarget" | "filtersTarget" | "footerTarget"> & {
  render: (slots: ScrollListSlots) => ReactNode;
}) {
  const summary = useRef<HTMLDivElement>(null);
  const filters = useRef<HTMLDivElement>(null);
  const pager = useRef<HTMLDivElement>(null);
  const [slots] = useState<ScrollListSlots>(() => ({ summary, filters, pager }));
  const [ready, setReady] = useState(false);
  const onReady = useCallback(() => { setReady(true); }, []);
  return <ScrollableListPage {...props} summaryTarget={summary} filtersTarget={filters} footerTarget={pager}>
    {ready ? render(slots) : <FrameSlots onReady={onReady} />}
  </ScrollableListPage>;
}
