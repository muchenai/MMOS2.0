import { useRef, type HTMLAttributes } from "react";

export function useProjectTableDrag(): HTMLAttributes<HTMLDivElement> {
  const gesture = useRef<{
    pointer: number;
    x: number;
    y: number;
    left: number;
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
      if (!(target instanceof Element) || !target.closest("th, td")) return;
      const body = target.closest(".project-master-table")?.querySelector<HTMLElement>(".ant-table-body, .ant-table-content");
      if (!body || body.scrollWidth <= body.clientWidth) return;
      gesture.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY, left: body.scrollLeft, body, dragging: false };
    },
    onPointerMoveCapture(event) {
      const drag = gesture.current;
      if (!drag || drag.pointer !== event.pointerId) return;
      const dx = event.clientX - drag.x;
      if (!drag.dragging) {
        if (Math.abs(dx) < 5 || Math.abs(dx) < Math.abs(event.clientY - drag.y)) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        event.currentTarget.dataset.tableDragging = "true";
        drag.dragging = true;
        blockClick.current = true;
        window.getSelection()?.removeAllRanges();
      }
      drag.body.scrollLeft = drag.left - dx;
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
