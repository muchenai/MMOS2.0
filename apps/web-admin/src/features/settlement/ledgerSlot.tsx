import type { ReactNode, RefObject } from "react";
import { createPortal } from "react-dom";

export function ledgerSlot(target: RefObject<HTMLDivElement | null> | undefined, content: ReactNode) {
  return target?.current ? createPortal(content, target.current) : target ? null : content;
}
