import { useLayoutEffect, type RefObject } from "react";

export function useStickyStack(root: RefObject<HTMLElement | null>, layers?: readonly string[]) {
  useLayoutEffect(() => {
    const page = root.current;
    if (!page || !layers) return;
    const topbar = page.closest(".erp-main")?.querySelector<HTMLElement>(":scope > .erp-topbar");
    const elements = layers.map(selector => page.querySelector<HTMLElement>(selector));
    const measure = () => {
      let offset = topbar?.getBoundingClientRect().height ?? 0;
      page.style.setProperty("--mmos-sticky-base", `${offset}px`);
      elements.forEach((element, index) => {
        offset += element?.getBoundingClientRect().height ?? 0;
        page.style.setProperty(`--mmos-sticky-after-${index + 1}`, `${offset}px`);
      });
    };
    measure();
    const observer = new ResizeObserver(measure);
    for (const element of [topbar, ...elements]) {
      if (element) observer.observe(element, { box: "border-box" });
    }
    return () => {
      observer.disconnect();
      page.style.removeProperty("--mmos-sticky-base");
      layers.forEach((_, index) => page.style.removeProperty(`--mmos-sticky-after-${index + 1}`));
    };
  }, [root, layers]);
}
