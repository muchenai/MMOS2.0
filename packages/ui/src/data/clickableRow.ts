import type { HTMLAttributes } from "react";

const controls = 'a,button,input,select,textarea,label,[role="button"],[role="link"],[role="checkbox"],[role="switch"],[role="combobox"],[contenteditable]:not([contenteditable="false"]),[data-row-click-ignore],.ant-select,.ant-dropdown-trigger,.ant-table-row-expand-icon';

/** Opt-in navigation for table rows; controls retain their own actions. */
export function clickableRow(open: () => void): HTMLAttributes<HTMLTableRowElement> {
  return {
    className: "mmos-clickable-row",
    tabIndex: 0,
    onClick: (event) => {
      if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const target = event.target;
      // React portals can bubble through a row without belonging to its DOM.
      if (!(target instanceof Element) || !event.currentTarget.contains(target) || target.closest(controls)) return;
      if (window.getSelection()?.toString()) return;
      open();
    },
    onKeyDown: (event) => {
      if (event.target !== event.currentTarget || event.key !== "Enter" || event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      open();
    },
  };
}
