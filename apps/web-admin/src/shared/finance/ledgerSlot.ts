import type { ReactNode, RefObject } from "react";
import { createPortal } from "react-dom";

export type ScrollListSlots = {
  summary: RefObject<HTMLDivElement | null>;
  filters: RefObject<HTMLDivElement | null>;
  pager: RefObject<HTMLDivElement | null>;
};

/** Renders content into a frame slot when one is supplied; without a slot it renders in place. */
export function ledgerSlot(target: RefObject<HTMLDivElement | null> | undefined, content: ReactNode) {
  return target?.current ? createPortal(content, target.current) : target ? null : content;
}
