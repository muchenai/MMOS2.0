import { useRef, type HTMLAttributes } from "react";

export function useProjectTableDrag(scrollWithinContainer = false): HTMLAttributes<HTMLDivElement> {
  const gesture = useRef<{
    pointer: number;
    x: number;
    y: number;
    left: number;
    top: number;
    body: HTMLElement;
    dragging: boolean;
  } | null>(null);
  const blockClick = useRef(false);

  function finish(root: HTMLElement, pointer: number) {
    if (gesture.current?.pointer !== pointer) return;
    if (root.hasPointerCapture(pointer)) root.releasePointerCapture(pointer);
    delete root.dataset.tableDragging;
    gesture.current = null;
  }

  return {
    onPointerDownCapture(event) {
      blockClick.current = false;
      if (event.pointerType !== "mouse" || event.button !== 0 || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target;
      if (!(target instanceof Element) || !event.currentTarget.contains(target) || !target.closest("th, td")) return;
      const body = scrollWithinContainer ? event.currentTarget : target.closest(".ant-table-wrapper")?.querySelector<HTMLElement>(".ant-table-body, .ant-table-content");
      if (!body || body.scrollWidth <= body.clientWidth && (!scrollWithinContainer || body.scrollHeight <= body.clientHeight)) return;
      gesture.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY, left: body.scrollLeft, top: body.scrollTop, body, dragging: false };
    },
    onPointerMoveCapture(event) {
      const drag = gesture.current;
      if (!drag || drag.pointer !== event.pointerId) return;
      const dx = event.clientX - drag.x;
      if (!drag.dragging) {
        const dy = event.clientY - drag.y;
        if (scrollWithinContainer) {
          const horizontal = drag.body.scrollWidth > drag.body.clientWidth && Math.abs(dx) >= 5;
          const vertical = drag.body.scrollHeight > drag.body.clientHeight && Math.abs(dy) >= 5;
          if (!horizontal && !vertical) return;
        } else if (Math.abs(dx) < 5 || Math.abs(dx) < Math.abs(dy)) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        event.currentTarget.dataset.tableDragging = "true";
        drag.dragging = true;
        blockClick.current = true;
        window.getSelection()?.removeAllRanges();
      }
      drag.body.scrollLeft = drag.left - dx;
      if (scrollWithinContainer) drag.body.scrollTop = drag.top - (event.clientY - drag.y);
    },
    onPointerUpCapture: event => finish(event.currentTarget, event.pointerId),
    onPointerCancel: event => finish(event.currentTarget, event.pointerId),
    onLostPointerCapture: event => finish(event.currentTarget, event.pointerId),
    onPointerLeave(event) {
      if (!gesture.current?.dragging) finish(event.currentTarget, event.pointerId);
    },
    onDragStartCapture(event) {
      if (gesture.current) event.preventDefault();
    },
    onClickCapture(event) {
      if (blockClick.current && event.detail > 0) {
        event.preventDefault();
        event.stopPropagation();
        blockClick.current = false;
      }
    },
  };
}
