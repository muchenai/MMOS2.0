import { useLayoutEffect, useRef, type RefObject } from "react";

const stackChanged = "mmos:sticky-stack-resized";
const tableTop = "--mmos-sticky-table-top";

function clearLayer(element: HTMLElement) {
  delete element.dataset.stickyLayer;
  element.style.removeProperty("--mmos-sticky-top");
}

function observeStack(page: HTMLElement, selectors: readonly string[]) {
  page.dataset.stickyStack = "";
  const topbar = page.closest(".erp-main")?.querySelector(":scope > .erp-topbar");
  let elements: HTMLElement[] = [];

  function measure() {
    const parent = page.parentElement?.closest<HTMLElement>("[data-sticky-stack]");
    const inherited = parent?.style.getPropertyValue(tableTop);
    let top = inherited ? parseFloat(inherited) : (topbar?.getBoundingClientRect().height ?? 0);
    // On a short viewport let oversized panels scroll away. Give the controls
    // nearest the rows first choice, while leaving room to read several rows.
    let room = window.innerHeight - top - Math.min(180, window.innerHeight * 0.45);
    const heights = elements.map(element => element.getBoundingClientRect().height);
    const pinned = new Set<HTMLElement>();
    for (let i = elements.length - 1; i >= 0; i--) {
      if (heights[i] > 0 && heights[i] <= room) {
        pinned.add(elements[i]);
        room -= heights[i];
      }
    }
    elements.forEach((element, i) => {
      element.dataset.stickyLayer = pinned.has(element) ? "pinned" : "flow";
      element.style.setProperty("--mmos-sticky-top", top + "px");
      if (pinned.has(element)) top += heights[i];
    });
    if (page.style.getPropertyValue(tableTop) !== top + "px") {
      page.style.setProperty(tableTop, top + "px");
      page.dispatchEvent(new Event(stackChanged, { bubbles: true }));
    }
  }

  const resize = new ResizeObserver(measure);
  if (topbar) resize.observe(topbar, { box: "border-box" });
  function findLayers() {
    const next = [...new Set(selectors.flatMap(selector =>
      Array.from(page.querySelectorAll<HTMLElement>(selector))
    ))].filter(element => element.closest("[data-sticky-stack]") === page);
    for (const element of elements) {
      if (!next.includes(element)) {
        resize.unobserve(element);
        clearLayer(element);
      }
    }
    for (const element of next) {
      if (!elements.includes(element)) resize.observe(element, { box: "border-box" });
    }
    elements = next;
    measure();
  }

  function parentResized(event: Event) {
    if (event.target instanceof HTMLElement && event.target !== page && event.target.contains(page)) measure();
  }
  document.addEventListener(stackChanged, parentResized);
  window.addEventListener("resize", measure);
  findLayers();
  // Tabs and conditional filters replace DOM nodes without remounting the page.
  const mutation = new MutationObserver(findLayers);
  mutation.observe(page, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-sticky-stack", "aria-hidden", "hidden", "open"] });
  return () => {
    mutation.disconnect();
    resize.disconnect();
    window.removeEventListener("resize", measure);
    document.removeEventListener(stackChanged, parentResized);
    elements.forEach(clearLayer);
    delete page.dataset.stickyStack;
    page.style.removeProperty(tableTop);
    page.dispatchEvent(new Event(stackChanged, { bubbles: true }));
  };
}

/** The selectors describe the controls in visual order. Native sticky handles scrolling. */
export function useStickyStack(root: RefObject<HTMLElement | null>, layers?: readonly string[]) {
  const active = useRef<{ page: HTMLElement; layers: readonly string[]; dispose: () => void } | null>(null);
  // The same ref may move from a loading view to a different DOM node.
  useLayoutEffect(() => {
    const page = root.current;
    if (active.current?.page === page && active.current?.layers === layers) return;
    active.current?.dispose();
    active.current = page && layers ? { page, layers, dispose: observeStack(page, layers) } : null;
  });
  useLayoutEffect(() => () => {
    active.current?.dispose();
    active.current = null;
  }, []);
}
